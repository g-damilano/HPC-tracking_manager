"""Preset custody and in-session file management with disposable files only."""
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

import hpc_job_submitter as h
from test_characterization import Harness, SAMPLE
from workstation import Workstation, render_lines


class ManagementTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.h = Harness(tmp.name)
        self.path = self.h.paths.presets_file
        self.path.write_bytes(b'## retained comment\r\ninvalid original row\r\n\r\n'
                              b'pqph;8;16GB;72:00:00;d01;400GB\r\n'
                              b'public;4;8GB;10:00:00;;\r\n## footer\r\n')
        self.ui = Workstation(h, self.h.manager, self.h.presets, h.SubmitSettings(), self.root)

    def key(self, key, value=None):
        self.ui.handle(key, lambda *_: value)

    def frame(self, width=80, height=24):
        return '\n'.join(line for line, _ in render_lines(self.ui, height, width))

    def test_preset_editor_changes_only_selected_row_and_preserves_mode(self):
        self.path.chmod(0o640)
        old = self.path.read_bytes()
        self.key('3'); self.key('e')
        self.assertEqual(self.ui.page, 'Preset edit')
        self.ui.cursor = 1; self.key('enter', '12')
        self.assertEqual(self.path.read_bytes(), old)
        self.key('w', 'SAVE')
        self.assertEqual(self.ui.page, 'Presets')
        self.assertEqual(self.path.read_bytes(), old.replace(b'pqph;8;', b'pqph;12;'))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
        self.assertEqual(self.ui.settings.cores, 12)  # default, not implicit apply
        self.key('enter'); self.assertEqual(self.ui.settings.memory_mb, 16000)
        self.assertEqual(self.h.scheduler.calls, [])

    def test_new_preset_from_draft_is_confirmed_and_apply_is_separate(self):
        self.ui.set_field('Cores', '6'); self.ui.set_field('Memory', '12GB')
        old = self.path.read_bytes()
        self.key('3'); self.key('a')
        self.assertIn('New from draft', self.frame())
        self.key('w', 'no'); self.assertEqual(self.path.read_bytes(), old)
        self.ui.cursor = 1; self.key('enter', '10')
        self.key('w', 'SAVE')
        self.assertTrue(self.path.read_bytes().startswith(old))
        self.assertEqual(self.h.presets.get_preset(3).cores, 10)
        self.assertEqual(self.ui.settings.cores, 6)
        self.key('enter'); self.assertEqual(self.ui.settings.cores, 10)
        self.assertEqual(self.ui.settings.preset_loaded, 3)

    def test_cancel_preserves_existing_bytes_and_draft(self):
        old = self.path.read_bytes(); settings = self.ui.settings
        self.key('2'); self.ui.cursor = 1; self.key('enter'); self.key('e')
        self.key('enter', 'other'); self.key('esc')
        self.assertEqual(self.ui.page, 'Presets'); self.key('esc')
        self.assertEqual(self.ui.page, 'New job')
        self.assertEqual(self.path.read_bytes(), old)
        self.assertEqual(self.ui.settings, settings)

    def test_invalid_values_and_injected_rows_are_not_saved(self):
        old = self.path.read_bytes()
        self.key('3'); self.key('a')
        for index, value in ((0, 'bad;queue'), (0, 'bad\nqueue'), (1, '0'), (2, '-1GB'), (3, '1:99:00')):
            self.ui.cursor = index
            original = self.ui.preset_edit[index]
            self.key('enter', value); self.key('w', 'SAVE')
            self.assertEqual(self.ui.page, 'Preset edit')
            self.assertEqual(self.path.read_bytes(), old)
            self.key('enter', original)
        self.assertEqual(self.h.scheduler.calls, [])

    def test_external_edit_during_review_or_apply_is_not_overwritten(self):
        self.key('3'); self.key('e'); self.key('enter', 'other')
        changed = self.path.read_bytes() + b'## external\n'
        self.path.write_bytes(changed)
        self.key('w', 'SAVE')
        self.assertIn('changed', self.ui.notice)
        self.assertEqual(self.path.read_bytes(), changed)
        self.key('esc')
        self.path.write_bytes(changed + b'## second edit\n')
        settings = self.ui.settings
        self.key('enter')
        self.assertEqual(self.ui.settings, settings)
        self.assertIn('changed', self.ui.notice)

    def test_delete_requires_explicit_confirmation_and_exposes_index_change(self):
        self.key('3'); self.ui.cursor = 1; self.key('enter')
        settings = self.ui.settings
        self.key('3'); old = self.path.read_bytes()
        self.key('d', 'no'); self.assertEqual(self.path.read_bytes(), old)
        self.key('d', 'DELETE')
        self.assertEqual(self.path.read_bytes(), old.replace(b'pqph;8;16GB;72:00:00;d01;400GB\r\n', b''))
        self.assertEqual(self.h.presets.get_preset(1).cores, 4)
        self.assertEqual(self.ui.settings.cores, settings.cores)
        self.assertIsNone(self.ui.settings.preset_loaded)
        self.assertIn('indexes shifted', self.ui.notice)

    def test_missing_library_read_only_until_confirmed_save(self):
        self.path.unlink()
        self.key('3'); self.assertFalse(self.path.exists())
        self.key('a'); self.key('w', 'no'); self.assertFalse(self.path.exists())
        self.key('w', 'SAVE')
        self.assertTrue(self.path.exists())
        self.assertEqual(len(list(self.h.presets.iter_presets())), 2)

    def test_create_race_does_not_clobber_external_file(self):
        self.path.unlink(); self.key('3'); self.key('a')
        original_link = os.link
        def race(stage, target):
            target.write_bytes(b'external file')
            original_link(stage, target)
        with patch('hpc_job_submitter.os.link', side_effect=race): self.key('w', 'SAVE')
        self.assertEqual(self.path.read_bytes(), b'external file')
        self.assertFalse(list(self.path.parent.glob('.gf-preset-*')))

    def test_atomic_save_failure_and_linked_preset_do_not_change_bytes(self):
        before = self.path.read_bytes()
        self.key('3'); self.key('e'); self.key('enter', 'other')
        with patch('hpc_job_submitter.os.replace', side_effect=OSError('simulated failure')):
            self.key('w', 'SAVE')
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIn('simulated failure', self.ui.notice)
        self.assertFalse(list(self.path.parent.glob('.gf-input-*')))
        self.key('esc'); original = self.path.with_name('original')
        self.path.rename(original); self.path.symlink_to(original)
        self.key('r'); self.key('e'); self.key('enter', 'other'); self.key('w', 'SAVE')
        self.assertTrue(self.path.is_symlink()); self.assertEqual(original.read_bytes(), before)
        self.assertIn('linked input', self.ui.notice)

    def test_filter_bulk_select_and_selected_only_view_across_directories(self):
        a = self.h.input('opt_a.com'); b = self.h.input('opt_b.COM')
        c = self.h.input('freq.com'); d = self.h.input('nested/opt_c.com')
        self.key('2'); self.key('enter'); self.key('/', 'opt_')
        self.assertIn('2 visible', self.frame()); self.key('b')
        self.assertEqual(set(self.ui.files), {a, b})
        self.key('d', 'nested'); self.key('b')
        self.assertEqual(set(self.ui.files), {a, b, d})
        self.key('m'); self.assertIn('SELECTED INPUTS', self.frame(120, 32))
        self.ui.cursor = self.ui.files.index(b); self.key('enter')
        self.assertEqual(set(self.ui.files), {a, d})
        self.key('m'); self.assertEqual(self.ui.file_query, 'opt_')
        self.key('esc'); self.key('v')
        self.assertEqual(len(self.ui.batch.jobs), 2)
        self.assertEqual(self.h.scheduler.calls, [])
        self.assertTrue(all(p.read_text() == SAMPLE for p in (a,b,c,d)))

    def test_bulk_selection_deduplicates_aliases_and_is_atomic_on_missing_file(self):
        a = self.h.input('a.com'); alias = self.root/'alias.com'; alias.symlink_to(a)
        b = self.h.input('b.com')
        self.key('2'); self.key('enter'); b.unlink(); self.key('b')
        self.assertEqual(self.ui.files, [])
        self.key('r'); self.key('b'); self.assertEqual(self.ui.files, [a])
        self.assertEqual(self.h.scheduler.calls, [])

    def test_visible_row_identity_does_not_shift_on_unrequested_directory_change(self):
        a = self.h.input('b.com'); self.key('2'); self.key('enter')
        self.h.input('a.com')
        self.key('enter')
        self.assertEqual(self.ui.files, [a])
        self.key('r'); self.assertIn('a.com', self.frame())

    def test_compact_management_controls_and_context(self):
        self.h.input('a.com')
        for page, required in [('Files', ('/ filter', 'M selected', 'U parent', 'Q quit')),
                               ('Presets', ('A add', 'E edit', 'D delete', 'Q quit'))]:
            self.ui.go(page)
            for height,width in ((18,60),(24,80),(32,120)):
                frame=self.frame(width,height)
                for phrase in required: self.assertIn(phrase,frame)
                self.assertTrue(all(len(line)<width for line in frame.splitlines()))
        self.key('a'); frame=self.frame(60,18)
        self.assertIn('W save',frame); self.assertIn('Q quit',frame)
        self.assertIn('GF / HPC WORKSTATION',frame)

    def test_manual_override_marks_draft_as_custom(self):
        self.key('3'); self.key('enter')
        self.ui.set_field('Cores', '9')
        self.assertIsNone(self.ui.settings.preset_loaded)
        self.assertIn('default / custom', self.frame())
