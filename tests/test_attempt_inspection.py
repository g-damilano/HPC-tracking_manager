"""Recovery inspection reads local evidence, never submits or releases a guard."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

from submission import AttemptJournal, SubmissionResult, UNCERTAIN


class AttemptInspectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.journal = AttemptJournal(self.root / 'home' / 'bin' / '.gf-receipts')
        self.path = self.root / 'sample.com'
        self.path.write_bytes(b'input')
        self.scheduler = Mock()

    def attempt(self, name, result, log=None):
        path = self.root / name
        path.write_bytes(b'input')
        self.scheduler.return_value = result
        return self.journal.submit_once(path=path, proposed=b'input', script='fixture',
                                        command=['fake-qsub'], apply=lambda: None,
                                        submit=self.scheduler, log=log or Mock())

    def snapshot(self):
        return {str(p.relative_to(self.root)): p.read_bytes()
                for p in self.root.rglob('*') if p.is_file() and not p.is_symlink()}

    def test_fresh_home_does_not_create_journal(self):
        self.assertEqual(self.journal.inspect()['attempts'], [])
        self.assertFalse(self.journal.root.exists())

    def test_accepted_rejected_and_uncertain_are_not_execution_status(self):
        self.attempt('accepted.com', SubmissionResult(True, '123.server'))
        self.attempt('rejected.com', SubmissionResult(False, 'not started'))
        self.attempt('uncertain.com', SubmissionResult(False, 'lost reply', UNCERTAIN))
        before = self.snapshot()
        result = self.journal.inspect()
        self.assertEqual(result['issues'], [])
        self.assertIn('not live job status', result['scope'])
        self.assertEqual({r['submission_state'] for r in result['attempts']},
                         {'accepted', 'rejected', 'uncertain'})
        pending = self.journal.inspect(pending_only=True)['attempts']
        self.assertEqual([r['submission_state'] for r in pending], ['uncertain'])
        self.assertTrue(pending[0]['guard'])
        self.assertIsNone(pending[0]['job_id'])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.scheduler.call_count, 3)

    def test_pending_without_receipt_and_detail_do_not_infer_rejection(self):
        guard, receipt, data = self.journal._reserve(self.path, b'input', ['fake'], 'fixture')
        result = self.journal.inspect(attempt_id=data['attempt_id'])
        self.assertEqual(result['issues'], [])
        row = result['attempts'][0]
        self.assertEqual(row['submission_state'], 'pending')
        self.assertTrue(row['needs_review'])
        self.assertEqual(row['guard_evidence'], data)
        self.assertIsNone(row['receipt_evidence'])
        self.assertTrue(guard.exists())
        self.assertFalse(receipt.exists())
        self.scheduler.assert_not_called()

    def test_partial_history_remains_visible_with_accepted_job_id(self):
        report = self.attempt('sample.com', SubmissionResult(True, '123.server'),
                              Mock(side_effect=OSError('history failed')))
        result = self.journal.inspect(pending_only=True)
        self.assertEqual(result['issues'], [])
        row = result['attempts'][0]
        self.assertEqual((row['submission_state'], row['history'], row['job_id']),
                         ('accepted', 'incomplete', '123.server'))
        self.assertEqual(row['receipt'], str(report.receipt))
        self.assertTrue(row['needs_review'])

    def test_corrupt_guard_and_linked_record_reported_not_removed(self):
        guard, receipt, data = self.journal._reserve(self.path, b'input', ['fake'], 'fixture')
        guard.write_text('{bad json')
        receipt.symlink_to(guard)
        result = self.journal.inspect()
        self.assertEqual(len(result['issues']), 2)
        self.assertEqual(result['attempts'], [])
        self.assertTrue(guard.exists())
        self.assertTrue(receipt.is_symlink())

    def test_conflicting_receipt_cannot_promote_guard_to_accepted(self):
        guard, receipt, data = self.journal._reserve(self.path, b'input', ['fake'], 'fixture')
        data.update(state='accepted', job_id='123.server', history='complete', script_sha256='0'*64)
        self.journal._save(receipt, data)
        result = self.journal.inspect(pending_only=True)
        self.assertIn('identities disagree', result['issues'][0])
        self.assertEqual(result['attempts'][0]['submission_state'], 'unknown')
        self.assertIsNone(result['attempts'][0]['job_id'])
        self.assertTrue(guard.exists())

    def test_uncertain_receipt_missing_guard_is_reported(self):
        self.attempt('sample.com', SubmissionResult(False, 'unknown', UNCERTAIN))
        next((self.journal.root / 'pending').glob('*.json')).unlink()
        result = self.journal.inspect(pending_only=True)
        self.assertIn('without a matching guard', result['issues'][0])
        self.assertEqual(result['attempts'][0]['submission_state'], 'uncertain')

    def test_invalid_id_does_not_select_path(self):
        for invalid in ('../other', 'ABC', '/tmp/file'):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.journal.inspect(attempt_id=invalid)

    @unittest.skipUnless(os.name == 'posix', 'isolated HOME subprocess check requires POSIX')
    def test_real_cli_reads_without_scheduler_or_filesystem_writes(self):
        guard, receipt, data = self.journal._reserve(self.path, b'input', ['fake'], 'fixture')
        stub = self.root / 'stub'
        stub.mkdir()
        fake = stub / 'qsub'
        fake.write_text('#!/bin/sh\ntouch "$SENTINEL"\nexit 99\n')
        fake.chmod(0o700)
        sentinel = self.root / 'called'
        env = dict(os.environ, HOME=str(self.root / 'home'), PATH=str(stub) + os.pathsep + os.defpath,
                   SENTINEL=str(sentinel))
        script = Path(__file__).resolve().parents[1] / 'hpc_job_submitter.py'
        before = self.snapshot()
        for args, status in ((['--attempts'], 0), (['--pending'], 0),
                             (['--attempt', data['attempt_id']], 0),
                             (['--attempt', '0'*32], 1),
                             (['--pending', 'sample.com'], 1)):
            with self.subTest(args=args):
                result = subprocess.run([sys.executable, str(script), *args], env=env,
                                        cwd=self.root, capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, status, result.stderr)
                if status == 0:
                    self.assertEqual(json.loads(result.stdout)['attempts'][0]['attempt_id'], data['attempt_id'])
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(sentinel.exists())
