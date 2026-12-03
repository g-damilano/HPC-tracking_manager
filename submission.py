"""PBS submission outcome and local, crash-conscious attempt records.

No retry or scheduler reconciliation is performed automatically. The legacy
logs are projections of accepted attempts, not the authority for acceptance.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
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

    @staticmethod
    def _inspection_record(path: Path, *, guard: bool) -> dict:
        # Do not follow links or accept nonregular records in local recovery state.
        if path.is_symlink() or not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError("not a regular journal record")
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema") != 1:
            raise ValueError("unsupported journal record schema")
        attempt = data.get("attempt_id")
        canonical = data.get("input_path")
        if not isinstance(attempt, str) or not re.fullmatch(r"[0-9a-f]{32}", attempt):
            raise ValueError("invalid attempt identifier")
        if not isinstance(canonical, str) or not Path(canonical).is_absolute() or "\x00" in canonical:
            raise ValueError("invalid recorded input path")
        if not isinstance(data.get("created_utc"), str) or not data["created_utc"]:
            raise ValueError("missing creation timestamp")
        for field in ("input_sha256", "script_sha256"):
            if not isinstance(data.get(field), str) or not re.fullmatch(r"[0-9a-f]{64}", data[field]):
                raise ValueError(f"invalid {field}")
        expected = hashlib.sha256(os.fsencode(canonical)).hexdigest() if guard else attempt
        if path.name != expected + ".json":
            raise ValueError("record filename does not match its identity")
        if guard:
            if data.get("state") != "pending":
                raise ValueError("invalid guard state")
        else:
            state, history = data.get("state"), data.get("history")
            if state == ACCEPTED:
                if not isinstance(data.get("job_id"), str) or not JOB_ID.fullmatch(data["job_id"]):
                    raise ValueError("accepted record lacks a valid job ID")
                if history not in ("pending", "complete", "incomplete"):
                    raise ValueError("invalid accepted history state")
            elif state not in (REJECTED, UNCERTAIN) or history != "not_applicable" or data.get("job_id") is not None:
                raise ValueError("invalid submission outcome record")
        return data

    def inspect(self, *, pending_only: bool = False, attempt_id: Optional[str] = None) -> dict:
        """Read local evidence only; never query the scheduler or clear a guard.

        The directory reads are not a transactional snapshot. An active or
        interrupted guard is not evidence that the job was rejected.
        """
        if attempt_id is not None and not re.fullmatch(r"[0-9a-f]{32}", attempt_id):
            raise ValueError("Use the full 32-character lowercase attempt identifier")
        issues = []
        records = {"pending": {}, "attempts": {}}
        if self.root.is_symlink():
            raise ValueError(f"Refusing linked journal directory: {self.root}")
        for kind in records:
            directory = self.root / kind
            try:
                if directory.is_symlink():
                    raise ValueError("linked journal directory")
                paths = sorted(directory.iterdir())
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as exc:
                issues.append(f"{directory}: {exc}")
                continue
            for path in paths:
                # Interrupted receipt stages are evidence too, but never valid receipts.
                if path.suffix != ".json":
                    issues.append(f"{path}: unrecognised journal entry")
                    continue
                try:
                    data = self._inspection_record(path, guard=kind == "pending")
                    attempt = data["attempt_id"]
                    if attempt in records[kind]:
                        raise ValueError("duplicate attempt identifier")
                    records[kind][attempt] = (path, data)
                except (OSError, ValueError, UnicodeError, TypeError) as exc:
                    issues.append(f"{path}: {exc}")
        entries = []
        keys = records["pending"].keys() | records["attempts"].keys()
        for key in sorted(keys):
            if attempt_id is not None and key != attempt_id:
                continue
            guard_path, guard = records["pending"].get(key, (None, None))
            receipt_path, receipt = records["attempts"].get(key, (None, None))
            consistent = True
            if guard is not None and receipt is not None:
                fields = ("input_path", "input_sha256", "script_sha256", "created_utc", "argv")
                consistent = all(guard.get(field) == receipt.get(field) for field in fields)
                if not consistent:
                    issues.append(f"Attempt {key}: guard and receipt identities disagree")
            data = (receipt if consistent else guard) or guard
            state = data["state"] if consistent else "unknown"
            history = data.get("history", "unknown") if consistent else "unknown"
            needs_review = guard is not None or state in (UNCERTAIN, "unknown") or history in ("pending", "incomplete")
            if guard is None and needs_review:
                issues.append(f"Attempt {key}: unresolved outcome/history without a matching guard")
            if pending_only and not needs_review:
                continue
            row = dict(attempt_id=key, input_path=data["input_path"], created_utc=data["created_utc"],
                       submission_state=state, history=history, job_id=data.get("job_id") if consistent else None,
                       guard=str(guard_path) if guard_path else None,
                       receipt=str(receipt_path) if receipt_path else None, needs_review=needs_review)
            if attempt_id is not None:
                row.update(guard_evidence=guard, receipt_evidence=receipt)
            entries.append(row)
        entries.sort(key=lambda row: (row["created_utc"], row["attempt_id"]), reverse=True)
        return dict(scope="local submission evidence; not live job status", attempts=entries, issues=issues)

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
