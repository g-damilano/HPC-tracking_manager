#!/usr/bin/env python3
"""Collect scoped, privacy-minimised HPC host evidence without scheduler contact."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys
import tempfile
import warnings
import zipfile
import zlib
import struct

PASS = 'PASS_SCOPED'
HOLD = 'HOLD'
FAIL = 'FAIL'
LIMIT = 32 * 1024 * 1024
PACKAGE_LIMIT = 4 * 1024 * 1024
MODULES = ('hpc_job_submitter.py', 'pbs_job.py', 'submission.py', 'workstation.py')
COMMANDS = ('sh', 'bash', 'sed', 'sha256sum', 'mktemp', 'cp', 'mv', 'rm', 'rmdir', 'qsub', 'qstat', 'g09')
STATES = frozenset('QRHWSUETMBXF')
JOB_ID = re.compile(r'[0-9]+(?:\[[0-9]*\])?(?:\.[A-Za-z0-9_.-]+)?(?:@[A-Za-z0-9_.-]+)?', re.ASCII)


def check(status, detail, **observations):
    return dict(status=status, detail=detail, **observations)


def error_kind(exc):
    # Exception strings may expose usernames, paths, hostnames or raw job data.
    return type(exc).__name__


def read_regular(path, limit):
    flags = os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise ValueError('not a regular file')
        if before.st_size > limit:
            raise ValueError('size limit exceeded')
        with os.fdopen(fd, 'rb', closefd=False) as handle:
            raw = handle.read(limit + 1)
        after = os.fstat(fd)
        if len(raw) > limit or len(raw) != before.st_size or (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError('oversize or changing file')
        return raw
    finally:
        os.close(fd)


def unique_object(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError('duplicate JSON key')
        out[key] = value
    return out


def invalid_constant(_):
    raise ValueError('invalid JSON constant')


def decode_json(raw):
    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)


def runtime_checks():
    version = list(sys.version_info[:3])
    commands = {name: bool(shutil.which(name)) for name in COMMANDS}
    result = {
        'python': check(PASS if version[:2] >= [3, 9] else FAIL,
                        'Declared Python minimum is 3.9; this is not a regression run.', version=version),
        'posix': check(PASS if os.name == 'posix' else FAIL, 'POSIX runtime required for the tested terminal and storage workflows.'),
        'commands': {name: check(PASS if available else HOLD,
                                 'Executable found on current PATH; not executed.' if available
                                 else 'Not found on current PATH; module/node context may differ.')
                     for name, available in commands.items()},
        'module_environment': check(HOLD, 'Shell module and compute-node Gaussian conventions require separate evidence.'),
    }
    try:
        import curses
    except ImportError:
        result['curses'] = check(FAIL, 'Cannot import curses in this interpreter.')
    else:
        input_tty, output_tty = sys.stdin.isatty(), sys.stdout.isatty()
        stream = sys.stdout if output_tty else sys.stderr if sys.stderr.isatty() else None
        if not input_tty or stream is None:
            result['curses'] = check(HOLD, 'curses imports, but no interactive input/output terminal was observed.',
                                     input_tty=input_tty, output_tty=output_tty)
        else:
            try:
                curses.setupterm(fd=stream.fileno())
                size = os.get_terminal_size(stream.fileno())
            except (OSError, curses.error) as exc:
                result['curses'] = check(FAIL, 'Terminal capability check failed.', error=error_kind(exc))
            else:
                result['curses'] = check(PASS if size.columns >= 60 and size.lines >= 18 else HOLD,
                                         'Terminfo and terminal size checked; actual interactive rendering still requires a user task.',
                                         input_tty=input_tty, output_tty=output_tty,
                                         columns=size.columns, rows=size.lines)
    return result


def package_check(path, expected):
    if path is None:
        return check(HOLD, 'No executable supplied. Verify the exact build before native use.')
    try:
        raw = read_regular(path, PACKAGE_LIMIT)
        if hashlib.sha256(raw).hexdigest() != expected.lower():
            return check(FAIL, 'Executable SHA-256 does not match the supplied pin.')
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            required = set(MODULES) | {'__main__.py', 'gf-manifest.json'}
            if len(names) != len(required) or set(names) != required:
                return check(FAIL, 'Unexpected or duplicate executable archive entries.')
            if sum(info.file_size for info in infos) > PACKAGE_LIMIT:
                return check(FAIL, 'Uncompressed executable archive exceeds limit.')
            manifest = decode_json(archive.read('gf-manifest.json'))
            expected_sources = set(MODULES) | {'__main__.py'}
            if (not isinstance(manifest, dict) or type(manifest.get('schema')) is not int or manifest['schema'] != 1
                    or manifest.get('python_minimum') != '3.9'
                    or not isinstance(manifest.get('files'), dict)
                    or set(manifest['files']) != expected_sources):
                return check(FAIL, 'Unsupported executable source manifest.')
            for name in sorted(expected_sources):
                content = archive.read(name)
                if hashlib.sha256(content).hexdigest() != manifest['files'][name]:
                    return check(FAIL, 'Executable source manifest mismatch.')
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore')
                    compile(content, name, 'exec')
    except (OSError, ValueError, TypeError, KeyError, SyntaxError, RuntimeError, EOFError, OverflowError, struct.error, zlib.error, zipfile.BadZipFile, RecursionError) as exc:
        return check(FAIL, 'Executable could not be verified or compiled.', error=error_kind(exc))
    return check(PASS, 'Pinned executable, embedded source digests and local syntax compile verified; no code executed.',
                 sha256=expected.lower(), sources=len(expected_sources))


def filesystem_check(directory):
    if directory is None:
        return check(HOLD, 'No explicit test directory supplied; no storage writes performed.')
    observations = {}
    try:
        with tempfile.TemporaryDirectory(prefix='.gf-preflight-', dir=directory) as temp:
            root = Path(temp)
            source, target, replacement = root / 'source', root / 'target', root / 'replacement'
            source.write_bytes(b'original synthetic bytes')
            replacement.write_bytes(b'replacement synthetic bytes')
            try:
                source.chmod(0o640)
                observations['file_mode'] = check(PASS if stat.S_IMODE(source.stat().st_mode) == 0o640 else FAIL,
                                                  'Synthetic file permission roundtrip.')
            except OSError as exc:
                observations['file_mode'] = check(FAIL, 'Permission roundtrip failed.', error=error_kind(exc))
            try:
                os.link(source, target)
                exclusive = False
                try:
                    os.link(replacement, target)
                except FileExistsError:
                    exclusive = True
                ok = exclusive and target.read_bytes() == source.read_bytes() and target.stat().st_ino == source.stat().st_ino
                observations['exclusive_link'] = check(PASS if ok else FAIL, 'Same-directory no-clobber hard-link publication.')
            except OSError as exc:
                observations['exclusive_link'] = check(FAIL, 'Hard-link publication failed.', error=error_kind(exc))
            try:
                target.unlink(missing_ok=True)
                target.write_bytes(b'old synthetic bytes')
                os.replace(replacement, target)
                ok = target.read_bytes() == b'replacement synthetic bytes' and not replacement.exists()
                observations['replace'] = check(PASS if ok else FAIL, 'Same-directory replacement of disposable files.')
            except OSError as exc:
                observations['replace'] = check(FAIL, 'Replacement failed.', error=error_kind(exc))
            try:
                with source.open('ab') as handle:
                    handle.write(b'\nfsync probe')
                    handle.flush()
                    os.fsync(handle.fileno())
                observations['file_fsync'] = check(PASS, 'File fsync returned successfully.')
            except OSError as exc:
                observations['file_fsync'] = check(FAIL, 'File fsync failed.', error=error_kind(exc))
            try:
                fd = os.open(root, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
                observations['directory_fsync'] = check(PASS, 'Directory fsync returned successfully.')
            except OSError as exc:
                observations['directory_fsync'] = check(FAIL, 'Directory fsync failed.', error=error_kind(exc))
            if hasattr(os, 'setxattr') and hasattr(os, 'getxattr'):
                try:
                    os.setxattr(source, 'user.gf-preflight', b'synthetic')
                    ok = os.getxattr(source, 'user.gf-preflight') == b'synthetic'
                    observations['xattr'] = check(PASS if ok else FAIL, 'User extended-attribute roundtrip.')
                except OSError as exc:
                    observations['xattr'] = check(HOLD, 'Extended-attribute roundtrip unavailable; site metadata policy remains open.', error=error_kind(exc))
            else:
                observations['xattr'] = check(HOLD, 'Interpreter does not expose user extended attributes.')
    except OSError as exc:
        return check(FAIL, 'Could not create, test or clean up the private disposable directory.',
                     error=error_kind(exc), checks=observations)
    statuses = {value['status'] for value in observations.values()}
    status = FAIL if FAIL in statuses else HOLD if HOLD in statuses else PASS
    return check(status, 'Synthetic storage operations only; no guarantee of crash durability, concurrency or compute-node behavior.', checks=observations)


def value_kind(value):
    return {str: 'text', int: 'integer', float: 'number', bool: 'boolean', dict: 'object', list: 'array', type(None): 'null'}.get(type(value), 'other')


def snapshot_check(path):
    if path is None:
        return check(HOLD, 'No existing PBS JSON supplied; no scheduler was queried.')
    try:
        data = decode_json(read_regular(path, LIMIT))
        if not isinstance(data, dict) or not isinstance(data.get('Jobs'), dict):
            raise ValueError('invalid envelope')
        if any(not isinstance(data.get(key), str) or not data[key].strip() for key in ('pbs_server', 'pbs_version')):
            raise ValueError('invalid server or version')
        stamp = data.get('timestamp')
        if type(stamp) is not int or stamp < 0:
            raise ValueError('invalid timestamp')
        datetime.fromtimestamp(stamp, timezone.utc)
    except (OSError, ValueError, TypeError, OverflowError, RecursionError) as exc:
        return check(FAIL, 'Snapshot does not meet the required JSON envelope or file boundary.', error=error_kind(exc))
    jobs = data['Jobs']
    kinds = Counter()
    states = Counter()
    fields = {key: Counter() for key in ('ctime', 'qtime', 'stime', 'Exit_status', 'substate', 'queue',
                                          'Resource_List', 'resources_used', 'Resource_List.ncpus',
                                          'Resource_List.mem', 'Resource_List.walltime', 'resources_used.ncpus',
                                          'resources_used.mem', 'resources_used.walltime', 'resources_used.cput')}
    for job_id, job in jobs.items():
        if not JOB_ID.fullmatch(job_id):
            kinds['unsupported'] += 1
        elif '@' in job_id:
            kinds['routed'] += 1
        elif '.' not in job_id:
            kinds['bare'] += 1
        else:
            kinds['server_qualified'] += 1
        if not isinstance(job, dict):
            states['malformed_record'] += 1
            continue
        state = job.get('job_state')
        states[state if isinstance(state, str) and state in STATES else 'unknown_or_missing'] += 1
        for key, counts in fields.items():
            first, separator, second = key.partition('.')
            source = job.get(first) if separator else job
            name = second if separator else first
            counts[value_kind(source[name]) if isinstance(source, dict) and name in source else 'missing'] += 1
    version = data['pbs_version']
    safe_version = version if re.fullmatch(r'[0-9]{1,4}(?:\.[0-9]{1,4}){1,3}', version) else None
    expected_kinds = {
        'ctime': {'text', 'integer'}, 'qtime': {'text', 'integer'}, 'stime': {'text', 'integer'},
        'Exit_status': {'text', 'integer'}, 'substate': {'text', 'integer'}, 'queue': {'text'},
        'Resource_List': {'object'}, 'resources_used': {'object'},
        'Resource_List.ncpus': {'text', 'integer'}, 'resources_used.ncpus': {'text', 'integer'},
        'Resource_List.mem': {'text'}, 'resources_used.mem': {'text'},
        'Resource_List.walltime': {'text'}, 'resources_used.walltime': {'text'}, 'resources_used.cput': {'text'},
    }
    shape_issues = {key: sum(count for kind, count in fields[key].items() if kind not in allowed | {'missing'})
                    for key, allowed in expected_kinds.items()}
    shape_issues = {key: count for key, count in shape_issues.items() if count}
    anomaly = bool(states['malformed_record'] or states['unknown_or_missing'] or
                   kinds['unsupported'] or kinds['bare'] or kinds['routed'] or shape_issues or safe_version is None)
    future = stamp > datetime.now(timezone.utc).timestamp()
    return check(HOLD if anomaly or future or not jobs else PASS,
                 'Aggregate envelope/field-shape check only; no correlation, accounting or parser acceptance inferred.',
                 job_count=len(jobs), valid_record_count=len(jobs) - states['malformed_record'],
                 id_shapes=dict(kinds), state_counts=dict(states), field_shape_issues=shape_issues,
                 field_types={key: dict(counts) for key, counts in fields.items()},
                 numeric_pbs_version=safe_version, snapshot_clock_future=future)


def collect(package=None, expected=None, directory=None, snapshot=None):
    if (package is None) != (expected is None) or expected is not None and not re.fullmatch(r'[0-9a-fA-F]{64}', expected):
        raise ValueError('Supply --package and its full --expected-sha256 together.')
    runtime = runtime_checks()
    package_result = package_check(package, expected)
    storage = filesystem_check(directory)
    snapshot_result = snapshot_check(snapshot)
    checks = [runtime['python'], runtime['posix'], runtime['curses'], package_result, storage, snapshot_result]
    return dict(schema=1, scope='host preflight only; no scheduler command or job execution',
                runtime=runtime, package=package_result, storage=storage, snapshot=snapshot_result,
                known_blocker=any(result['status'] == FAIL for result in checks),
                native_gates={
                    'N1': check(HOLD, 'Confirm site PBS/Gaussian versions, module/template and interactive terminal behavior.'),
                    'N2': check(HOLD, 'Confirm authorized qstat invocation, real snapshot schema and clock semantics.'),
                    'N3': check(HOLD, 'Confirm job identity and accounting retention with known jobs.'),
                    'N4': check(HOLD, 'Operator-confirmed reconciliation and exclusion of active attempts.'),
                    'N5': check(HOLD, 'Confirm native storage, PBS spooling and Gaussian behavior separately.'),
                })


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path, help='Existing gf-python executable to verify, never execute')
    parser.add_argument('--expected-sha256', help='Full pinned executable SHA-256 from the exact checkpoint')
    parser.add_argument('--probe-directory', type=Path, help='Existing directory for disposable storage tests (optional writes)')
    parser.add_argument('--snapshot', type=Path, help='Existing PBS JSON file to audit privately; no scheduler call')
    args = parser.parse_args(argv)
    try:
        report = collect(args.package, args.expected_sha256, args.probe_directory, args.snapshot)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 2 if report['known_blocker'] else 0


if __name__ == '__main__':
    sys.exit(main())
