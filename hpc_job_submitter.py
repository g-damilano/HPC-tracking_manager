#!/usr/bin/env python3
"""Object oriented Gaussian job submission helper.

This module is a faithful, yet fully object-oriented, port of the legacy bash
script used to submit Gaussian jobs on the HPC cluster.  The rewrite keeps the
behaviour and CLI surface compatible with the original workflow while splitting
the responsibilities across a small set of focused classes.  The result is code
that is easier to reason about, extend and test.
"""

from __future__ import annotations

import difflib
import errno
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import textwrap
from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

from pbs_job import PBSJobPlan, prepare_job as prepare_pbs_job, render_resources
from submission import AttemptJournal, SubmissionResult, execute_qsub, inspect_execution_snapshot

# --------------------------------------------------------------------------------------
# Terminal colours (mirroring the bash implementation)
# --------------------------------------------------------------------------------------

RED = "\033[0;31m"
NC = "\033[m"
YELLOW = "\033[1;33m"
BLUE = "\033[1;34m"


# --------------------------------------------------------------------------------------
# Usage text
# --------------------------------------------------------------------------------------


USAGE_TEXT = textwrap.dedent(
    f"""
    gaussian function v1.2

    {RED}NAME{NC}
            gfunc


    {RED}SYNOPSIS{NC}
            gf [jobfilename.com]
            gf --queue pqph --memory 48GB file1.com file2.com


    {RED}OPTIONS{NC}
            {BLUE}-q{NC}, {BLUE}--queue{NC} [cue]
                    set the cue for the job, default is pqph
            {BLUE}-c{NC}, {BLUE}--cores{NC} [cores]
                    sets the number of cores, 12 is set as default
            {BLUE}-m{NC}, {BLUE}--memory{NC} [memory]
                    sets the quantity of memory to use (MB or GB)
            {BLUE}-w{NC}, {BLUE}--walltime{NC} [walltime]
                    set the walltime
            {BLUE}-g{NC}, {BLUE}--gaussian-version{NC} [gaussian version]
                    sets the version of gaussian in use (e.g. d01)
            {BLUE}-s{NC}, {BLUE}--quiet{NC}
                    send directly the job (default behaviour)
            {BLUE}-i{NC}, {BLUE}--prompt{NC}
                    review the input interactively before submission
            {BLUE}-p{NC}, {BLUE}--preset{NC} [preset]
                    preset =
                            [0-9]   load a preset
                            show    list the saved preset
                            set     open the editor to set the preset
            {BLUE}-d{NC}, {BLUE}--maxdisk{NC} [max disk]
                    set the maxdisk
            {BLUE}-n{NC}, {BLUE}--no-correction{NC}
                    no correction of the input file
            {BLUE}-f{NC}, {BLUE}--force{NC}
                    submit with priority (qsub -p 100)
            {BLUE}-l{NC}, {BLUE}--logs{NC} [select]
                    select =
                            all
                            work ID (e.g. '7197851')
                    prints the log of the jobs sent
            {BLUE}--attempts{NC}, {BLUE}--pending{NC}
                    inspect local submission receipts or unresolved attempts (no live query)
            {BLUE}--attempt{NC} [attempt ID]
                    show exact local guard and receipt evidence for one attempt
            {BLUE}--dashboard{NC} [PBS JSON snapshot]
                    open the persistent terminal workstation
            {BLUE}--dashboard-demo{NC}
                    open the workstation with disposable simulated jobs
            {BLUE}--dashboard-pbs{NC}
                    opt in to manual read-only PBS status (site qualification required)
            {BLUE}--status{NC} [PBS JSON snapshot]
                    correlate local attempts with an imported snapshot (no live query)
            {BLUE}-r{NC}, {BLUE}--dry-run{NC}
                    show the proposed changes and qsub command without writing or submitting
            {BLUE}--show-summary{NC}
                    print a short job overview even in quiet mode
            {BLUE}-h{NC}, {BLUE}--help{NC}
                    help

    {RED}DESCRIPTION{NC}
    This function sends the jobs to the HPC.
    It also corrects the settings of your file automatically.
    In the input file the checkpoint filename is set equally to the input filename,
    the number of cores is set coherently to the input as the memory. This automatic
    correction can be disabled by -n option
    This function relies on a modified version of a script files given me by Claire
    (thanks Claire) that have to be placed in  ~/bin.
    Next function that is projected to be added is the correction of the input file
    settings even if they are not written at all in the input file.
    Enjoy!!
    """
)


def print_usage() -> None:
    """Display the historical usage text."""

    print(USAGE_TEXT)


# --------------------------------------------------------------------------------------
# Path and settings dataclasses
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Paths:
    """Collection of filesystem locations used by the helper."""

    bin_dir: Path = Path.home() / "bin"
    script_file: Path = Path.home() / "bin" / ".rng"
    presets_file: Path = Path.home() / "bin" / ".presets"
    log_file: Path = Path.home() / "bin" / ".wlog"
    full_log_file: Path = Path.home() / "bin" / ".wulog"

    def ensure_support_files(self) -> None:
        """Ensure directories and default helper files exist."""

        self.bin_dir.mkdir(parents=True, exist_ok=True)
        # Do not truncate an existing site file if two first invocations race.
        try:
            with self.script_file.open("x") as handle:
                handle.write(DEFAULT_SCRIPT_TEMPLATE)
            self.script_file.chmod(0o755)
        except FileExistsError:
            pass
        try:
            with self.presets_file.open("x") as handle:
                handle.write(DEFAULT_PRESET_TEMPLATE)
        except FileExistsError:
            pass
        for target in (self.log_file, self.full_log_file):
            if not target.exists():
                target.touch()


