"""Manager/PBS bridge checks with mocked non-PBS collaborators."""
import contextlib
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import hpc_job_submitter as h


class PBSIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.template = self.root / '.rng'
        self.template.write_text(h.DEFAULT_SCRIPT_TEMPLATE)
        self.paths = SimpleNamespace(script_file=self.template, ensure_support_files=Mock())
        self.scheduler = Mock()
        self.scheduler.submit.return_value = SimpleNamespace(succeeded=True, output='123.server')
        self.logger = Mock()
        self.corrector = Mock()
        self.corrector.prepare.side_effect = self.prepare_input
        self.manager = h.GaussianJobManager(self.paths, h.PBSScriptManager(self.paths),
                                           self.corrector, self.scheduler, self.logger)
        self.settings = SimpleNamespace(cores=8, memory_mb=16000, walltime='72:00:00',
                                        queue='pqph', maxdisk_mb=400000, gaussian_version='d01',
                                        force_priority=False, dry_run=False, quiet=True,
                                        show_summary=False, preset_loaded=None, whitestripes='',
                                        validate=Mock(), summary=lambda: 'test settings')

    def prepare_input(self, path, settings):
        original = path.read_bytes()
        return SimpleNamespace(path=path, original=original, proposed=original,
                               check_unchanged=Mock(), apply=Mock())

    def input(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('synthetic input\n')
        return path

    def run_jobs(self, paths):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.manager.process_jobs([str(path) for path in paths], self.settings)
        return output.getvalue()

    def test_manager_stages_unique_scripts_without_mutating_site_template(self):
        paths = [self.input('first.com'), self.input('nested/second.com')]
        before = self.template.read_bytes()
        observed = []

        def submit(command):
            script = Path(command[-1])
            self.assertTrue(script.is_file())
            self.assertNotEqual(script, self.template)
            self.assertEqual(self.template.read_bytes(), before)
            self.assertNotIn('-v', command)
            observed.append((script, script.read_text()))
            return SimpleNamespace(succeeded=True, output='123.server')

        self.scheduler.submit.side_effect = submit
        self.run_jobs(paths)
        self.assertEqual(len(observed), 2)
        self.assertNotEqual(observed[0][0], observed[1][0])
        for (script, text), path in zip(observed, paths):
            self.assertFalse(script.exists())
            self.assertIn(str(path), text)
            self.assertIn('ncpus=8:mem=16000MB', text)
        self.assertEqual(self.template.read_bytes(), before)
        self.assertEqual(self.logger.append.call_count, 2)

    def test_preview_has_no_staging_or_submission(self):
        path = self.input('sample.com')
        before = self.template.read_bytes()
        self.settings.dry_run = True
        with patch('pbs_job.PBSJobPlan.staged_command', side_effect=AssertionError('staged')):
            output = self.run_jobs([path])
        self.assertIn('Proposed PBS script (not written):', output)
        self.assertEqual(path.read_text(), 'synthetic input\n')
        self.assertEqual(self.template.read_bytes(), before)
        self.scheduler.submit.assert_not_called()
        self.paths.ensure_support_files.assert_not_called()
        self.logger.append.assert_not_called()

    def test_custom_template_incompatible_second_job_blocks_entire_batch(self):
        first = self.input('first.com')
        second = self.input('nested/second.com')
        custom = self.template.read_text() + '\necho custom-hook\n'
        self.template.write_text(custom)
        with patch('pbs_job.Path.cwd', return_value=self.root):
            plan = self.manager.script_manager.plan(custom, first, self.settings)
            self.assertIn('in=first', plan.command('preview'))
            with self.assertRaisesRegex(ValueError, 'Custom PBS template'):
                self.run_jobs([first, second])
        self.assertEqual(first.read_text(), 'synthetic input\n')
        self.assertEqual(second.read_text(), 'synthetic input\n')
        self.assertEqual(self.template.read_text(), custom)
        self.scheduler.submit.assert_not_called()
        self.paths.ensure_support_files.assert_not_called()
        self.logger.append.assert_not_called()


if __name__ == '__main__':
    unittest.main()
