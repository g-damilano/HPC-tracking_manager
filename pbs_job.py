"""Pure PBS job preparation and isolated script staging; no scheduler access."""
from __future__ import annotations

import re
import shlex
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional


_SELECT = re.compile(r"^\s*#PBS\s+-l\s*select=(.*)$")
_WALL = re.compile(r"^\s*#PBS\s+-l\s*walltime=(.*)$")
_QUEUE = re.compile(r"^\s*#PBS\s+-q(?:\s+.*)?$")
_MODULE = re.compile(r"^\s*module\s+load\s+gaussian/g09-[A-Za-z0-9_.-]+\s*$")


def _header_end(lines: list[str]) -> int:
    return next((i for i, line in enumerate(lines)
                 if line.strip() and not line.lstrip().startswith('#')), len(lines))


def render_resources(template: str, *, cores: int, memory_mb: int, walltime: str,
                     queue: str, maxdisk_mb: Optional[int],
                     gaussian_version: Optional[str]) -> str:
    """Render one single-chunk PBS resource header, retaining other site options."""
    if cores <= 0 or memory_mb <= 0 or (maxdisk_mb is not None and maxdisk_mb <= 0):
        raise ValueError('PBS resources must be positive')
    if not re.fullmatch(r'[0-9]+:[0-5][0-9]:[0-5][0-9]', walltime):
        raise ValueError('Invalid PBS walltime')
    if not re.fullmatch(r'[A-Za-z0-9_.@-]+', queue):
        raise ValueError('Invalid PBS queue')
    if gaussian_version is not None and not re.fullmatch(r'[A-Za-z0-9_.-]+', gaussian_version):
        raise ValueError('Invalid Gaussian module version')
    lines = template.splitlines()
    if not lines or not lines[0].startswith('#!'):
        raise ValueError('PBS template requires a shell shebang')
    end = _header_end(lines)
    if any(line.lstrip().startswith('#PBS') for line in lines[end:]):
        raise ValueError('PBS directives must precede executable lines')
    header, body = lines[:end], lines[end:]
    found = set()
    result = []
    for line in header:
        select = _SELECT.fullmatch(line)
        wall = _WALL.fullmatch(line)
        q = _QUEUE.fullmatch(line)
        if select:
            key = 'select'
            fields = select.group(1).split(':')
            if fields[0] != '1' or any(not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*=[A-Za-z0-9_.-]+', v) for v in fields[1:]):
                raise ValueError('Unsupported PBS select syntax; retain and review the site template')
            keys = [field.split('=', 1)[0] for field in fields[1:]]
            if len(keys) != len(set(keys)):
                raise ValueError('Duplicate PBS select resource')
            extra = [field for field in fields[1:] if field.split('=', 1)[0] not in {'ncpus', 'mem', 'tmpspace'}]
            replacement = [f'ncpus={cores}', f'mem={memory_mb}MB'] + extra
            if maxdisk_mb is not None:
                replacement.append(f'tmpspace={maxdisk_mb}MB')
            rendered = '#PBS -lselect=1:' + ':'.join(replacement)
        elif wall:
            key = 'walltime'
            if not re.fullmatch(r'[0-9]+:[0-5][0-9]:[0-5][0-9]', wall.group(1)):
                raise ValueError('Unsupported PBS walltime directive')
            rendered = f'#PBS -l walltime={walltime}'
        elif q:
            key = 'queue'
            if not re.fullmatch(r'\s*#PBS\s+-q\s+[A-Za-z0-9_.@-]+\s*', line):
                raise ValueError('Unsupported PBS queue directive')
            rendered = '' if queue.upper() == 'PUBLIC' else f'#PBS -q {queue}'
        else:
            if line.lstrip().startswith('#PBS') and re.search(r'(?:\s-l\s*(?:select|walltime|nodes|ncpus|mem|tmpspace)\s*=|\s-l[^\n]*[, :]\s*(?:select|walltime|nodes|ncpus|mem|tmpspace)\s*=|\s-q)', line):
                raise ValueError('Unrecognised resource directive; review the site template')
            result.append(line)
            continue
        if key in found:
            raise ValueError(f'Duplicate PBS {key} directive')
        found.add(key)
        if rendered:
            result.append(rendered)
    if 'select' not in found:
        select = f'#PBS -lselect=1:ncpus={cores}:mem={memory_mb}MB'
        if maxdisk_mb is not None:
            select += f':tmpspace={maxdisk_mb}MB'
        result.append(select)
    if 'walltime' not in found:
        result.append(f'#PBS -l walltime={walltime}')
    if 'queue' not in found and queue.upper() != 'PUBLIC':
        result.append(f'#PBS -q {queue}')
    if gaussian_version is not None:
        matches = [i for i, line in enumerate(body) if _MODULE.fullmatch(line)]
        if len(matches) != 1:
            raise ValueError('Cannot identify a single Gaussian module load in the site template')
        body[matches[0]] = f'module load gaussian/g09-{gaussian_version}'
    return '\n'.join(result + body) + '\n'


def _body_signature(template: str) -> list[str]:
    """Ignore comments and resource header; normalise only the known module line."""
    return ['<gaussian-module>' if _MODULE.fullmatch(line) else line.strip()
            for line in template.splitlines() if line.strip() and not line.lstrip().startswith('#')]


@dataclass(frozen=True)
class PBSJobPlan:
    script: str
    job_name: str
    force_priority: bool
    legacy_input: Optional[str] = None

    def command(self, script_path: str) -> list[str]:
        argv = ['qsub']
        if self.force_priority:
            argv.extend(['-p', '100'])
        argv.extend(['-N', self.job_name])
        if self.legacy_input is not None:
            argv.extend(['-v', f'in={self.legacy_input}'])
        return argv + [script_path]

    @contextmanager
    def staged_command(self) -> Iterator[list[str]]:
        """Keep a private script alive for the synchronous qsub call only."""
        with tempfile.TemporaryDirectory(prefix='gf-pbs-') as directory:
            path = Path(directory) / 'job.pbs'
            path.write_text(self.script, encoding='utf-8')
            path.chmod(0o700)
            yield self.command(str(path))


def prepare_job(template: str, legacy_template: str, input_path: Path, *,
                cores: int, memory_mb: int, walltime: str, queue: str,
                maxdisk_mb: Optional[int], gaussian_version: Optional[str],
                force_priority: bool, submission_dir: Optional[Path] = None) -> PBSJobPlan:
    """Prepare a job without modifying its input, template, or local environment.

    Stock runner: bind an explicit absolute input path and copy artifacts back to
    its parent. Custom runner: preserve its historical extensionless in= argument
    only for direct-child, simple .com filenames. Other custom contracts need review.
    """
    cwd = (submission_dir or Path.cwd()).absolute()
    path = input_path.absolute()
    if path.suffix.lower() != '.com' or any(c in str(path) for c in '\r\n\x00'):
        raise ValueError('Invalid Gaussian input filename')
    name = re.sub(r'[^A-Za-z0-9_-]', '_', path.stem)
    if not name or not name[0].isalpha():
        name = 'g_' + name
    name = name[:15]
    rendered = render_resources(template, cores=cores, memory_mb=memory_mb,
                                walltime=walltime, queue=queue, maxdisk_mb=maxdisk_mb,
                                gaussian_version=gaussian_version)
    if (template.splitlines()[0] != legacy_template.splitlines()[0]
            or _body_signature(template) != _body_signature(legacy_template)):
        if path.parent != cwd or path.suffix != '.com' or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', path.stem):
            raise ValueError('Custom PBS template requires a simple .com file in the submission directory; review its input contract')
        return PBSJobPlan(rendered, name, force_priority, path.stem)
    # Only the recognised stock executable body is replaced. Preserve PBS options
    # and the resolved module line. Never persist this rendered job to ~/.rng.
    lines = rendered.splitlines()
    end = _header_end(lines)
    module = lines[end]
    if not _MODULE.fullmatch(module):
        raise ValueError('Stock PBS module line could not be identified')
    q = shlex.quote
    script = '\n'.join(lines[:end]) + '\n' + f'''# Generated stock Gaussian runner: exact job input and private scratch contract.
input={q(str(path))}
work_dir={q(str(path.parent))}
stem={q(path.stem)}
: "${{TMPDIR:?PBS scratch directory is required}}"
[ -d "$TMPDIR" ] || exit 1
TMPDIR=$(cd "$TMPDIR" && pwd -P) || exit 1
export TMPDIR
cd "$work_dir" || exit 1
work_dir=$(pwd -P) || exit 1
{module} || exit 1
# Compare content, not timestamps; a restored checkpoint is not a new result.
gf_signature() {{
    if [ -L "$1" ]; then
        printf 'Unsupported artifact symlink: %s\n' "$1" >&2
        return 1
    elif [ ! -e "$1" ]; then
        printf 'missing\n'
    elif [ -f "$1" ]; then
        sha256sum < "$1"
    else
        printf 'Unsupported non-regular artifact: %s\n' "$1" >&2
        return 1
    fi
}}
gf_publish() {{
    extension=$1
    work_before=$2
    scratch_before=$3
    src="$TMPDIR/$stem.$extension"
    dst="$work_dir/$stem.$extension"
    scratch_after=$(gf_signature "$src") || return 1
    [ "$scratch_after" != missing ] || return 0
    [ "$scratch_after" != "$scratch_before" ] || return 0
    work_after=$(gf_signature "$dst") || work_after=unavailable
    [ "$scratch_after" != "$work_after" ] || return 0
    # Stage on the destination filesystem; never truncate the previous result.
    recovery=$(mktemp -d "$work_dir/.gf-recovery.XXXXXXXX") || return 1
    candidate="$recovery/$stem.$extension"
    if ! cp -p "$src" "$candidate"; then
        printf 'Artifact copy failed; inspect %s\n' "$recovery" >&2
        return 1
    fi
    candidate_signature=$(gf_signature "$candidate") || return 1
    if [ "$candidate_signature" != "$scratch_after" ]; then
        printf 'Artifact changed during copy; inspect %s\n' "$candidate" >&2
        return 1
    fi
    work_after=$(gf_signature "$dst") || work_after=unavailable
    if [ "$work_after" = "$candidate_signature" ]; then
        rm "$candidate" && rmdir "$recovery" || return 1
    elif [ "$work_after" = "$work_before" ]; then
        if ! mv -f "$candidate" "$dst"; then
            printf 'Artifact publication failed; preserved at %s\n' "$candidate" >&2
            return 1
        fi
        rmdir "$recovery" || return 1
    else
        printf 'Artifact conflict: work-directory result retained; scratch result preserved at %s\n' "$candidate" >&2
        return 1
    fi
}}
if [ "$TMPDIR" != "$work_dir" ]; then
    command -v sha256sum >/dev/null 2>&1 && command -v mktemp >/dev/null 2>&1 || exit 1
    chk_before=$(gf_signature "$work_dir/$stem.chk") || exit 1
    wfx_before=$(gf_signature "$work_dir/$stem.wfx") || exit 1
    chk_scratch_before=$(gf_signature "$TMPDIR/$stem.chk") || exit 1
    wfx_scratch_before=$(gf_signature "$TMPDIR/$stem.wfx") || exit 1
    if [ "$chk_before" != missing ]; then
        cp "$work_dir/$stem.chk" "$TMPDIR/$stem.chk" || exit 1
        chk_scratch_before=$(gf_signature "$TMPDIR/$stem.chk") || exit 1
        [ "$chk_scratch_before" = "$chk_before" ] || exit 1
    fi
fi
g09 "$input"
gaussian_status=$?
copy_status=0
if [ "$TMPDIR" != "$work_dir" ]; then
    gf_publish chk "$chk_before" "$chk_scratch_before" || copy_status=1
    gf_publish wfx "$wfx_before" "$wfx_scratch_before" || copy_status=1
fi
if [ "$gaussian_status" -ne 0 ]; then
    exit "$gaussian_status"
fi
exit "$copy_status"
'''
    return PBSJobPlan(script, name, force_priority)