@dataclass(frozen=True)
class SubmitSettings:
    """Immutable job configuration shared across the workflow."""

    queue: str = "pqph"
    cores: int = 12
    memory_mb: int = 47988
    walltime: str = "119:59:00"
    gaussian_version: Optional[str] = None
    quiet: bool = True
    force_priority: bool = False
    correction_enabled: bool = True
    maxdisk_mb: Optional[int] = None
    preset_loaded: Optional[int] = None
    dry_run: bool = False
    show_summary: bool = False
    whitestripes: str = ""

    def validate(self) -> None:
        """Reject invalid or unsafe values before preparation or submission."""
        if self.cores <= 0 or self.memory_mb <= 0:
            raise ValueError("Cores and memory must be positive")
        if self.maxdisk_mb is not None and self.maxdisk_mb <= 0:
            raise ValueError("Maxdisk must be positive")
        if not re.fullmatch(r"[A-Za-z0-9_.@-]+", self.queue):
            raise ValueError("Invalid PBS queue name")
        if not re.fullmatch(r"[0-9]+:[0-5][0-9]:[0-5][0-9]", self.walltime):
            raise ValueError("Walltime must be H+:MM:SS")
        if self.gaussian_version is not None and not re.fullmatch(
            r"[A-Za-z0-9_.-]+", self.gaussian_version
        ):
            raise ValueError("Invalid Gaussian version")

    def summary(self) -> str:
        parts = [
            f"Cores: {self.cores}",
            f"Memory: {UnitParser.format_mb(self.memory_mb)}",
            f"Cue: {self.queue}",
            f"Walltime: {self.walltime}",
        ]
        if self.gaussian_version:
            parts.append(f"Gaussian-version: {self.gaussian_version}")
        if self.maxdisk_mb is not None:
            parts.append(f"Maxdisk: {UnitParser.format_mb(self.maxdisk_mb)}")
        return "; ".join(parts)

    def update_from_preset(self, preset_number: int, preset: Preset) -> "SubmitSettings":
        updated = replace(
            self,
            queue=preset.queue or self.queue,
            cores=preset.cores,
            memory_mb=preset.memory_mb,
            walltime=preset.walltime or self.walltime,
            gaussian_version=preset.gaussian_version,
            maxdisk_mb=preset.maxdisk_mb,
            preset_loaded=preset_number,
        )
        formatted_maxdisk = (
            UnitParser.format_mb(updated.maxdisk_mb) if updated.maxdisk_mb is not None else ""
        )
        whitestripes = (
            f"Charged preset : {updated.queue} {updated.cores} "
            f"{UnitParser.format_mb(updated.memory_mb)} {updated.walltime} "
            f"{updated.gaussian_version or ''} {formatted_maxdisk}"
        ).strip()
        return replace(updated, whitestripes=whitestripes)

    def with_updates(self, **changes) -> "SubmitSettings":
        return replace(self, **changes)


# --------------------------------------------------------------------------------------
# Utility helpers
# --------------------------------------------------------------------------------------


class UnitParser:
    """Parse and format storage units consistently."""

    @staticmethod
    def parse_to_mb(value: Optional[str], default: Optional[int] = None) -> Optional[int]:
        if value is None:
            return default
        stripped = value.strip()
        if not stripped:
            return default
        upper = stripped.upper()
        suffixes = {"MB": 1, "GB": 1000}
        for suffix, multiplier in suffixes.items():
            if upper.endswith(suffix):
                number = upper[: -len(suffix)]
                try:
                    return int(number) * multiplier
                except ValueError as exc:
                    raise ValueError(f"Invalid numeric value for {suffix}: {value}") from exc
        try:
            return int(upper)
        except ValueError as exc:
            raise ValueError(f"Could not parse size specification: {value}") from exc

    @staticmethod
    def format_mb(value: int) -> str:
        if value % 1000 == 0:
            return f"{value // 1000}GB"
        return f"{value}MB"


# --------------------------------------------------------------------------------------
# Preset management
# --------------------------------------------------------------------------------------


@dataclass
class Preset:
    queue: str
    cores: int
    memory_mb: int
    walltime: str
    gaussian_version: Optional[str]
    maxdisk_mb: Optional[int]

    @classmethod
    def from_line(cls, line: str) -> "Preset":
        parts = [segment.strip() for segment in line.split(";")]
        if len(parts) != 6:
            raise ValueError("Preset line must contain exactly six fields")
        queue, cores, memory, walltime, version, maxdisk = parts
        return cls(
            queue=queue,
            cores=int(cores),
            memory_mb=UnitParser.parse_to_mb(memory, None) or 0,
            walltime=walltime,
            gaussian_version=version or None,
            maxdisk_mb=UnitParser.parse_to_mb(maxdisk, None),
        )

    def to_line(self) -> str:
        maxdisk = UnitParser.format_mb(self.maxdisk_mb) if self.maxdisk_mb is not None else ""
        return ";".join(
            [
                self.queue,
                str(self.cores),
                UnitParser.format_mb(self.memory_mb),
                self.walltime,
                self.gaussian_version or "",
                maxdisk,
            ]
        )


@dataclass(frozen=True)
class PresetLibrarySnapshot:
    """One read-only view of the legacy preset file, including unparsed lines."""

    path: Path
    original: bytes
    identity: Optional[Tuple[int, ...]]
    lines: Tuple[str, ...]
    entries: Tuple[Tuple[int, Preset], ...]
    issues: Tuple[str, ...]


