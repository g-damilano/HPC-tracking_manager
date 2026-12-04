#!/usr/bin/env python3
"""Build/remove a side-by-side gf-python zip application without changing gf or job data."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import zipfile


MODULES = ('hpc_job_submitter.py', 'pbs_job.py', 'submission.py', 'workstation.py')
COMMAND = 'gf-python'
MAIN = b'''import sys
if sys.version_info < (3, 9):
    sys.exit("gf-python requires Python 3.9 or later")
from hpc_job_submitter import entry_point
entry_point()
'''


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def archive_bytes(source: Path) -> bytes:
    """Include only the runtime modules, an entry point and their manifest."""
    files = {name: (source / name).read_bytes() for name in MODULES}
    for name, data in files.items():
        compile(data, name, 'exec')
    files['__main__.py'] = MAIN
    manifest = dict(schema=1, python_minimum='3.9',
                    files={name: sha256(data) for name, data in files.items()})
    files['gf-manifest.json'] = (json.dumps(manifest, sort_keys=True, indent=2) + '\n').encode()
    # Use stored ZIP entries and fixed metadata for deterministic source packaging.
    stream = io.BytesIO(b'#!/usr/bin/env python3\n')
    stream.seek(0, io.SEEK_END)
    with zipfile.ZipFile(stream, mode='w', compression=zipfile.ZIP_STORED) as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(info, data)
    return stream.getvalue()


def build(source: Path, directory: Path) -> tuple[Path, str]:
    """Publish a fully written executable, refusing every existing target."""
    data = archive_bytes(source)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / COMMAND
    if target.exists() or target.is_symlink():
        raise FileExistsError(f'Refusing to overwrite {target}')
    fd, name = tempfile.mkstemp(prefix='.gf-build-', dir=directory)
    stage = Path(name)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        stage.chmod(0o755)
        # Same-filesystem hard link publishes without clobbering even if target
        # appeared after the preliminary check. Fail rather than fall back to overwrite.
        os.link(stage, target)
    finally:
        stage.unlink()
    return target, sha256(data)


def remove(directory: Path, expected: str) -> Path:
    """Remove only the exact known executable; leave user state and gf untouched."""
    if not re.fullmatch(r'[0-9a-fA-F]{64}', expected):
        raise ValueError('Rollback requires the full SHA-256 printed by build')
    target = directory / COMMAND
    if not stat.S_ISREG(target.lstat().st_mode) or target.is_symlink():
        raise ValueError(f'Refusing to remove a non-regular executable: {target}')
    if sha256(target.read_bytes()) != expected.lower():
        raise ValueError(f'Refusing to remove {target}: SHA-256 mismatch')
    target.unlink()
    return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('build', 'remove'))
    parser.add_argument('--directory', type=Path, default=Path('dist'),
                        help='Destination containing gf-python (default: ./dist)')
    parser.add_argument('--sha256', help='Required known executable digest for remove')
    args = parser.parse_args(argv)
    try:
        if args.action == 'build':
            if args.sha256 is not None:
                raise ValueError('--sha256 is used only for remove')
            target, digest = build(Path(__file__).resolve().parent, args.directory)
            print(f'Built {target}\nSHA-256: {digest}')
        else:
            if args.sha256 is None:
                raise ValueError('Remove requires --sha256')
            print(f'Removed {remove(args.directory, args.sha256)}')
    except (ValueError, OSError, SyntaxError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
