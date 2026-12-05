"""PBS submission outcome and local, crash-conscious attempt records.

No retry or scheduler reconciliation is performed automatically. The legacy
logs are projections of accepted attempts, not the authority for acceptance.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import selectors
import signal
import stat
import subprocess
import tempfile
import time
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

# Offline execution evidence is distinct from a qsub acceptance receipt.
_PBS_STATES = {
    "Q": "queued", "R": "running", "H": "held", "W": "waiting",
    "S": "suspended", "U": "suspended", "E": "exiting", "T": "transit",
    "M": "moved", "B": "array_running", "X": "finished_or_deleted",
}
_SNAPSHOT_LIMIT = 32 * 1024 * 1024


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key in PBS snapshot: {key}")
        result[key] = value
    return result


def _invalid_json_constant(value):
    raise ValueError(f"Invalid JSON constant in PBS snapshot: {value}")


def _snapshot_time(value) -> datetime:
    if type(value) is not int or value < 0:
        raise ValueError("PBS snapshot timestamp must be a nonnegative integer epoch second")
    try:
        return datetime.fromtimestamp(value, timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise ValueError("PBS snapshot timestamp is outside the supported range") from exc


def _receipt_time(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("Invalid receipt timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Receipt timestamp has no timezone")
    return parsed.astimezone(timezone.utc)


def _integer_attribute(value) -> Optional[int]:
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,12}", value, re.ASCII):
        return int(value)
    return None


def _scheduler_fields(job_id: str, record: dict, issues: list) -> dict:
    """Project only relevant PBS attributes; retain units and distinguish request/use."""
    result = {}

    def valid_text(value):
        return isinstance(value, str) and 0 < len(value) <= 128 and bool(value.strip()) and value.isprintable()

    def read(source, key, label, convert):
        if key not in source:
            return None
        value = convert(source[key])
        if value is None:
            issues.append(f"Job {job_id}: invalid {label}")
        return value

    queue = read(record, "queue", "queue", lambda v: v if valid_text(v) else None)
    if queue is not None:
        result["queue"] = queue
    for source_key, target in (("Resource_List", "requested"), ("resources_used", "used")):
        if source_key not in record:
            continue
        source = record[source_key]
        if not isinstance(source, dict):
            issues.append(f"Job {job_id}: invalid {source_key} object")
            continue
        fields = {}
        def cpu(value):
            n = _integer_attribute(value)
            return n if n is not None and n >= (1 if target == "requested" else 0) else None
        def memory(value):
            return value if isinstance(value, str) and re.fullmatch(r"[0-9]{1,18}[kmgtep]?[bw]", value, re.I | re.ASCII) else None
        def duration(value):
            return value if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}:[0-5][0-9]:[0-5][0-9]", value, re.ASCII) else None
        converters = {"ncpus": cpu, "mem": memory, "walltime": duration}
        if target == "used":
            converters["cput"] = duration
        for key, convert in converters.items():
            value = read(source, key, f"{source_key}.{key}", convert)
            if value is not None:
                fields[key] = value
        if fields:
            result[target] = fields
    times = {}
    for key in ("qtime", "stime"):
        value = read(record, key, key, lambda v: v if valid_text(v) or type(v) is int and v >= 0 else None)
        if value is not None:
            times[key] = value
    if times:
        result["times"] = times
    return result


def _snapshot_job(job_id: str, record, issues: list) -> dict:
    """Keep PBS terminal execution evidence separate from scientific success."""
    row = dict(execution_state="unknown", pbs_state=None, exit_status=None,
               correlation="exact_job_id_only", reason=None)
    if not isinstance(record, dict):
        issues.append(f"Job {job_id}: invalid PBS job record")
        row["reason"] = "malformed_job_record"
        return row
    state = record.get("job_state")
    row["pbs_state"] = state if isinstance(state, str) else None
    exit_status = _integer_attribute(record.get("Exit_status"))
    row["exit_status"] = exit_status
    if "Exit_status" in record and exit_status is None:
        issues.append(f"Job {job_id}: invalid Exit_status")
    if state == "F":
        substate = _integer_attribute(record.get("substate"))
        if "[]" in job_id:
            row.update(execution_state="finished_unknown", reason="array_parent_outcome_not_inferred")
        elif exit_status is None:
            row.update(execution_state="finished_unknown", reason="exit_status_unavailable")
        elif exit_status == 0 and substate in (91, 93):
            issues.append(f"Job {job_id}: zero exit contradicts terminated/failed substate")
            row.update(execution_state="finished_unknown", reason="contradictory_terminal_evidence")
        else:
            row["execution_state"] = "finished_zero_exit" if exit_status == 0 else "finished_nonzero_exit"
    elif isinstance(state, str) and state in _PBS_STATES:
        row["execution_state"] = _PBS_STATES[state]
    else:
        issues.append(f"Job {job_id}: unsupported or missing PBS job_state")
        row["reason"] = "unsupported_job_state"
    if row["execution_state"] != "unknown":
        fields = _scheduler_fields(job_id, record, issues)
        if fields:
            row["scheduler_fields"] = fields
    return row


def inspect_execution_snapshot(journal: AttemptJournal, snapshot: Path) -> dict:
    """Correlate local accepted attempts with an explicitly supplied PBS JSON file.

    Never run a scheduler command, mutate the journal, infer completion from
    absence, or present imported evidence as a live observation. Only exact,
    server-qualified job IDs with a unique local accepted receipt are eligible.
    """
    if not stat.S_ISREG(snapshot.stat().st_mode):
        raise ValueError("PBS snapshot must be a regular file")
    with snapshot.open("rb") as handle:
        raw = handle.read(_SNAPSHOT_LIMIT + 1)
    return _inspect_execution_bytes(journal.inspect(), raw, str(snapshot))


def _inspect_execution_bytes(report: dict, raw: bytes, source: str,
                             requested_ids=None) -> dict:
    """One correlation implementation for files and explicitly requested PBS output."""
    if len(raw) > _SNAPSHOT_LIMIT:
        raise ValueError("PBS snapshot exceeds 32 MiB; export a smaller job selection")
    try:
        data = json.loads(raw, object_pairs_hook=_unique_json_object,
                          parse_constant=_invalid_json_constant)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("Invalid PBS snapshot encoding or structure") from exc
    if not isinstance(data, dict) or not isinstance(data.get("Jobs"), dict):
        raise ValueError("Expected PBS qstat JSON with a Jobs object")
    as_of = _snapshot_time(data.get("timestamp"))
    for key in ("pbs_server", "pbs_version"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"PBS snapshot lacks {key}")
    issues = list(report["issues"])
    if requested_ids is not None and any(key not in requested_ids for key in data["Jobs"]):
        issues.append("PBS returned unrequested jobs; their records were ignored")
    counts = {}
    for attempt in report["attempts"]:
        job_id = attempt["job_id"]
        if attempt["submission_state"] == ACCEPTED and job_id is not None:
            counts[job_id] = counts.get(job_id, 0) + 1
    rows = []
    for attempt in report["attempts"]:
        job_id = attempt["job_id"]
        row = dict(attempt, execution_state="unknown", pbs_state=None, exit_status=None,
                   correlation="not_correlated", reason=None)
        if attempt["submission_state"] != ACCEPTED:
            row["reason"] = "no_confirmed_submission_id"
        elif not isinstance(job_id, str) or "." not in job_id.split("@", 1)[0]:
            row["reason"] = "job_id_not_server_qualified"
        elif counts[job_id] != 1:
            row["reason"] = "duplicate_local_job_id"
            issues.append(f"Job {job_id}: multiple accepted local attempts share this ID")
        elif requested_ids is not None and job_id not in requested_ids:
            row["reason"] = "not_requested_in_query"
        else:
            try:
                created = _receipt_time(attempt["created_utc"])
            except (ValueError, OverflowError) as exc:
                issues.append(f"Attempt {attempt['attempt_id']}: {exc}")
                row["reason"] = "invalid_receipt_timestamp"
            else:
                # PBS timestamps have second resolution, unlike local receipts.
                lower_bound = created.replace(microsecond=0)
                if as_of < lower_bound:
                    row["reason"] = "snapshot_predates_attempt"
                elif job_id not in data["Jobs"]:
                    row["reason"] = "not_observed_in_snapshot"
                else:
                    record = data["Jobs"][job_id]
                    # A numeric creation time can disprove identity. A missing or
                    # local-time textual ctime is not evidence of unique identity.
                    ctime = _integer_attribute(record.get("ctime")) if isinstance(record, dict) else None
                    if ctime is not None and ctime < lower_bound.timestamp():
                        row["reason"] = "pbs_job_predates_attempt"
                        issues.append(f"Job {job_id}: scheduler creation time predates local attempt")
                    elif ctime is not None and ctime > data["timestamp"]:
                        row["reason"] = "pbs_job_postdates_snapshot"
                        issues.append(f"Job {job_id}: scheduler creation time is after snapshot")
                    else:
                        row.update(_snapshot_job(job_id, record, issues))
        rows.append(row)
    return dict(scope="imported PBS snapshot; not live status or verified job identity",
                snapshot=dict(path=source, sha256=hashlib.sha256(raw).hexdigest(),
                              timestamp=data["timestamp"], observed_utc=as_of.isoformat(),
                              pbs_server=data["pbs_server"], pbs_version=data["pbs_version"]),
                attempts=rows, issues=list(dict.fromkeys(issues)))


# Candidate native transport. It is invoked only through an explicit manual
# refresh in opt-in mode. No default destination, background polling or retry.
_QUERY_ID = re.compile(r"[0-9]{1,20}(?:\[[0-9]{0,12}\])?\.[A-Za-z0-9_][A-Za-z0-9_.-]{0,252}", re.ASCII)
QUERY_LIMIT = 32
_QUERY_TIMEOUT = 15.0
_QUERY_STDERR_LIMIT = 64 * 1024


def _query_pbs(job_ids: Sequence[str], *, timeout: float = _QUERY_TIMEOUT) -> bytes:
    """Run one bounded, explicit-ID qstat request on a POSIX host.

    Reject any partial/error response. Never interpret a failed lookup as a
    terminal outcome. Do not persist stdout or expose raw scheduler diagnostics.
    """
    if os.name != "posix":
        raise ValueError("Manual PBS query requires POSIX pipe support")
    if (not job_ids or len(job_ids) > QUERY_LIMIT or len(set(job_ids)) != len(job_ids) or
            any(not _QUERY_ID.fullmatch(job_id) for job_id in job_ids)):
        raise ValueError("PBS query requires a bounded set of unique server-qualified job IDs")
    argv = ["qstat", "-f", "-x", "-F", "json", *job_ids]
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, start_new_session=True) as proc:
        buffers = {"stdout": bytearray(), "stderr": bytearray()}
        limits = {"stdout": _SNAPSHOT_LIMIT, "stderr": _QUERY_STDERR_LIMIT}
        deadline = time.monotonic() + timeout
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
                selector.register(proc.stderr, selectors.EVENT_READ, "stderr")
                while selector.get_map():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise ValueError("PBS query timed out; execution status unavailable")
                    for key, _ in selector.select(remaining):
                        name = key.data
                        chunk = os.read(key.fileobj.fileno(), min(65536, limits[name] - len(buffers[name]) + 1))
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        buffers[name].extend(chunk)
                        if len(buffers[name]) > limits[name]:
                            raise ValueError(f"PBS query {name} exceeded the size limit")
            try:
                code = proc.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired as exc:
                raise ValueError("PBS query timed out; execution status unavailable") from exc
        except BaseException:
            # This is the dedicated local qstat process group, not an HPC job.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            raise
        if code != 0:
            raise ValueError(f"PBS query returned exit {code}; no partial results used")
        if buffers["stderr"].strip():
            raise ValueError("PBS query reported diagnostics; no partial results used")
        return bytes(buffers["stdout"])


def inspect_scheduler_status(journal: AttemptJournal, attempt_ids: Optional[Sequence[str]], *, transport=None) -> dict:
    """Query a bounded subset of the current, uniquely identified local receipts.

    None means the current unfiltered local receipt set. Otherwise use the
    explicit attempt selection. An empty or ambiguous selection never becomes
    an unscoped qstat request.
    """
    before = journal.inspect()
    selected = ({row["attempt_id"] for row in before["attempts"]}
                if attempt_ids is None else set(attempt_ids))
    counts = {}
    for row in before["attempts"]:
        job_id = row.get("job_id")
        if row["submission_state"] == ACCEPTED and job_id:
            counts[job_id] = counts.get(job_id, 0) + 1
    eligible = [row["job_id"] for row in before["attempts"]
                if row["attempt_id"] in selected and row["submission_state"] == ACCEPTED
                and row.get("job_id") and _QUERY_ID.fullmatch(row["job_id"])
                and counts[row["job_id"]] == 1]
    requested = eligible[:QUERY_LIMIT]
    if not requested:
        return dict(before, snapshot=None, query=dict(requested=0, eligible=0),
                    scope="local submission evidence; no eligible job IDs queried")
    raw = (transport or _query_pbs)(requested)
    after = journal.inspect()
    if before != after:
        raise ValueError("Local submission evidence changed during PBS query; reload before requesting again")
    result = _inspect_execution_bytes(after, raw, "qstat", set(requested))
    result["scope"] = "manual PBS query result; not continuous status or verified job identity"
    result["query"] = dict(requested=len(requested), eligible=len(eligible))
    result["snapshot"].update(source="qstat", requested=len(requested), eligible=len(eligible))
    return result