class PresetManager:
    """Read and update preset definitions."""

    def __init__(self, paths: Paths) -> None:
        self.paths = paths

    def iter_presets(self) -> Iterable[Tuple[int, Preset]]:
        try:
            content = self.paths.presets_file.read_text()
        except FileNotFoundError:
            content = DEFAULT_PRESET_TEMPLATE
        sequence_index = 1
        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("##"):
                continue
            try:
                yield sequence_index, Preset.from_line(line)
                sequence_index += 1
            except ValueError:
                continue

    def capture_library(self) -> PresetLibrarySnapshot:
        path = self.paths.presets_file
        try:
            original, info = _read_input_snapshot(path)
            identity = _input_identity(info)
        except FileNotFoundError:
            if path.is_symlink():
                raise ValueError("Preset file is a dangling symbolic link")
            original, identity = DEFAULT_PRESET_TEMPLATE.encode("utf-8"), None
        try:
            lines = tuple(original.decode("utf-8").splitlines(keepends=True))
        except UnicodeError as exc:
            raise ValueError("Preset library must be UTF-8; existing bytes were not changed") from exc
        entries, issues = [], []
        for line_number, raw in enumerate(lines):
            line = raw.strip()
            if not line or line.startswith("##"):
                continue
            try:
                entries.append((line_number, Preset.from_line(line)))
            except ValueError:
                issues.append(f"Unparsed preset line {line_number + 1}; preserved unchanged")
        return PresetLibrarySnapshot(path, original, identity, lines, tuple(entries), tuple(issues))

    @staticmethod
    def validate_preset(preset: Preset) -> None:
        SubmitSettings(queue=preset.queue, cores=preset.cores, memory_mb=preset.memory_mb,
                       walltime=preset.walltime, gaussian_version=preset.gaussian_version,
                       maxdisk_mb=preset.maxdisk_mb).validate()
        # A saved row must round-trip through the same legacy parser.
        if Preset.from_line(preset.to_line()) != preset:
            raise ValueError("Preset fields do not round-trip in the legacy format")

    def require_current(self, snapshot: PresetLibrarySnapshot) -> None:
        current = self.capture_library()
        if (snapshot.path != current.path or snapshot.identity != current.identity or
                snapshot.original != current.original):
            raise ValueError("Preset library changed; reload before applying or editing")

    def save_preset(self, snapshot: PresetLibrarySnapshot, number: Optional[int],
                    preset: Optional[Preset]) -> None:
        """Append, replace or explicitly delete one row; preserve all other bytes.

        The caller owns confirmation. Indexes follow the existing parser and
        are not raw line numbers. Existing publication uses the already tested
        staged replacement primitive. New files use exclusive publication.
        """
        self.require_current(snapshot)
        if number is None and preset is None:
            raise ValueError("An appended preset needs a value")
        if preset is not None:
            self.validate_preset(preset)
        lines = list(snapshot.lines)
        if number is not None:
            if not 1 <= number <= len(snapshot.entries):
                raise ValueError("Preset index no longer exists")
            line_index, old = snapshot.entries[number - 1]
            if preset == old:
                return
            if preset is None:
                del lines[line_index]
            else:
                raw = lines[line_index]
                suffix = raw[len(raw.rstrip("\r\n\v\f\x1c\x1d\x1e\x85\u2028\u2029")):]
                lines[line_index] = preset.to_line() + suffix
        else:
            newline = "\r\n" if b"\r\n" in snapshot.original else "\n"
            if lines and not lines[-1].endswith(("\r", "\n")):
                lines[-1] += newline
            lines.append(preset.to_line() + newline)
        proposed = "".join(lines).encode("utf-8")
        path = snapshot.path
        if snapshot.identity is not None:
            PreparedInput(path, snapshot.original, proposed, snapshot.identity).apply()
            return
        # Missing library: publish a complete file, never truncate a file that
        # appeared after review. Do not initialise unrelated support files.
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".gf-preset-", dir=path.parent)
        stage = Path(name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(proposed)
                handle.flush()
                os.fsync(handle.fileno())
            os.link(stage, path)
            if os.name == "posix":
                parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(parent)
                except OSError as exc:
                    raise OSError("Preset file published but directory durability not confirmed; reload") from exc
                finally:
                    os.close(parent)
        finally:
            stage.unlink(missing_ok=True)

    def show_presets(self) -> None:
        for idx, preset in self.iter_presets():
            maxdisk = (
                UnitParser.format_mb(preset.maxdisk_mb)
                if preset.maxdisk_mb is not None
                else ""
            )
            print(
                f"{idx} - cue: {preset.queue} cores:{preset.cores} memory: {UnitParser.format_mb(preset.memory_mb)} "
                f"walltime: {preset.walltime} gaussian version: {preset.gaussian_version or ''} max disk: {maxdisk}"
            )

    def open_editor(self) -> None:
        self.paths.bin_dir.mkdir(parents=True, exist_ok=True)
        try:
            with self.paths.presets_file.open("x") as handle:
                handle.write(DEFAULT_PRESET_TEMPLATE)
        except FileExistsError:
            pass
        editor = os.environ.get("EDITOR", "vi")
        subprocess.call([editor, str(self.paths.presets_file)])

    def get_preset(self, preset_number: int) -> Preset:
        presets = list(self.iter_presets())
        if preset_number < 1 or preset_number > len(presets):
            raise ValueError(f"Preset {preset_number} not found")
        _, preset = presets[preset_number - 1]
        return preset


# --------------------------------------------------------------------------------------
# Gaussian input correction
# --------------------------------------------------------------------------------------


def _input_identity(info: os.stat_result) -> Tuple[int, ...]:
    # Reading may change atime; do not use it as an edit detector.
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            info.st_ctime_ns, info.st_mode, info.st_uid, info.st_gid, info.st_nlink)


