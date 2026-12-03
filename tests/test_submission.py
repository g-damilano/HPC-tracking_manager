"""No real qsub or personal files: mocked process transport and temporary journal."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from submission import (ACCEPTED, REJECTED, UNCERTAIN, AttemptJournal, AttemptPersistenceError,
                        SubmissionResult, execute_qsub)


class OutcomeTests(unittest.TestCase):
    @patch('submission.subprocess.run')
    def test_confirmed_stdout_id_only(self, run):
        for value in ('123', '123.server', '123[].server', '123[2].server@host'):
            with self.subTest(value=value):
                run.return_value = subprocess.CompletedProcess([], 0, value + '\n', 'warning')
                result = execute_qsub(['qsub', 'fixture'])
                self.assertEqual((result.state, result.job_id, result.stderr), (ACCEPTED, value, 'warning'))
        self.assertEqual(run.call_count, 4)

    @patch('submission.subprocess.run')
    def test_ambiguous_replies_are_not_accepted(self, run):
        cases = [(0, '', '123.server'), (0, 'submitted 123.server', ''),
                 (0, '123.server\n456.server', ''), (1, '123.server', 'error'),
                 (1, '', 'connection lost'), (-9, '', '')]
        for code, stdout, stderr in cases:
            with self.subTest(code=code, stdout=stdout):
                run.return_value = subprocess.CompletedProcess([], code, stdout, stderr)
                result = execute_qsub(['qsub', 'fixture'])
                self.assertEqual(result.state, UNCERTAIN)
                self.assertFalse(result.succeeded)
                self.assertIsNone(result.job_id)

    @patch('submission.subprocess.run')
    def test_local_start_failure_vs_timeout(self, run):
        for error in (FileNotFoundError('missing'), PermissionError('denied')):
            run.side_effect = error
            self.assertEqual(execute_qsub(['qsub']).state, REJECTED)
        run.side_effect = subprocess.TimeoutExpired(['qsub'], 1, output=b'123.server\n')
        result = execute_qsub(['qsub'], timeout=1)
        self.assertEqual((result.state, result.stdout), (UNCERTAIN, '123.server'))
        self.assertEqual(run.call_args.kwargs['timeout'], 1)

    def test_legacy_constructor_requires_valid_id(self):
        self.assertEqual(SubmissionResult(True, '123.server').state, ACCEPTED)
        self.assertEqual(SubmissionResult(True, '').state, UNCERTAIN)
        self.assertEqual(SubmissionResult(False, 'rejected').state, REJECTED)


class JournalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.input = self.root / 'sample.com'
        self.input.write_bytes(b'input')
        self.journal = AttemptJournal(self.root / 'receipts')
        self.apply = Mock()
        self.scheduler = Mock(return_value=SubmissionResult(True, '123.server'))
        self.log = Mock()

    def run_attempt(self, **changes):
        args = dict(path=self.input, proposed=b'proposed', script='fixture', command=['fake-qsub'],
                    apply=self.apply, submit=self.scheduler, log=self.log)
        args.update(changes)
        return self.journal.submit_once(**args)

    def guards(self):
        return list((self.journal.root / 'pending').glob('*.json'))

    def test_acceptance_durable_before_legacy_logs_and_guard_released(self):
        def submit(_):
            self.assertEqual(len(self.guards()), 1)
            self.assertEqual(json.loads(self.guards()[0].read_text())['state'], 'pending')
            return SubmissionResult(True, '123.server')
        def log(job_id):
            self.assertEqual(job_id, '123.server')
            receipt = next((self.journal.root / 'attempts').glob('*.json'))
            self.assertEqual(json.loads(receipt.read_text())['state'], ACCEPTED)
            self.assertEqual(json.loads(receipt.read_text())['history'], 'pending')
        report = self.run_attempt(submit=submit, log=log)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(json.loads(report.receipt.read_text())['history'], 'complete')
        self.assertEqual(self.guards(), [])
        self.apply.assert_called_once()

    def test_uncertain_guards_survive_new_process_and_prevent_retry(self):
        self.scheduler.return_value = SubmissionResult(False, 'lost reply', UNCERTAIN)
        report = self.run_attempt()
        self.assertEqual(report.exit_code, 2)
        self.assertEqual(len(self.guards()), 1)
        self.journal = AttemptJournal(self.journal.root)
        with self.assertRaisesRegex(ValueError, 'Unresolved submission'):
            self.run_attempt()
        self.scheduler.assert_called_once()
        self.apply.assert_called_once()
        self.log.assert_not_called()

    def test_known_rejection_releases_guard_without_success_log(self):
        self.scheduler.return_value = SubmissionResult(False, 'not started')
        report = self.run_attempt()
        self.assertEqual(report.exit_code, 1)
        self.assertEqual(self.guards(), [])
        self.log.assert_not_called()
        self.scheduler.return_value = SubmissionResult(True, '456.server')
        self.assertEqual(self.run_attempt().exit_code, 0)
        self.assertEqual(self.scheduler.call_count, 2)

    def test_partial_log_failure_keeps_accepted_receipt_and_blocks_retry(self):
        self.log.side_effect = OSError('second log full')
        report = self.run_attempt()
        self.assertEqual(report.exit_code, 2)
        record = json.loads(report.receipt.read_text())
        self.assertEqual((record['state'], record['job_id'], record['history']),
                         (ACCEPTED, '123.server', 'incomplete'))
        with self.assertRaisesRegex(ValueError, 'Unresolved submission'):
            self.run_attempt()
        self.scheduler.assert_called_once()

    def test_apply_failure_is_known_not_submitted(self):
        self.apply.side_effect = OSError('read only')
        self.assertEqual(self.run_attempt().exit_code, 1)
        self.scheduler.assert_not_called()
        self.log.assert_not_called()
        self.assertEqual(self.guards(), [])

    def test_interrupted_adapter_is_uncertain(self):
        self.scheduler.side_effect = KeyboardInterrupt()
        report = self.run_attempt()
        self.assertEqual(report.exit_code, 2)
        self.assertEqual(len(self.guards()), 1)
        self.log.assert_not_called()

    def test_receipt_write_failure_keeps_guard_and_never_logs(self):
        with patch.object(self.journal, '_save', side_effect=OSError('disk full')):
            with self.assertRaises(AttemptPersistenceError) as caught:
                self.run_attempt()
        self.assertIn('accepted job 123.server', str(caught.exception))
        self.assertEqual(caught.exception.result.job_id, '123.server')
        self.assertEqual(len(self.guards()), 1)
        self.log.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'Unresolved submission'):
            self.run_attempt()
        self.scheduler.assert_called_once()

    def test_interrupted_apply_records_non_submission_and_propagates_interrupt(self):
        self.apply.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.run_attempt()
        self.scheduler.assert_not_called()
        self.log.assert_not_called()
        self.assertEqual(self.guards(), [])
        receipt = next((self.journal.root / 'attempts').glob('*.json'))
        self.assertEqual(json.loads(receipt.read_text())['state'], REJECTED)

    def test_reservation_is_exclusive_and_aliases_share_guard(self):
        alias = self.root / 'alias.com'
        alias.symlink_to(self.input)
        def submit(_):
            with self.assertRaisesRegex(ValueError, 'Unresolved submission'):
                self.run_attempt(path=alias)
            return SubmissionResult(True, '123.server')
        self.assertEqual(self.run_attempt(submit=submit).exit_code, 0)
        self.scheduler.assert_not_called()


if __name__ == '__main__':
    unittest.main()
