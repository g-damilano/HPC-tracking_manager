"""Regression controls for the preparation/apply boundary and safe input handling."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import hpc_job_submitter as h
from test_characterization import Harness, SAMPLE


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.h = Harness(self.temp.name)

    def snapshot(self):
        return {p.relative_to(self.h.root): p.read_bytes()
                for p in self.h.root.rglob('*') if p.is_file()}

    def test_preflight_later_missing_file_prevents_first_submission(self):
        first = self.h.input()
        before = self.snapshot()
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.h.run([first, self.h.root / 'missing.com'], h.SubmitSettings())
        self.assertEqual(self.h.scheduler.calls, [])
        self.assertEqual(self.snapshot(), before)

    def test_later_invalid_gaussian_input_prevents_first_submission(self):
        first = self.h.input()
        second = self.h.input('bad.com', 'no route section\n')
        before = self.snapshot()
        with self.assertRaises(ValueError):
            self.h.run([first, second], h.SubmitSettings())
        self.assertEqual(self.h.scheduler.calls, [])
        self.assertEqual(self.snapshot(), before)

    def test_preview_is_proposed_content_and_apply_follows_confirmation(self):
        first = self.h.input()
        before = self.snapshot()
        output = io.StringIO()

        def approve(_):
            self.assertEqual(self.snapshot(), before)
            self.assertIn('%mem=12000MB', output.getvalue())
            return 'yes'

        with contextlib.redirect_stdout(output), patch('builtins.input', side_effect=approve):
            self.h.manager.process_jobs([str(first)], h.SubmitSettings(
                quiet=False, memory_mb=16000, cores=8))
        self.assertIn('%mem=12000MB', first.read_text())
        self.assertEqual(len(self.h.scheduler.calls), 1)
        self.assertIn('123.server', self.h.paths.log_file.read_text())

    def test_changed_input_during_review_is_not_overwritten_or_submitted(self):
        first = self.h.input()
        template = self.h.paths.script_file.read_bytes()
        changed = SAMPLE.replace('Title', 'Changed externally')

        def edit(_):
            first.write_text(changed)
            return 'yes'

        with patch('builtins.input', side_effect=edit), self.assertRaisesRegex(ValueError, 'changed'):
            self.h.run([first], h.SubmitSettings(quiet=False))
        self.assertEqual(first.read_text(), changed)
        self.assertEqual(self.h.paths.script_file.read_bytes(), template)
        self.assertEqual(self.h.scheduler.calls, [])

    def test_eof_declines_without_side_effects(self):
        first = self.h.input()
        before = self.snapshot()
        with patch('builtins.input', side_effect=EOFError):
            self.h.run([first], h.SubmitSettings(quiet=False))
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.h.scheduler.calls, [])

    def test_dry_run_interactive_flag_never_prompts(self):
        first = self.h.input()
        before = self.snapshot()
        output = io.StringIO()
        with contextlib.redirect_stdout(output), patch('builtins.input', side_effect=AssertionError('prompted')):
            self.h.manager.process_jobs([str(first)], h.SubmitSettings(
                quiet=False, dry_run=True, memory_mb=16000, cores=8))
        self.assertIn('+%mem=12000MB', output.getvalue())
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.h.scheduler.calls, [])

    def test_invalid_settings_do_not_write(self):
        first = self.h.input()
        before = self.snapshot()
        for settings in (h.SubmitSettings(cores=0), h.SubmitSettings(memory_mb=-1),
                         h.SubmitSettings(maxdisk_mb=0), h.SubmitSettings(queue='bad\nqueue'),
                         h.SubmitSettings(gaussian_version='d01;echo invalid'),
                         h.SubmitSettings(walltime='1:90:00')):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                self.h.run([first], settings)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.h.scheduler.calls, [])

    def test_byte_preservation_of_non_target_scientific_sections(self):
        path = self.h.input()
        original = (b'%oldchk=previous.chk\r\n%memsize=untouched\r\n%MEM = 500MB\r\n'
                    b'#p hf/sto-3g MaxDisk=2GB\r\n  scf=tight\r\n\r\n'
                    b'Title \xff maxdisk=9GB\r\n\r\n0 1\r\nH 0 0 0\r\n\r\n')
        path.write_bytes(original)
        corrector = h.GaussianInputCorrector()
        settings = h.SubmitSettings(memory_mb=16000, cores=8, maxdisk_mb=400000)
        proposed = corrector.prepare(path, settings)
        self.assertEqual(path.read_bytes(), original)
        expected = (b'%nprocshared=8\r\n%chk=sample.chk\r\n%oldchk=previous.chk\r\n'
                    b'%memsize=untouched\r\n%mem=12000MB\r\n'
                    b'#p hf/sto-3g maxdisk=400000MB\r\n  scf=tight\r\n\r\n'
                    b'Title \xff maxdisk=9GB\r\n\r\n0 1\r\nH 0 0 0\r\n\r\n')
        self.assertEqual(proposed.proposed, expected)
        proposed.apply()
        self.assertEqual(path.read_bytes(), expected)
        self.assertEqual(corrector.prepare(path, settings).proposed, expected)

    def test_no_maxdisk_insertion_when_route_does_not_specify_it(self):
        path = self.h.input(content=SAMPLE.replace('Title', 'Title maxdisk=8GB'))
        job = h.GaussianInputCorrector().prepare(path, h.SubmitSettings(maxdisk_mb=400000))
        self.assertEqual(job.proposed.count(b'maxdisk='), 1)
        self.assertIn(b'Title maxdisk=8GB', job.proposed)

    def test_ambiguous_inputs_refused_with_no_correction_escape(self):
        examples = ('%mem=1GB\n' + SAMPLE, SAMPLE + '--Link1--\n' + SAMPLE,
                    SAMPLE.replace('#p hf/sto-3g', '#p hf/sto-3g maxdisk=bad'),
                    SAMPLE.replace('#p hf/sto-3g', '#p hf/sto-3g maxdisk=1GB MaxDisk=2GB'))
        corrector = h.GaussianInputCorrector()
        for content in examples:
            with self.subTest(content=content):
                path = self.h.input(content=content)
                before = path.read_bytes()
                with self.assertRaises(ValueError):
                    corrector.prepare(path, h.SubmitSettings(maxdisk_mb=400000))
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(corrector.prepare(path, h.SubmitSettings(
                    correction_enabled=False)).proposed, before)

    def test_grouped_flags_and_aliases(self):
        parsed = self.h.cli.parse(['-nfc8', 'sample.com', '--mem=16GB', '-w72:00:00', '--', '-other.com'],
                                  h.SubmitSettings())
        self.assertEqual(parsed.files, ['sample.com', '-other.com'])
        self.assertEqual((parsed.settings.cores, parsed.settings.memory_mb, parsed.settings.walltime),
                         (8, 16000, '72:00:00'))
        self.assertTrue(parsed.settings.force_priority)
        self.assertFalse(parsed.settings.correction_enabled)

    def test_invalid_cli_inputs_and_editor_combinations(self):
        cases = (['-nx'], ['-m0MB'], ['--cores=-2'], ['--dry-run=yes'],
                 ['-p', 'set', '--dry-run'], ['-rp', 'set'], ['-w'])
        with patch.object(self.h.presets, 'open_editor') as editor:
            for args in cases:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    self.h.cli.parse(args, h.SubmitSettings())
            editor.assert_not_called()

    @unittest.skipUnless(os.name == 'posix', 'requires isolated POSIX HOME and fake qsub')
    def test_fresh_home_read_only_cli_paths(self):
        home = self.h.root / 'fresh-home'
        home.mkdir()
        work = self.h.root / 'work'
        work.mkdir()
        input_path = work / 'sample.com'
        input_path.write_text(SAMPLE)
        stub = self.h.root / 'stub'
        stub.mkdir()
        sentinel = stub / 'called'
        qsub = stub / 'qsub'
        qsub.write_text('#!/bin/sh\ntouch "$QSUB_SENTINEL"\nexit 99\n')
        qsub.chmod(0o755)
        env = dict(os.environ, HOME=str(home), PATH=str(stub) + os.pathsep + os.defpath,
                   QSUB_SENTINEL=str(sentinel))
        for args in (['--help'], ['-p', 'show'], ['-l', 'all'], ['-r', '-p1', 'sample.com'],
                     ['-r', 'sample.com', 'missing.com']):
            with self.subTest(args=args):
                proc = subprocess.run([sys.executable, str(Path(h.__file__).resolve()), *args],
                                      cwd=work, env=env, capture_output=True, text=True, timeout=10)
                self.assertEqual(proc.returncode, 1 if 'missing.com' in args else 0, proc.stderr)
                self.assertEqual(list(home.iterdir()), [])
                self.assertEqual(input_path.read_text(), SAMPLE)
                self.assertFalse(sentinel.exists())


if __name__ == '__main__':
    unittest.main()