def _read_input_snapshot(path: Path) -> Tuple[bytes, os.stat_result]:
    before = path.stat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError(f"Not a regular input file: {path}")
    with path.open("rb") as handle:
        opened = os.fstat(handle.fileno())
        data = handle.read()
        after = os.fstat(handle.fileno())
    identity = _input_identity(before)
    if any(_input_identity(info) != identity for info in (opened, after, path.stat())):
        raise ValueError(f"Input changed while reading: {path}")
    return data, before


def _input_xattrs(path: Path) -> dict:
    if not hasattr(os, "listxattr"):
        return {}
    try:
        names = os.listxattr(path, follow_symlinks=False)
    except OSError as exc:
        if exc.errno in (errno.ENOTSUP, errno.EOPNOTSUPP):
            return {}
        raise
    return {name: os.getxattr(path, name, follow_symlinks=False) for name in names}


@dataclass(frozen=True)
class PreparedInput:
    """Read-only input snapshot; changed bytes are staged before publication."""

    path: Path
    original: bytes
    proposed: bytes
    identity: Optional[Tuple[int, ...]] = None

    def check_unchanged(self) -> os.stat_result:
        current, info = _read_input_snapshot(self.path)
        if current != self.original or (self.identity is not None and
                                        _input_identity(info) != self.identity):
            raise ValueError(f"Input changed after preparation: {self.path}")
        return info

    def validate_replacement(self, info: os.stat_result) -> None:
        if self.original == self.proposed:
            return
        if self.path.is_symlink() or info.st_nlink != 1:
            raise ValueError(f"Cannot replace linked input; use --no-correction or a separate copy: {self.path}")
        if not info.st_mode & 0o222 or not os.access(self.path, os.W_OK):
            raise ValueError(f"Input is not writable: {self.path}")
        if info.st_mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX):
            raise ValueError(f"Unsupported special input permission bits: {self.path}")

    def apply(self) -> None:
        info = self.check_unchanged()
        if self.original == self.proposed:
            return
        self.validate_replacement(info)
        attrs = _input_xattrs(self.path)
        fd, name = tempfile.mkstemp(prefix=".gf-input-", dir=self.path.parent)
        stage = Path(name)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(self.proposed)
                handle.flush()
                current = os.fstat(handle.fileno())
                if (current.st_uid, current.st_gid) != (info.st_uid, info.st_gid):
                    if not hasattr(os, "fchown"):
                        raise OSError("Cannot preserve input ownership on this platform")
                    os.fchown(handle.fileno(), info.st_uid, info.st_gid)
                os.chmod(stage, stat.S_IMODE(info.st_mode))
                if hasattr(os, "listxattr"):
                    for key in _input_xattrs(stage).keys() - attrs.keys():
                        os.removexattr(stage, key, follow_symlinks=False)
                    for key, value in attrs.items():
                        os.setxattr(stage, key, value, follow_symlinks=False)
                current = os.fstat(handle.fileno())
                if ((current.st_uid, current.st_gid, stat.S_IMODE(current.st_mode)) !=
                        (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) or
                        _input_xattrs(stage) != attrs):
                    raise OSError("Cannot preserve input file metadata")
                os.fsync(handle.fileno())
            # Do not overwrite edits or an inode substitution observed during staging.
            current = self.check_unchanged()
            self.validate_replacement(current)
            if _input_identity(current) != _input_identity(info):
                raise ValueError(f"Input changed during staging: {self.path}")
            os.replace(stage, self.path)
            if os.name == "posix":
                try:
                    parent = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(parent)
                    finally:
                        os.close(parent)
                except OSError as exc:
                    raise OSError(f"Input replaced but directory durability not confirmed: {self.path}") from exc
        finally:
            stage.unlink(missing_ok=True)


