"""Qualification-tool controls: disposable inputs, no real scheduler or user state."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

from tools import site_preflight as p


class PreflightTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.snapshot = self.root / 'private-snapshot.json'

    def fixture(self, jobs, **changes):
        data = dict(timestamp=int(time.time()) - 5, pbs_version='19.1.1',
                    pbs_server='SECRET-server', Jobs=jobs)
        data.update(changes)
        self.snapshot.write_text(json.dumps(data))
        return p.snapshot_check(self.snapshot)

    def make_package(self, *, invalid=False, wrong_manifest=False, extra=False):
        path = self.root / 'gf-python'
        files = {name: b'raise RuntimeError("must never execute")\n' for name in p.MODULES}
        files['__main__.py'] = b'raise RuntimeError("must never execute")\n'
        if invalid:
            files['submission.py'] = b'def invalid(:\n'
        manifest = {'schema': 1, 'python_minimum': '3.9',
                    'files': {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}}
        if wrong_manifest:
            manifest['files']['submission.py'] = '0' * 64
        files['gf-manifest.json'] = json.dumps(manifest).encode()
        if extra:
            files['../unexpected'] = b'not permitted'
        path.write_bytes(b'#!/usr/bin/env python3\n')
        with zipfile.ZipFile(path, 'a') as archive:
            for name, data in files.items():
                archive.writestr(name, data)
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    def test_default_is_read_only_and_native_gates_held(self):
        before = list(self.root.iterdir())
        with patch('subprocess.run', side_effect=AssertionError('executed command')), \
                patch('tempfile.TemporaryDirectory', side_effect=AssertionError('created directory')):
            result = p.collect()
        self.assertEqual(list(self.root.iterdir()), before)
        self.assertEqual({v['status'] for v in result['native_gates'].values()}, {p.HOLD})
        self.assertEqual(result['storage']['status'], p.HOLD)
        self.assertEqual(result['package']['status'], p.HOLD)
        self.assertEqual(result['snapshot']['status'], p.HOLD)

    def test_path_checks_report_presence_only(self):
        with patch('shutil.which', side_effect=lambda name: '/SECRET/path' if name == 'qstat' else None) as which:
            result = p.runtime_checks()
        self.assertEqual(which.call_count, len(p.COMMANDS))
        self.assertEqual(result['commands']['qstat']['status'], p.PASS)
        self.assertEqual(result['commands']['qsub']['status'], p.HOLD)
        self.assertNotIn('SECRET', json.dumps(result))

    def test_pinned_package_verified_without_executing_source(self):
        path, digest = self.make_package()
        result = p.package_check(path, digest)
        self.assertEqual(result['status'], p.PASS)
        self.assertEqual(result['sha256'], digest)
        self.assertEqual(result['sources'], 5)

    def test_package_mismatch_is_not_accepted(self):
        path, _ = self.make_package()
        result = p.package_check(path, '0' * 64)
        self.assertEqual(result['status'], p.FAIL)
        self.assertNotIn(str(path), json.dumps(result))

    def test_invalid_syntax_manifest_and_unexpected_entry(self):
        for kwargs in ({'invalid': True}, {'wrong_manifest': True}, {'extra': True}):
            with self.subTest(kwargs=kwargs):
                path, digest = self.make_package(**kwargs)
                self.assertEqual(p.package_check(path, digest)['status'], p.FAIL)

    def test_pairing_and_full_digest_required(self):
        path, digest = self.make_package()
        for args in ((path, None), (None, digest), (path, 'bad')):
            with self.subTest(args=args), self.assertRaises(ValueError):
                p.collect(package=args[0], expected=args[1])

    @unittest.skipUnless(os.name == 'posix', 'requires POSIX synthetic directory checks')
    def test_storage_operations_and_cleanup_leave_existing_data_untouched(self):
        protected = self.root / 'existing.com'
        protected.write_bytes(b'protected')
        result = p.filesystem_check(self.root)
        self.assertIn(result['status'], (p.PASS, p.HOLD), result)
        for field in ('file_mode', 'exclusive_link', 'replace', 'file_fsync', 'directory_fsync'):
            self.assertEqual(result['checks'][field]['status'], p.PASS, field)
        self.assertEqual(list(self.root.iterdir()), [protected])
        self.assertEqual(protected.read_bytes(), b'protected')

    def test_storage_failure_is_visible_and_cleans_up(self):
        with patch('os.link', side_effect=OSError('SECRET filesystem path')):
            result = p.filesystem_check(self.root)
        self.assertEqual(result['status'], p.FAIL)
        self.assertEqual(result['checks']['exclusive_link']['status'], p.FAIL)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertNotIn('SECRET', json.dumps(result))

    @unittest.skipUnless(os.name == 'posix', 'requires POSIX directory fsync')
    def test_directory_fsync_failure_is_not_a_storage_pass(self):
        import stat
        real_sync = os.fsync
        def fail_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError('SECRET directory')
            return real_sync(fd)
        with patch('os.fsync', side_effect=fail_directory):
            result = p.filesystem_check(self.root)
        self.assertEqual(result['status'], p.FAIL)
        self.assertEqual(result['checks']['directory_fsync']['status'], p.FAIL)
        self.assertEqual(result['checks']['file_fsync']['status'], p.PASS)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertNotIn('SECRET', json.dumps(result))

    def test_missing_directory_is_not_created(self):
        missing = self.root / 'missing'
        self.assertEqual(p.filesystem_check(missing)['status'], p.FAIL)
        self.assertFalse(missing.exists())

    def test_snapshot_projection_does_not_disclose_values_or_ids(self):
        result = self.fixture({'123.SECRET-host': {
            'job_state': 'R', 'Job_Owner': 'SECRET-user', 'Variable_List': 'SECRET-token',
            'Job_Name': 'SECRET-calculation', 'queue': 'SECRET-queue',
            'Resource_List': {'ncpus': 8, 'mem': '16gb', 'walltime': '1:00:00', 'SECRET-attr': 'SECRET'},
            'ctime': 'SECRET-time', 'resources_used': {'walltime': '0:01:00'}},
            '124.SECRET-host': {'job_state': 'F', 'Exit_status': 0}})
        self.assertEqual(result['status'], p.PASS)
        self.assertEqual(result['job_count'], 2)
        self.assertEqual(result['state_counts'], {'R': 1, 'F': 1})
        self.assertEqual(result['field_types']['Resource_List.ncpus'], {'integer': 1, 'missing': 1})
        rendered = json.dumps(result)
        self.assertNotIn('SECRET', rendered)
        self.assertNotIn('123.', rendered)
        self.assertNotIn('16gb', rendered)

    def test_snapshot_shape_and_unknowns_stay_held(self):
        result = self.fixture({'1': {'job_state': 'R'}, '2.s@dest': {'job_state': 'F'},
                               'BAD-SECRET': {'job_state': 'SECRET'},
                               '3.s': {'job_state': 'R', 'Resource_List': ['SECRET'], 'ctime': True},
                               '4.s': None})
        self.assertEqual(result['status'], p.HOLD)
        self.assertEqual(result['valid_record_count'], 4)
        self.assertEqual(result['id_shapes']['bare'], 1)
        self.assertEqual(result['id_shapes']['routed'], 1)
        self.assertEqual(result['field_shape_issues'], {'ctime': 1, 'Resource_List': 1})
        self.assertNotIn('SECRET', json.dumps(result))

    def test_empty_future_and_unredactable_version_held(self):
        for jobs, changes in (({}, {}), ({'1.s': {'job_state': 'R'}}, {'timestamp': int(time.time()) + 600}),
                              ({'1.s': {'job_state': 'R'}}, {'pbs_version': 'SECRET-version'})):
            with self.subTest(changes=changes):
                result = self.fixture(jobs, **changes)
                self.assertEqual(result['status'], p.HOLD)
                self.assertNotIn('SECRET', json.dumps(result))

    def test_invalid_envelope_duplicate_keys_and_nan_fail_privately(self):
        for changes in ({'timestamp': True}, {'timestamp': -1}, {'timestamp': 10 ** 30},
                        {'pbs_version': ''}, {'pbs_server': None}, {'Jobs': []}):
            with self.subTest(changes=changes):
                self.assertEqual(self.fixture({}, **changes)['status'], p.FAIL)
        for raw in ('{"SECRET": 1, "SECRET": 2}', '{"timestamp":NaN}', '{broken SECRET'):
            self.snapshot.write_text(raw)
            report = p.snapshot_check(self.snapshot)
            self.assertEqual(report['status'], p.FAIL)
            self.assertNotIn('SECRET', json.dumps(report))

    @unittest.skipUnless(os.name == 'posix', 'requires POSIX FIFO and file checks')
    def test_nonregular_and_oversize_snapshot_do_not_block_or_leak(self):
        fifo = self.root / 'SECRET-fifo'
        os.mkfifo(fifo)
        self.assertEqual(p.snapshot_check(fifo)['status'], p.FAIL)
        self.assertEqual(p.snapshot_check(self.root)['status'], p.FAIL)
        self.snapshot.write_bytes(b'X' * 17)
        with patch.object(p, 'LIMIT', 16):
            self.assertEqual(p.snapshot_check(self.snapshot)['status'], p.FAIL)

    def test_real_cli_no_scheduler_contact_and_no_unrequested_writes(self):
        path, digest = self.make_package()
        self.fixture({'1.s': {'job_state': 'R'}})
        stub = self.root / 'bin'
        stub.mkdir()
        sentinel = self.root / 'called'
        for cmd in p.COMMANDS:
            executable = stub / cmd
            executable.write_text('#!/bin/sh\nprintf called > "$SENTINEL"\nexit 99\n')
            executable.chmod(0o700)
        env = dict(os.environ, HOME=str(self.root / 'untouched-home'),
                   PATH=str(stub), SENTINEL=str(sentinel), PYTHONDONTWRITEBYTECODE='1')
        before = {str(f.relative_to(self.root)): f.read_bytes() for f in self.root.rglob('*') if f.is_file()}
        script = Path(p.__file__).resolve()
        result = subprocess.run([sys.executable, str(script), '--package', str(path),
                                 '--expected-sha256', digest, '--snapshot', str(self.snapshot)],
                                cwd=self.root, env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['package']['status'], p.PASS)
        self.assertEqual(report['snapshot']['status'], p.PASS)
        self.assertEqual({g['status'] for g in report['native_gates'].values()}, {p.HOLD})
        self.assertFalse(sentinel.exists())
        self.assertEqual(before, {str(f.relative_to(self.root)): f.read_bytes() for f in self.root.rglob('*') if f.is_file()})

    @unittest.skipUnless(os.name == 'posix', 'requires a POSIX pseudo-terminal')
    def test_terminal_capabilities_with_report_redirected(self):
        import curses
        import fcntl
        import pty
        import struct
        import termios
        master, slave = pty.openpty()
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
            result = subprocess.run([sys.executable, str(Path(p.__file__).resolve())],
                                    stdin=slave, stderr=slave, stdout=subprocess.PIPE,
                                    env=dict(os.environ, TERM='xterm'), text=True, timeout=10)
            self.assertEqual(result.returncode, 0)
            report = json.loads(result.stdout)
            terminal = report['runtime']['curses']
            self.assertEqual(terminal['status'], p.PASS, terminal)
            self.assertEqual((terminal['columns'], terminal['rows']), (80, 24))
            self.assertTrue(terminal['input_tty'])
            self.assertFalse(terminal['output_tty'])
            self.assertEqual(report['native_gates']['N1']['status'], p.HOLD)
        finally:
            os.close(slave)
            os.close(master)

    def test_cli_failure_returns_two_without_raw_path(self):
        script = Path(p.__file__).resolve()
        path = self.root / 'SECRET-unavailable'
        result = subprocess.run([sys.executable, str(script), '--snapshot', str(path)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertTrue(json.loads(result.stdout)['known_blocker'])
        self.assertNotIn('SECRET', result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
