"""Input replacement failure, metadata and stale-snapshot controls."""
import contextlib
import io
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

import hpc_job_submitter as h
from test_characterization import Harness, SAMPLE


@unittest.skipUnless(os.name == 'posix', 'requires POSIX replacement and file metadata')
class AtomicInputTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.h = Harness(temporary.name)
        self.path = self.h.input()
        self.before = self.path.read_bytes()
        self.settings = h.SubmitSettings(cores=8, memory_mb=16000)
        self.corrector = h.GaussianInputCorrector()

    def no_stage(self):
        self.assertFalse(list(self.path.parent.glob('.gf-input-*')))

    def test_publish_failure_preserves_original_and_removes_stage(self):
        prepared = self.corrector.prepare(self.path, self.settings)
        with patch('os.replace', side_effect=OSError('simulated rename failure')):
            with self.assertRaises(OSError):
                prepared.apply()
        self.assertEqual(self.path.read_bytes(), self.before)
        self.no_stage()

    def test_stage_fsync_failure_preserves_original(self):
        prepared = self.corrector.prepare(self.path, self.settings)
        with patch('os.fsync', side_effect=OSError('simulated disk failure')):
            with self.assertRaises(OSError):
                prepared.apply()
        self.assertEqual(self.path.read_bytes(), self.before)
        self.no_stage()

    def test_success_preserves_mode_owner_group_and_scientific_bytes(self):
        self.path.chmod(0o640)
        before = self.path.stat()
        job = self.corrector.prepare(self.path, self.settings)
        job.apply()
        after = self.path.stat()
        self.assertNotEqual(after.st_ino, before.st_ino)
        self.assertEqual((stat.S_IMODE(after.st_mode), after.st_uid, after.st_gid),
                         (0o640, before.st_uid, before.st_gid))
        self.assertEqual(self.path.read_bytes(), job.proposed)
        self.assertTrue(self.path.read_bytes().endswith(b'Title\n\n0 1\nH 0 0 0\n\n'))
        self.no_stage()

    def test_directory_sync_failure_reports_published_bytes_but_never_submits(self):
        real_sync = os.fsync
        def fail_work_directory(fd):
            info = os.fstat(fd)
            if stat.S_ISDIR(info.st_mode) and info.st_ino == self.path.parent.stat().st_ino:
                raise OSError('directory sync failure')
            real_sync(fd)
        proposed = self.corrector.prepare(self.path, self.settings).proposed
        with patch('os.fsync', side_effect=fail_work_directory):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                result = self.h.manager.process_jobs([str(self.path)], self.settings)
        self.assertEqual(result, 1)
        self.assertIn('Input replaced but directory durability not confirmed', err.getvalue())
        self.assertEqual(self.path.read_bytes(), proposed)
        self.assertEqual(self.h.scheduler.calls, [])
        self.no_stage()

    def test_same_bytes_replacement_during_review_is_detected(self):
        prepared = self.corrector.prepare(self.path, self.settings)
        other = self.path.with_name('replacement')
        other.write_bytes(self.before)
        other.replace(self.path)
        with self.assertRaisesRegex(ValueError, 'changed'):
            prepared.apply()
        self.assertEqual(self.path.read_bytes(), self.before)
        self.no_stage()

    def test_edit_during_staging_is_not_overwritten(self):
        job = self.corrector.prepare(self.path, self.settings)
        real_fsync = os.fsync
        changed = self.before + b'new external edit\n'
        def edit(fd):
            real_fsync(fd)
            self.path.write_bytes(changed)
        with patch('os.fsync', side_effect=edit):
            with self.assertRaisesRegex(ValueError, 'changed'):
                job.apply()
        self.assertEqual(self.path.read_bytes(), changed)
        self.no_stage()

    def test_no_change_does_not_replace_inode(self):
        self.corrector.correct(self.path, self.settings)
        before = self.path.stat()
        job = self.corrector.prepare(self.path, self.settings)
        with patch('os.replace', side_effect=AssertionError('unnecessary replace')):
            job.apply()
        self.assertEqual(self.path.stat().st_ino, before.st_ino)
        self.no_stage()

    def test_linked_inputs_rejected_for_changes_but_no_correction_readable(self):
        for name, make_link in [('symbolic.com', lambda path: path.symlink_to(self.path)),
                                ('hard.com', lambda path: os.link(self.path, path))]:
            alias = self.path.parent / name
            make_link(alias)
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, 'link'):
                    self.corrector.prepare(alias, self.settings)
                job = self.corrector.prepare(alias, self.settings.with_updates(correction_enabled=False))
                job.apply()
                self.assertEqual(alias.read_bytes(), self.before)
            alias.unlink()
        self.assertEqual(self.path.read_bytes(), self.before)

    def test_read_only_mode_not_bypassed_by_replacement(self):
        self.path.chmod(0o440)
        with self.assertRaisesRegex(ValueError, 'writable'):
            self.corrector.prepare(self.path, self.settings)
        self.assertEqual(self.path.read_bytes(), self.before)

    @unittest.skipUnless(hasattr(os, 'setxattr'), 'requires exposed extended attributes')
    def test_extended_attributes_preserved_when_supported(self):
        try:
            os.setxattr(self.path, 'user.gf-test', b'keep me')
        except OSError as exc:
            self.skipTest(str(exc))
        self.corrector.correct(self.path, self.settings)
        self.assertEqual(os.getxattr(self.path, 'user.gf-test'), b'keep me')

    def test_duplicate_batch_rejected_before_any_application(self):
        alias = self.path.parent / 'duplicate.com'
        alias.symlink_to(self.path)
        for files in ([self.path, self.path], [self.path, alias]):
            with self.subTest(files=files), self.assertRaisesRegex(ValueError, 'Duplicate input'):
                self.h.run(files, self.settings.with_updates(correction_enabled=False))
            self.assertEqual(self.h.scheduler.calls, [])
            self.assertEqual(self.path.read_bytes(), self.before)

    def test_apply_failure_does_not_submit_and_records_nonacceptance(self):
        with patch('hpc_job_submitter.os.replace', side_effect=OSError('publish failure')) as replace:
            # Journal writes also use os.replace; only the staged input publication fails.
            original_replace = _REAL_REPLACE
            def fail_input(src, dst):
                if Path(dst) == self.path:
                    raise OSError('input publication failed')
                return original_replace(src, dst)
            replace.side_effect = fail_input
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                result = self.h.manager.process_jobs([str(self.path)], self.settings)
        self.assertEqual(result, 1)
        self.assertEqual(self.h.scheduler.calls, [])
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertFalse(list((self.h.manager.journal.root / 'pending').glob('*.json')))
        self.no_stage()


_REAL_REPLACE = os.replace