class GaussianInputCorrector:
    """Prepare a byte-preserving correction for a single Gaussian input step."""

    _directive = re.compile(rb"^[ \t]*%(mem|nprocshared|chk)[ \t]*=", re.I)
    _maxdisk_key = re.compile(rb"(?<![A-Za-z0-9_])maxdisk[ \t]*=", re.I)
    _maxdisk_value = re.compile(
        rb"(?<![A-Za-z0-9_])maxdisk[ \t]*=[ \t]*[0-9]+[ \t]*(?:[KMGTP]?[BW])?(?=$|[ \t,\r\n)])",
        re.I,
    )

    @staticmethod
    def _line_ending(line: bytes) -> bytes:
        if line.endswith(b"\r\n"):
            return b"\r\n"
        if line.endswith(b"\n"):
            return b"\n"
        if line.endswith(b"\r"):
            return b"\r"
        return b""

    def prepare(self, path: Path, settings: SubmitSettings) -> PreparedInput:
        original, info = _read_input_snapshot(path)
        identity = _input_identity(info)
        if not settings.correction_enabled:
            return PreparedInput(path, original, original, identity)
        settings.validate()
        lines = original.splitlines(keepends=True)
        if any(line.strip().lower() == b"--link1--" for line in lines):
            raise ValueError(f"Multi-step Gaussian input requires --no-correction: {path}")
        route_start = next((i for i, line in enumerate(lines) if line.lstrip().startswith(b"#")), None)
        if route_start is None:
            raise ValueError(f"No Gaussian route section found: {path}")
        if any(line.strip() and not line.lstrip().startswith(b"%") for line in lines[:route_start]):
            raise ValueError(f"Unsupported content before Gaussian route: {path}")
        route_end = next((i for i in range(route_start + 1, len(lines)) if not lines[i].strip()), len(lines))
        newline = next((self._line_ending(line) for line in lines if self._line_ending(line)), b"\n")
        desired = {
            b"mem": f"%mem={settings.memory_mb * 15 // 20}MB".encode("ascii"),
            b"nprocshared": f"%nprocshared={settings.cores}".encode("ascii"),
            b"chk": b"%chk=" + os.fsencode(path.stem) + b".chk",
        }
        if any(c in desired[b"chk"] for c in (b"\r", b"\n", b"\x00")):
            raise ValueError(f"Invalid checkpoint filename: {path}")
        seen = set()
        header = []
        for line in lines[:route_start]:
            match = self._directive.match(line)
            if match is None:
                header.append(line)
                continue
            key = match.group(1).lower()
            if key in seen:
                raise ValueError(f"Duplicate %{key.decode()} directive: {path}")
            seen.add(key)
            header.append(desired[key] + self._line_ending(line))
        # Insert missing Link 0 directives before the existing header, not in the route or geometry.
        missing = [value + newline for key, value in desired.items() if key not in seen]
        route = b"".join(lines[route_start:route_end])
        if settings.maxdisk_mb is not None:
            occurrences = list(self._maxdisk_key.finditer(route))
            if len(occurrences) > 1:
                raise ValueError(f"Multiple MaxDisk assignments: {path}")
            if occurrences:
                value = f"maxdisk={settings.maxdisk_mb}MB".encode("ascii")
                route, count = self._maxdisk_value.subn(value, route)
                if count != 1:
                    raise ValueError(f"Unsupported MaxDisk value: {path}")
            # No MaxDisk in the route: leave it absent, as the legacy Bash contract specifies.
        proposed = b"".join(missing + header) + route + b"".join(lines[route_end:])
        prepared = PreparedInput(path, original, proposed, identity)
        prepared.validate_replacement(info)
        return prepared

    def correct(self, path: Path, settings: SubmitSettings) -> None:
        if not settings.correction_enabled or not path.exists():
            return
        self.prepare(path, settings).apply()


# --------------------------------------------------------------------------------------
# PBS helper script management
# --------------------------------------------------------------------------------------


class PBSScriptManager:
    """Read site templates and prepare isolated PBS scripts."""

    def __init__(self, paths: Paths) -> None:
        self.paths = paths

    def read_template(self) -> str:
        try:
            return self.paths.script_file.read_text()
        except FileNotFoundError:
            return DEFAULT_SCRIPT_TEMPLATE

    @staticmethod
    def resource_settings(settings: SubmitSettings) -> dict:
        settings.validate()
        return dict(
            cores=settings.cores, memory_mb=settings.memory_mb,
            walltime=settings.walltime, queue=settings.queue,
            maxdisk_mb=settings.maxdisk_mb,
            gaussian_version=settings.gaussian_version,
        )

    def render(self, settings: SubmitSettings) -> str:
        return render_resources(self.read_template(), **self.resource_settings(settings))

    def plan(self, template: str, path: Path, settings: SubmitSettings) -> PBSJobPlan:
        return prepare_pbs_job(template, DEFAULT_SCRIPT_TEMPLATE, path,
                               force_priority=settings.force_priority,
                               **self.resource_settings(settings))

    def update(self, settings: SubmitSettings) -> None:
        """Legacy explicit update interface; never called during submission."""
        self.paths.script_file.write_text(self.render(settings))


# --------------------------------------------------------------------------------------
# Scheduler abstraction
# --------------------------------------------------------------------------------------


class Scheduler(ABC):
    @abstractmethod
    def submit(self, command: Sequence[str]) -> SubmissionResult:
        raise NotImplementedError


class PBSScheduler(Scheduler):
    """Execute qsub once; ambiguous responses are not proof of rejection."""

    def __init__(self, timeout: float = 120) -> None:
        self.timeout = timeout

    def submit(self, command: Sequence[str]) -> SubmissionResult:
        return execute_qsub(command, timeout=self.timeout)


# --------------------------------------------------------------------------------------
# Logging
# --------------------------------------------------------------------------------------


class JobLogger:
    def __init__(self, paths: Paths) -> None:
        self.paths = paths

    def append(self, message: str) -> None:
        for log in (self.paths.log_file, self.paths.full_log_file):
            with log.open("a") as handle:
                handle.write(message + "\n")
                handle.flush()
                os.fsync(handle.fileno())

    def log_line(self, qsub_output: str, job_name: str, work_dir: Optional[Path] = None) -> str:
        timestamp = datetime.now(timezone.utc).strftime("%d/%m - %H:%M")
        work_dir = str(work_dir if work_dir is not None else Path.cwd())
        prefix = "/work/gd2613/jobs/"
        if work_dir.startswith(prefix):
            work_dir = work_dir[len(prefix) :]
        def escape(value: str) -> str:
            return value.replace("%", "%25").replace("|", "%7C").replace("\r", "%0D").replace("\n", "%0A")
        return " | ".join((timestamp, escape(qsub_output), escape(job_name), escape(work_dir)))

    def show(self, selector: str) -> None:
        selector = selector.strip()
        try:
            content = self.paths.log_file.read_text()
        except FileNotFoundError:
            content = ""
        if selector.lower() == "all":
            print(content)
            return
        print("\n".join(line for line in content.splitlines() if selector in line))


