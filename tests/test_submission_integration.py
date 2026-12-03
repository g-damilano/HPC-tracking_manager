"""Manager-to-journal checks with a fake scheduler and temporary history files."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import hpc_job_submitter as h
from submission import UNCERTAIN, SubmissionResult


class SubmissionIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.paths = SimpleNamespace(bin_dir=self.root / 'bin',
                                     log_file=self.root / 'wlog',
                                     full_log_file=self.root / 'wulog',
                                     ensure_support_files=Mock())
        self.logger = h.JobLogger(self.paths)
        self.scheduler = Mock()
        self.corrector = Mock()
        self.corrector.prepare.side_effect = self.prepare_input
        self.script_manager = Mock()
        self.script_manager.plan.side_effect = self.plan
        self.manager = h.GaussianJobManager(self.paths, self.script_manager,
                                            self.corrector, self.scheduler, self.logger)
        self.settings = SimpleNamespace(validate=Mock(), dry_run=False, quiet=True,
                                        show_summary=False, preset_loaded=None,
                                        whitestripes='', summary=lambda: 'test settings')
        self.jobs = []

    def prepare_input(self, path, settings):
        original = path.read_bytes()
        job = SimpleNamespace(path=path, original=original, proposed=original,
                              check_unchanged=Mock(), apply=Mock())
        self.jobs.append(job)
        return job

    @staticmethod
    def plan(template, path, settings):
        return SimpleNamespace(script='synthetic PBS script',
                               command=lambda _: ['fake-qsub', str(path)],
                               staged_command=lambda: contextlib.nullcontext(['fake-qsub', str(path)]))

    def input(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'synthetic input')
        return path

    def run_jobs(self, *paths):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = self.manager.process_jobs([str(p) for p in paths], self.settings)
        return code, stdout.getvalue(), stderr.getvalue()

    def receipts(self):
        return [json.loads(p.read_text()) for p in
                (self.manager.journal.root / 'attempts').glob('*.json')]

    def test_known_rejection_continues_batch_and_returns_failure(self):
        first, second = self.input('first.com'), self.input('nested/second.com')
        self.scheduler.submit.side_effect = [SubmissionResult(False, 'not started'),
                                             SubmissionResult(True, '123.server')]
        code, out, err = self.run_jobs(first, second)
        self.assertEqual(code, 1)
        self.assertEqual(self.scheduler.submit.call_count, 2)
        self.assertIn('Submission not accepted', err)
        self.assertIn('Work sent', out)
        self.assertEqual(self.paths.log_file.read_text(), self.paths.full_log_file.read_text())
        self.assertIn(f'| 123.server | second | {second.parent}', self.paths.log_file.read_text())
        self.assertEqual(len(self.paths.log_file.read_text().splitlines()), 1)
        self.assertEqual({r['state'] for r in self.receipts()}, {'accepted', 'rejected'})

    def test_uncertain_stops_batch_and_blocks_retry_before_apply(self):
        first, second = self.input('first.com'), self.input('second.com')
        self.scheduler.submit.return_value = SubmissionResult(False, 'lost reply', UNCERTAIN)
        code, _, err = self.run_jobs(first, second)
        self.assertEqual(code, 2)
        self.assertIn('Do not retry', err)
        self.jobs[0].apply.assert_called_once()
        self.jobs[1].apply.assert_not_called()
        code, _, err = self.run_jobs(first)
        self.assertEqual(code, 2)
        self.assertIn('Unresolved submission', err)
        self.jobs[-1].apply.assert_not_called()
        self.scheduler.submit.assert_called_once()
        self.assertFalse(self.paths.log_file.exists())

    def test_real_second_log_failure_retains_acceptance_and_guard(self):
        first = self.input('first.com')
        self.paths.full_log_file.mkdir()
        self.scheduler.submit.return_value = SubmissionResult(True, '123.server')
        code, out, err = self.run_jobs(first)
        self.assertEqual(code, 2)
        self.assertIn('123.server', out)
        self.assertIn('accepted; history incomplete', err)
        self.assertNotIn('Work sent', out)
        self.assertIn('123.server', self.paths.log_file.read_text())
        self.assertEqual(self.receipts()[0]['state'], 'accepted')
        self.assertEqual(self.receipts()[0]['history'], 'incomplete')
        self.assertEqual(self.run_jobs(first)[0], 2)
        self.scheduler.submit.assert_called_once()

    def test_dry_run_and_decline_do_not_create_receipts(self):
        first = self.input('first.com')
        self.settings.dry_run = True
        self.assertEqual(self.run_jobs(first)[0], 0)
        self.settings.dry_run = False
        self.settings.quiet = False
        with patch('builtins.input', return_value='n'):
            self.assertEqual(self.run_jobs(first)[0], 0)
        self.assertFalse(self.manager.journal.root.exists())
        self.paths.ensure_support_files.assert_not_called()
        self.scheduler.submit.assert_not_called()
        for job in self.jobs:
            job.apply.assert_not_called()

    def test_disk_failure_reports_known_job_id_and_prevents_retry(self):
        first = self.input('first.com')
        self.scheduler.submit.return_value = SubmissionResult(True, '123.server')
        with patch.object(self.manager.journal, '_save', side_effect=OSError('disk full')):
            code, _, err = self.run_jobs(first)
        self.assertEqual(code, 2)
        self.assertIn('accepted job 123.server', err)
        self.assertFalse(self.paths.log_file.exists())
        self.assertEqual(self.run_jobs(first)[0], 2)
        self.scheduler.submit.assert_called_once()

    def test_main_propagates_exit_status(self):
        cli = Mock()
        cli.parse.return_value = SimpleNamespace(files=['test.com'], settings=self.settings)
        manager = Mock()
        manager.process_jobs.return_value = 2
        with patch.object(h, 'build_app', return_value=(cli, manager, self.settings)):
            self.assertEqual(h.main(['test.com']), 2)
        manager.process_jobs.assert_called_once_with(['test.com'], self.settings)


if __name__ == '__main__':
    unittest.main()
