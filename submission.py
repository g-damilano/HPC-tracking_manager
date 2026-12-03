"""PBS submission outcome and local, crash-conscious attempt records.

No retry or scheduler reconciliation is performed automatically. The legacy
logs are projections of accepted attempts, not the authority for acceptance.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Sequence


JOB_ID = re.compile(r"[0-9]+(?:\[[0-9]*\])?(?:\.[A-Za-z0-9_.-]+)?(?:@[A-Za-z0-9_.-]+)?", re.ASCII)
ACCEPTED = "accepted"
REJECTED = "rejected"
UNCERTAIN = "uncertain"


def _text(value) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace").strip()
    return (value or "").strip()


@dataclass(frozen=True)
class SubmissionResult:
    """Keep the historical two-argument constructor for trusted adapters.

    A true result without a single supported job ID is downgraded to uncertain.
    A false result with no explicit state means known rejection by that adapter.
    The PBS adapter below makes the more conservative transport classification.
    """

    succeeded: bool
    output: str
    state: Optional[str] = None
    job_id: Optional[str] = None
    stdout: str = ""
    stderr: str = ""
    returncode: Optional[int] = None

    def __post_init__(self) -> None:
        state = self.state or (ACCEPTED if self.succeeded else REJECTED)
        if state not in (ACCEPTED, REJECTED, UNCERTAIN):
            raise ValueError("Unknown submission outcome")
        job_id = self.job_id or _text(self.output)
        if state == ACCEPTED and (not self.succeeded or not JOB_ID.fullmatch(job_id)):
            state = UNCERTAIN
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "succeeded", state == ACCEPTED)
        object.__setattr__(self, "job_id", job_id if state == ACCEPTED else None)


def execute_qsub(command: Sequence[str], *, timeout: float = 120) -> SubmissionResult:
    """Acknowledge only zero exit plus a single valid stdout job ID.

    Nonzero exits or malformed replies can be ambiguous after server contact;
    they are not evidence of nonacceptance. Never retry them automatically.
    """
    try:
        proc = subprocess.run(command, check=False, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except (FileNotFoundError, PermissionError) as exc:
        return SubmissionResult(False, f"qsub could not start: {exc}", REJECTED)
    except subprocess.TimeoutExpired as exc:
        return SubmissionResult(False, "qsub timed out; acceptance unknown", UNCERTAIN,
                                stdout=_text(exc.stdout), stderr=_text(exc.stderr))
    except OSError as exc:
        return SubmissionResult(False, f"qsub transport error: {exc}", UNCERTAIN)
    stdout, stderr = _text(proc.stdout), _text(proc.stderr)
    if proc.returncode == 0 and JOB_ID.fullmatch(stdout):
        return SubmissionResult(True, stdout, ACCEPTED, stdout, stdout, stderr, proc.returncode)
    return SubmissionResult(False, f"qsub acceptance unknown (exit {proc.returncode})", UNCERTAIN,
                            stdout=stdout, stderr=stderr, returncode=proc.returncode)


@dataclass(frozen=True)
class AttemptReport:
    result: SubmissionResult
    receipt: Path
    history: str
    history_error: str = ""

    @property
    def exit_code(self) -> int:
        if self.result.state == UNCERTAIN or self.history == "incomplete":
            return 2
        return 0 if self.result.state == ACCEPTED else 1


class AttemptPersistenceError(OSError):
    """A known scheduler outcome whose durable bookkeeping did not finish."""

    def __init__(self, result: SubmissionResult, receipt: Path, error: OSError):
        self.result = result
        self.receipt = receipt
        detail = f"; accepted job {result.job_id}" if result.succeeded else f"; state {result.state}"
        super().__init__(f"Attempt bookkeeping failed{detail}; inspect {receipt}: {error}")


def _sync_dir(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _write_json(handle, data: dict) -> None:
    json.dump(data, handle, ensure_ascii=True, sort_keys=True, indent=2)
    handle.write("\n")
    handle.flush()
    os.fsync(handle.fileno())


class AttemptJournal:
    """Reserve each resolved input path before any submit; retain uncertain guards.

    Assumes a filesystem with exclusive creation, atomic rename, and adequate
    durability. It does not deduplicate distinct paths or replace site accounting.
    An interrupted/corrupt guard is deliberately not removed automatically.
    """

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _reserve(self, path: Path, proposed: bytes, command: Sequence[str],
                 script: str) -> tuple[Path, Path, dict]:
        canonical = str(path.resolve(strict=True))
        key = hashlib.sha256(os.fsencode(canonical)).hexdigest()
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        guards = self.root / "pending"
        receipts = self.root / "attempts"
        guards.mkdir(mode=0o700, exist_ok=True)
        receipts.mkdir(mode=0o700, exist_ok=True)
        _sync_dir(self.root.parent)
        _sync_dir(self.root)
        attempt = uuid.uuid4().hex
        guard = guards / (key + ".json")
        receipt = receipts / (attempt + ".json")
        data = dict(schema=1, attempt_id=attempt, input_path=canonical,
                    created_utc=datetime.now(timezone.utc).isoformat(),
                    input_sha256=hashlib.sha256(proposed).hexdigest(),
                    script_sha256=hashlib.sha256(script.encode("utf-8")).hexdigest(),
                    argv=list(command), state="pending", receipt=str(receipt))
        try:
            fd = os.open(guard, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise ValueError(f"Unresolved submission for {canonical}; inspect {guard} before retrying") from exc
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            _write_json(handle, data)
        _sync_dir(guards)
        return guard, receipt, data

    @staticmethod
    def _save(receipt: Path, data: dict) -> None:
        fd, name = tempfile.mkstemp(prefix=".receipt-", dir=receipt.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                _write_json(handle, data)
            os.replace(name, receipt)
            _sync_dir(receipt.parent)
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def submit_once(self, *, path: Path, proposed: bytes, script: str,
                    command: Sequence[str], apply: Callable[[], None],
                    submit: Callable[[Sequence[str]], SubmissionResult],
                    log: Callable[[str], None]) -> AttemptReport:
        guard, receipt, data = self._reserve(path, proposed, command, script)
        interrupted_before_submit = False
        try:
            apply()
        except (Exception, KeyboardInterrupt) as exc:
            interrupted_before_submit = isinstance(exc, KeyboardInterrupt)
            result = SubmissionResult(False, f"Input apply failed before qsub: {exc}", REJECTED)
        else:
            try:
                result = submit(command)
                if not isinstance(result, SubmissionResult):
                    raise TypeError("Scheduler adapter must return SubmissionResult")
            except (Exception, KeyboardInterrupt) as exc:
                result = SubmissionResult(False, f"Scheduler outcome unknown: {type(exc).__name__}: {exc}", UNCERTAIN)
        history = "pending" if result.succeeded else "not_applicable"
        data.update(state=result.state, job_id=result.job_id, output=result.output,
                    stdout=result.stdout, stderr=result.stderr, returncode=result.returncode,
                    finished_utc=datetime.now(timezone.utc).isoformat(), history=history)
        history_error = ""
        try:
            # Persist the acceptance evidence before touching either legacy log.
            self._save(receipt, data)
            if result.succeeded:
                try:
                    log(result.job_id)
                except (Exception, KeyboardInterrupt) as exc:
                    history = "incomplete"
                    history_error = f"{type(exc).__name__}: {exc}"
                else:
                    history = "complete"
                data.update(history=history, history_error=history_error)
                self._save(receipt, data)
            if result.state != UNCERTAIN and history != "incomplete":
                guard.unlink()
                _sync_dir(guard.parent)
        except OSError as exc:
            raise AttemptPersistenceError(result, receipt, exc) from exc
        if interrupted_before_submit:
            raise KeyboardInterrupt("Input preparation interrupted; qsub not called")
        return AttemptReport(result, receipt, history, history_error)