# --------------------------------------------------------------------------------------
# CLI parsing (mirrors original getopts behaviour)
# --------------------------------------------------------------------------------------


@dataclass
class CLIResult:
    files: List[str]
    settings: SubmitSettings


class GaussianJobCLI:
    def __init__(
        self,
        preset_manager: PresetManager,
        logger: JobLogger,
    ) -> None:
        self.preset_manager = preset_manager
        self.logger = logger

    def parse(self, argv: Sequence[str], initial_settings: SubmitSettings) -> CLIResult:
        settings = initial_settings
        files: List[str] = []
        tokens = list(argv)
        i = 0
        aliases = {
            "help": "h", "quiet": "s", "prompt": "i", "interactive": "i",
            "dry-run": "r", "no-correction": "n", "force": "f", "show-summary": "summary",
            "logs": "l", "queue": "q", "cue": "q", "cores": "c", "nproc": "c",
            "memory": "m", "mem": "m", "walltime": "w", "gaussian-version": "g",
            "gauss": "g", "maxdisk": "d", "preset": "p", "presets": "p",
        }
        flags = {
            "s": {"quiet": True}, "i": {"quiet": False, "show_summary": True},
            "r": {"dry_run": True, "show_summary": True}, "n": {"correction_enabled": False},
            "f": {"force_priority": True}, "summary": {"show_summary": True},
        }
        valued = set("lqcmwgdp")

        def apply(option: str, value: Optional[str] = None) -> None:
            nonlocal settings
            if option == "h":
                print_usage()
                sys.exit(0)
            if option in flags:
                settings = settings.with_updates(**flags[option])
                return
            assert value is not None
            if option == "l":
                self.logger.show(value)
                sys.exit(0)
            if option == "p":
                # Editing is a distinct command, never part of a submission or dry-run.
                if value.lower() == "set" and not (tokens in (["-p", value], ["-p" + value], ["--preset", value], ["--presets", value], ["--preset=" + value], ["--presets=" + value])):
                    raise ValueError("Use gf -p set as a separate command")
                settings = self._apply_preset(value, settings)
            elif option == "q":
                settings = settings.with_updates(queue=value)
            elif option == "c":
                settings = settings.with_updates(cores=int(value))
            elif option == "m":
                settings = settings.with_updates(memory_mb=UnitParser.parse_to_mb(value))
            elif option == "w":
                settings = settings.with_updates(walltime=value)
            elif option == "g":
                settings = settings.with_updates(gaussian_version=value)
            elif option == "d":
                settings = settings.with_updates(maxdisk_mb=UnitParser.parse_to_mb(value))

        def take_value(option: str, inline: Optional[str] = None) -> str:
            nonlocal i
            if inline is None:
                if i >= len(tokens) or tokens[i] == "--":
                    raise ValueError(f"Missing argument for {option}")
                inline = tokens[i]
                i += 1
            if not inline.strip():
                raise ValueError(f"Missing argument for {option}")
            return inline

        while i < len(tokens):
            arg = tokens[i]
            i += 1
            if arg == "--":
                files.extend(tokens[i:])
                break
            if arg == "-" or not arg.startswith("-"):
                files.append(arg)
                continue
            if arg.startswith("--"):
                name, eq, inline = arg[2:].partition("=")
                option = aliases.get(name)
                if option is None:
                    raise ValueError(f"Unknown option --{name}")
                if option in valued:
                    apply(option, take_value(arg, inline if eq else None))
                elif eq:
                    raise ValueError(f"Option --{name} does not take an argument")
                else:
                    apply(option)
                continue
            for offset, option in enumerate(arg[1:], start=1):
                if option in valued:
                    apply(option, take_value("-" + option, arg[offset + 1:] or None))
                    break
                if option == "h" or option in flags:
                    apply(option)
                else:
                    raise ValueError(f"Unknown option -{option}")
        settings.validate()
        return CLIResult(files=files, settings=settings)

    def _apply_preset(self, value: str, settings: SubmitSettings) -> SubmitSettings:
        lowered = value.lower()
        if lowered == "show":
            self.preset_manager.show_presets()
            sys.exit(0)
        if lowered == "set":
            self.preset_manager.open_editor()
            sys.exit(0)
        try:
            preset_number = int(value)
        except ValueError:
            print(f"Invalid preset identifier: {value}", file=sys.stderr)
            self.preset_manager.show_presets()
            sys.exit(1)
        preset = self.preset_manager.get_preset(preset_number)
        return settings.update_from_preset(preset_number, preset)


# --------------------------------------------------------------------------------------
# Job orchestration
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PreparedBatch:
    """Bind reviewed inputs, settings and exact PBS plans to one execution."""

    settings: SubmitSettings
    jobs: Tuple[Tuple[PreparedInput, PBSJobPlan], ...]


