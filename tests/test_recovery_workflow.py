"""Recovery guidance must not resolve uncertainty or modify local records."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import hpc_job_submitter as h
from submission import SubmissionResult, UNCERTAIN
from test_characterization import Harness
from workstation import Workstation, render_lines


class RecoveryWorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.h = Harness(self.root)
        self.journal = self.h.manager.journal
        self.path = self.h.input()

    def attempt(self, result, log=None):
        return self.journal.submit_once(path=self.path, proposed=self.path.read_bytes(),
                                        script='synthetic', command=['fake-qsub'],
                                        apply=lambda: None, submit=lambda _: result,
                                        log=log or (lambda _: None))

    def model(self):
        model = Workstation(h, self.h.manager, self.h.presets, h.SubmitSettings(), self.root)
        model.go('Recovery')
        return model

    def snapshot(self):
        return {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def detail(self, model):
        model.handle('enter', lambda *args: self.fail('unexpected prompt'))
        self.assertEqual(model.page, 'Details')
        return '\n'.join(model.detail)

    def partial(self):
        def log(job_id):
            self.h.paths.log_file.write_text(f'04/12 - 12:00 | {job_id} | sample | {self.root}\n')
            raise OSError('simulated second history failure')
        return self.attempt(SubmissionResult(True, '123.server'), log)

    def test_uncertain_attempt_has_actionable_hold_and_no_history_guess(self):
        self.attempt(SubmissionResult(False, 'lost reply', UNCERTAIN))
        self.h.paths.log_file.write_text('04/12 - 12:00 | 123.server | sample | elsewhere\n')
        model = self.model()
        before = self.snapshot()
        self.assertIn('Acceptance unknown', '\n'.join(model.body(80)[1]))
        with patch('workstation.legacy_history_evidence', side_effect=AssertionError('unconfirmed ID')):
            text = self.detail(model)
        self.assertIn('Do not retry', text)
        self.assertIn('No confirmed job ID; history correlation unavailable', text)
        self.assertIn('operator', text.lower())
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.h.scheduler.calls, [])

    def test_pending_guard_is_not_evidence_of_interruption_or_nonacceptance(self):
        self.journal._reserve(self.path, b'input', ['fake'], 'synthetic')
        model = self.model()
        self.assertIn('Active or interrupted', '\n'.join(model.body(80)[1]))
        text = self.detail(model)
        self.assertIn('may still be active', text)
        self.assertIn('Do not retry', text)

    def test_accepted_incomplete_history_shows_both_projections_and_next_action(self):
        self.partial()
        model = self.model()
        before = self.snapshot()
        self.assertIn('History incomplete', '\n'.join(model.body(80)[1]))
        text = self.detail(model)
        self.assertIn('Job 123.server was accepted', text)
        self.assertIn('.wlog: 1 exact-ID candidate', text)
        self.assertIn('.wulog: 0 exact-ID candidates', text)
        self.assertIn('do not submit again', text.lower())
        self.assertIn('not proof of identity', text)
        self.assertEqual(before, self.snapshot())
        model.handle('esc', lambda *_: None)
        self.assertEqual(model.page, 'Recovery')
        self.assertEqual(model.selected_job()['job_id'], '123.server')

    def test_exact_id_only_and_duplicate_candidates_are_not_repaired(self):
        self.partial()
        path = self.h.paths.log_file
        path.write_text(path.read_text() + '04/12 - 12:00 | 1234.server | sample | elsewhere\n'
                        '04/12 - 12:01 | 123.server | other | elsewhere\n')
        model = self.model()
        before = self.snapshot()
        text = self.detail(model)
        self.assertIn('.wlog: 2 exact-ID candidates', text)
        self.assertIn('Multiple candidates', text)
        self.assertNotIn('1234.server', text)
        self.assertEqual(before, self.snapshot())

    def test_matching_history_is_still_not_authority_to_clear_guard(self):
        self.partial()
        self.h.paths.full_log_file.write_bytes(self.h.paths.log_file.read_bytes())
        model = self.model()
        before = self.snapshot()
        text = self.detail(model)
        self.assertIn('Same candidate row in both logs', text)
        self.assertIn('Keep the guard', text)
        self.assertEqual(before, self.snapshot())

    def test_missing_or_unreadable_history_not_treated_as_zero_matches(self):
        self.partial()
        self.h.paths.full_log_file.unlink()
        model = self.model()
        self.assertIn('.wulog: unavailable', self.detail(model))
        model.handle('esc', lambda *_: None)
        self.h.paths.full_log_file.mkdir()
        self.assertIn('.wulog: unavailable', self.detail(model))
        self.assertTrue(self.h.paths.full_log_file.is_dir())

    def test_bounded_history_scan_reports_incomplete_evidence(self):
        self.partial()
        model = self.model()
        with patch('workstation.HISTORY_SCAN_LIMIT', 8):
            text = self.detail(model)
        self.assertIn('.wlog: unavailable', text)
        self.assertIn('size limit', text)
        self.assertNotIn('.wlog: 0 exact-ID candidates', text)

    def test_stale_detail_does_not_use_old_identity_to_match_history(self):
        report = self.partial()
        model = self.model()
        report.receipt.write_text('{corrupt')
        with patch('workstation.legacy_history_evidence', side_effect=AssertionError('stale ID')):
            text = self.detail(model)
        self.assertIn('Local evidence changed', text)
        self.assertIn('R reload', text)
        self.assertNotIn('Job 123.server was accepted', text)

    def test_corrupt_records_without_visible_attempts_show_issues(self):
        guard, _, _ = self.journal._reserve(self.path, b'input', ['fake'], 'synthetic')
        guard.write_text('{invalid')
        model = self.model()
        title, lines, context = model.body(80)
        self.assertFalse(lines)
        self.assertIn('Evidence issues', ' '.join(context))
        self.assertIn('I inspect', ' '.join(context))
        self.assertTrue(guard.exists())

    def test_malformed_rows_reported_without_fabricating_history_match(self):
        self.partial()
        self.h.paths.full_log_file.write_text('broken | 123.server\n')
        text = self.detail(self.model())
        self.assertIn('.wulog: 0 exact-ID candidates', text)
        self.assertIn('1 malformed row', text)
        self.assertNotIn('Same candidate row in both logs', text)

    @unittest.skipUnless(os.name == 'posix', 'requires POSIX special file')
    def test_nonregular_history_cannot_block_recovery(self):
        self.partial()
        self.h.paths.full_log_file.unlink()
        os.mkfifo(self.h.paths.full_log_file)
        text = self.detail(self.model())
        self.assertIn('.wulog: unavailable', text)
        self.assertIn('not a regular file', text)

    def test_duplicate_local_id_requires_identity_review_before_history_scan(self):
        self.partial()
        self.path = self.h.input('other.com')
        self.attempt(SubmissionResult(True, '123.server'))
        model = self.model()
        with patch('workstation.legacy_history_evidence', side_effect=AssertionError('ambiguous ID')):
            text = self.detail(model)
        self.assertIn('Multiple local receipts share this job ID', text)
        self.assertIn('Keep the guard', text)

    def test_recovery_warning_remains_visible_in_compact_scrolled_detail(self):
        self.partial()
        model = self.model()
        self.detail(model)
        render_lines(model, 18, 60)
        for _ in range(200):
            model.handle('pagedown', lambda *_: None)
        for height, width in ((18, 60), (24, 80), (32, 120)):
            with self.subTest(width=width):
                frame = '\n'.join(line for line, _ in render_lines(model, height, width))
                self.assertIn('Read-only recovery | Do not retry or clear guards.', frame)
                self.assertIn('Q quit', frame)
                self.assertIn('Esc return to Recovery', frame)
                self.assertTrue(all(len(line) < width for line in frame.splitlines()))