class GaussianJobManager:
    def __init__(
        self,
        paths: Paths,
        script_manager: PBSScriptManager,
        corrector: GaussianInputCorrector,
        scheduler: Scheduler,
        logger: JobLogger,
    ) -> None:
        self.paths = paths
        self.script_manager = script_manager
        self.corrector = corrector
        self.scheduler = scheduler
        self.logger = logger
        self.journal = AttemptJournal(paths.bin_dir / ".gf-receipts")

    def prepare_environment(self, settings: SubmitSettings) -> None:
        self.paths.ensure_support_files()

    def process_jobs(self, files: Sequence[str], settings: SubmitSettings) -> int:
        if not files:
            print_usage()
            sys.exit(0)
        return self.execute_batch(self.prepare_batch(files, settings))

    def prepare_batch(self, files: Sequence[str], settings: SubmitSettings) -> PreparedBatch:
        if not files:
            raise ValueError("Select at least one input file")
        settings.validate()
        # Validate and prepare the complete requested set before any persistent writes.
        paths = [self._resolve_input_file(raw) for raw in files]
        identities = set()
        for path in paths:
            self._validate_input_file(path)
            info = path.stat()
            identity = (info.st_dev, info.st_ino)
            if identity in identities:
                raise ValueError(f"Duplicate input in this batch: {path}")
            identities.add(identity)
        prepared = [self.corrector.prepare(path, settings) for path in paths]
        template = self.script_manager.read_template()
        plans = [self.script_manager.plan(template, job.path, settings) for job in prepared]

        return PreparedBatch(settings, tuple(zip(prepared, plans)))

    def execute_batch(self, batch: PreparedBatch) -> int:
        settings = batch.settings
        batch_status = 0
        for job, plan in batch.jobs:
            path = job.path
            command = plan.command("<temporary PBS script>")

            if settings.dry_run:
                self._print_quiet_summary(path, settings, command)
                self._print_proposed_changes(job)
                print("Proposed PBS script (not written):")
                print(plan.script)
                print("Dry-run: no input or configuration writes; qsub not executed.")
                continue
            if settings.quiet and settings.show_summary:
                self._print_quiet_summary(path, settings, command)
            if not self._confirm_submission(path, settings, command, job.proposed):
                print(f"{YELLOW}\n Work aborted \n{NC}")
                continue

            job.check_unchanged()
            report = None
            try:
                with plan.staged_command() as staged:
                    self.prepare_environment(settings)
                    report = self.journal.submit_once(
                        path=path, proposed=job.proposed, script=plan.script,
                        command=staged, apply=job.apply, submit=self.scheduler.submit,
                        log=lambda job_id: self.logger.append(
                            self.logger.log_line(job_id, path.stem, path.absolute().parent)),
                    )
            except (OSError, ValueError) as exc:
                if report is not None and report.result.succeeded:
                    print(f"Accepted job {report.result.job_id}; receipt: {report.receipt}", file=sys.stderr)
                print(f"Submission blocked or bookkeeping failed: {exc}", file=sys.stderr)
                print(f"Inspect {self.journal.root} before retrying.", file=sys.stderr)
                return 2

            result = report.result
            if result.output:
                print(result.output, file=sys.stdout if result.succeeded else sys.stderr)
            if result.stdout and not result.succeeded:
                print(f"Scheduler stdout: {result.stdout}", file=sys.stderr)
            if result.stderr:
                print(f"Scheduler stderr: {result.stderr}", file=sys.stderr)
            if report.exit_code == 2:
                if result.succeeded:
                    print(f"Job {result.job_id} accepted; history incomplete: {report.history_error}", file=sys.stderr)
                print(f"Do not retry without reconciliation. Receipt: {report.receipt}", file=sys.stderr)
                return 2
            if not result.succeeded:
                batch_status = 1
                print(f"Submission not accepted. Receipt: {report.receipt}", file=sys.stderr)
                continue

            print(f"{YELLOW}\n {datetime.now(timezone.utc):%H:%M} - Work sent \n{NC}")
        return batch_status

    @staticmethod
    def _print_proposed_changes(job: PreparedInput) -> None:
        if job.original == job.proposed:
            print("Input correction: no changes")
            return
        print("Proposed input correction:")
        before = job.original.decode("utf-8", errors="replace").splitlines()
        after = job.proposed.decode("utf-8", errors="replace").splitlines()
        for line in difflib.unified_diff(before, after, fromfile="original", tofile="proposed", lineterm=""):
            print(line)

    def _confirm_submission(self, path: Path, settings: SubmitSettings, command: Sequence[str], proposed: bytes) -> bool:
        if settings.quiet:
            return True

        print(f"{YELLOW}Job overview for {path.name}{NC}")
        print(f"Input file : {path}")
        if settings.preset_loaded is not None:
            print(f"Preset loaded: {settings.preset_loaded}")
        self._interactive_preview(proposed)
        if settings.whitestripes:
            print(f"{YELLOW}{settings.whitestripes}{NC}")
        print(f"Command    : {' '.join(command)}")
        print(settings.summary())
        try:
            response = input(
                f"{RED}------------------------------Are you sure? [y/N]-------------------------------{NC}\n "
            )
        except EOFError:
            return False
        return response.strip().lower() in {"y", "yes"}

    def _print_quiet_summary(self, path: Path, settings: SubmitSettings, command: Sequence[str]) -> None:
        print(f"{YELLOW}Job overview for {path.name}{NC}")
        print(f"Input file : {path}")
        print(settings.summary())
        if settings.preset_loaded is not None:
            print(f"Preset loaded: {settings.preset_loaded}")
        if settings.whitestripes:
            print(f"{YELLOW}{settings.whitestripes}{NC}")
        mode = "Dry-run (no submission)" if settings.dry_run else "Queued submission"
        print(f"Mode       : {mode}")
        print(f"Command    : {' '.join(command)}")

    @staticmethod
    def _interactive_preview(proposed: bytes) -> None:
        print(f"{RED}--------------------------------------------------------------------------------{NC}\n")
        print(proposed.decode("utf-8", errors="replace"))
        print(f"\n{RED}--------------------------------------------------------------------------------{NC}\n")

    @staticmethod
    def _resolve_input_file(raw: str) -> Path:
        candidate = Path(raw)
        if candidate.exists():
            return candidate
        if candidate.suffix != ".com":
            alternative = candidate.with_suffix(".com")
            if alternative.exists():
                return alternative
        return candidate

    @staticmethod
    def _validate_input_file(path: Path) -> None:
        if not path.is_file():
            print(f'"{path}" is not a readable input file.', file=sys.stderr)
            sys.exit(1)
        if path.suffix.lower() != ".com":
            print(f'"{path}" is not a com file.', file=sys.stderr)
            sys.exit(1)


# --------------------------------------------------------------------------------------
# Default file templates
# --------------------------------------------------------------------------------------


DEFAULT_SCRIPT_TEMPLATE = textwrap.dedent(
    """#!/bin/sh

# submit jobs to the que with this script using the following command:
# rng4 is this script
# jobname is a name you will see in the qstat command
# name is the actual file minus .com etc it is passed into this script as ${in%.com}
#
# qsub rng -N jobname -v in=name

# batch processing commands
#PBS -l walltime=119:59:00
#PBS -lselect=1:ncpus=12:mem=48000MB:tmpspace=400gb
#PBS -j oe
#PBS -q pqph
#PBS -m ae

# load modules
#
module load gaussian/g09-d01

# check for a checkpoint file
#
# variable PBS_O_WORKDIR=directory from which the job was submited.
   test -r $PBS_O_WORKDIR/${in%.com}.chk
   if [ $? -eq 0 ]
   then
     echo "located $PBS_O_WORKDIR/${in%.com}.chk"
     cp $PBS_O_WORKDIR/${in%.com}.chk $TMPDIR/.
   else
     echo "no checkpoint file $PBS_O_WORKDIR/${in%.com}.chk"
   fi
#
# run gaussian
#
  g09 $PBS_O_WORKDIR/${in}
  cp $TMPDIR/${in%.com}.chk /$PBS_O_WORKDIR/.
  cp $TMPDIR/${in%.com}.wfx /$PBS_O_WORKDIR/.
#  cp *.chk /$PBS_O_WORKDIR/pbs_${in%.com}.chk
#  test -r $TMPDIR/fort.7
#  if [ $? -eq 0 ]
#  then
#    cp $TMPDIR/fort.7 /$PBS_O_WORKDIR/${in%.com}.mos
#  fi
# exit
"""
)


DEFAULT_PRESET_TEMPLATE = textwrap.dedent(
    """##     Here is where to list the preset for gaussian calculations
##     Each line is a preset and it is written in this way :
##             [CUE];[CORES];[MEMORY];[WALLTIME];[GAUSSIAN VERSION];[MAXDISK]
##     e.g      pqph;8;14400MB;119:59:00;d01;800GB
##
##
##-----------------------------------------------------------------------------
##
##     presets starts from next line
pqph;12;48000MB;119:59:00;d01;400GB
"""
)


# --------------------------------------------------------------------------------------
# Entry points
# --------------------------------------------------------------------------------------


def build_app() -> Tuple[GaussianJobCLI, GaussianJobManager, SubmitSettings]:
    paths = Paths()

    preset_manager = PresetManager(paths)
    logger = JobLogger(paths)
    cli = GaussianJobCLI(preset_manager, logger)

    script_manager = PBSScriptManager(paths)
    corrector = GaussianInputCorrector()
    scheduler = PBSScheduler()
    manager = GaussianJobManager(paths, script_manager, corrector, scheduler, logger)

    settings = SubmitSettings()
    return cli, manager, settings


def main(argv: Sequence[str]) -> int:
    if argv and argv[0] in ("--dashboard", "--dashboard-demo", "--dashboard-pbs"):
        from workstation import launch
        if len(argv) > 2 or (argv[0] != "--dashboard" and len(argv) != 1):
            raise ValueError("Use --dashboard [PBS_JSON_FILE], --dashboard-demo or --dashboard-pbs")
        return launch(sys.modules[__name__], demo=argv[0] == "--dashboard-demo",
                      snapshot=Path(argv[1]) if len(argv) == 2 else None,
                      manual_pbs=argv[0] == "--dashboard-pbs")
    if argv and argv[0] == "--status":
        if len(argv) != 2:
            raise ValueError("Use --status PBS_JSON_FILE as a separate command")
        report = inspect_execution_snapshot(AttemptJournal(Paths().bin_dir / ".gf-receipts"),
                                            Path(argv[1]))
        print(json.dumps(report, ensure_ascii=True, indent=2))
        return 2 if report["issues"] else 0
    if argv and argv[0] in ("--attempts", "--pending", "--attempt"):
        detail = argv[0] == "--attempt"
        if len(argv) != (2 if detail else 1):
            raise ValueError("Use --attempts, --pending or --attempt ID as a separate command")
        journal = AttemptJournal(Paths().bin_dir / ".gf-receipts")
        report = journal.inspect(pending_only=argv[0] == "--pending",
                                 attempt_id=argv[1] if detail else None)
        print(json.dumps(report, ensure_ascii=True, indent=2))
        if report["issues"]:
            return 2
        if detail and not report["attempts"]:
            return 1
        return 0
    cli, manager, settings = build_app()
    result = cli.parse(argv, settings)
    return manager.process_jobs(result.files, result.settings)


def entry_point() -> None:
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    entry_point()
