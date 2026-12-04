"""Persistent UI interaction and exact-plan submission; no real HPC commands."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import hpc_job_submitter as h
from submission import SubmissionResult, UNCERTAIN
from test_characterization import Harness, SAMPLE
from workstation import Workstation, render_lines, wrap_lines


class WorkstationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.h = Harness(temp.name)
        self.root = Path(temp.name)
        self.file = self.h.input('new.com')
        self.ui = Workstation(h, self.h.manager, self.h.presets, h.SubmitSettings(), self.root)

    def bytes(self):
        return {str(p.relative_to(self.root)):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def key(self, key, value=None):
        return self.ui.handle(key, lambda prompt, initial: value)

    def review(self):
        self.ui.go('New job')
        self.ui.add_file(str(self.file))
        self.ui.set_field('Cores', '8')
        self.ui.set_field('Memory', '16GB')
        self.assertTrue(self.ui.prepare())

    def test_navigation_preserves_draft_and_global_context(self):
        before = self.bytes()
        self.key('2'); self.key('enter'); self.key('enter'); self.key('esc')
        self.assertEqual(self.ui.files, [self.file])
        for key, page in [('3','Presets'),('4','History'),('5','Recovery'),('1','Jobs'),('2','New job')]:
            self.key(key)
            self.assertEqual(self.ui.page,page)
            text = '\n'.join(line for line,_ in render_lines(self.ui,24,80))
            self.assertIn('GF / HPC WORKSTATION',text)
            self.assertIn('OBSERVED:',text)
            self.assertIn('1 Jobs',text)
            self.assertEqual(self.ui.files,[self.file])
        self.assertEqual(self.bytes(),before)
        self.assertEqual(self.h.scheduler.calls,[])

    def test_review_is_read_only_and_cancellation_never_submits(self):
        before = self.bytes()
        self.review()
        preview = '\n'.join(self.ui.review_lines())
        self.assertIn('+%mem=12000MB',preview)
        self.assertIn('ncpus=8:mem=16000MB',preview)
        self.key('S','no'); self.key('esc')
        self.assertIsNone(self.ui.batch)
        self.assertEqual(self.ui.page,'New job')
        self.assertEqual(self.bytes(),before)
        self.assertEqual(self.h.scheduler.calls,[])

    def test_confirm_executes_exact_reviewed_plan_once_and_returns_dashboard(self):
        self.review()
        expected = self.ui.batch.jobs[0][1].script
        original_submit = self.h.scheduler.submit
        def submit(command):
            self.assertEqual(Path(command[-1]).read_text(),expected)
            return original_submit(command)
        with patch.object(self.h.scheduler,'submit',side_effect=submit), \
             patch.object(self.h.manager,'prepare_batch',side_effect=AssertionError('replanned')):
            self.key('S','SUBMIT')
        self.assertEqual(self.ui.page,'Jobs')
        self.assertEqual(len(self.h.scheduler.calls),1)
        self.assertIn('%mem=12000MB',self.file.read_text())
        self.assertEqual(self.ui.rows[0]['submission_state'],'accepted')
        self.assertNotIn('execution_state', self.ui.rows[0])
        self.assertEqual(self.ui.files,[])
        self.key('S','SUBMIT')
        self.assertEqual(len(self.h.scheduler.calls),1)
        self.key('enter'); self.key('l')
        self.assertTrue(any('123.server' in line for line in self.ui.detail))

    def test_changed_input_after_review_does_not_submit(self):
        self.review()
        changed = SAMPLE.replace('Title','external edit')
        self.file.write_text(changed)
        self.key('S','SUBMIT')
        self.assertEqual(self.file.read_text(),changed)
        self.assertEqual(self.h.scheduler.calls,[])
        self.assertIsNone(self.ui.batch)

    def test_uncertain_submission_visible_and_no_automatic_retry(self):
        self.review()
        self.h.scheduler.result = SubmissionResult(False,'lost reply',UNCERTAIN)
        self.key('S','SUBMIT')
        self.assertEqual(len(self.h.scheduler.calls),1)
        self.assertIn('uncertain',self.ui.notice)
        self.key('5')
        self.assertEqual(len(self.ui.visible_jobs()),1)
        self.assertTrue(self.ui.visible_jobs()[0]['needs_review'])
        self.key('r'); self.key('1')
        self.assertEqual(len(self.h.scheduler.calls),1)

    def test_snapshot_refresh_and_failure_never_invent_execution(self):
        self.review(); self.key('S','SUBMIT')
        snapshot = self.root/'snapshot.json'
        snapshot.write_text(json.dumps({'timestamp':2000000000,'pbs_server':'server','pbs_version':'fixture',
                                        'Jobs':{'123.server':{'job_state':'R'}}}))
        self.key('o',str(snapshot))
        self.assertEqual(self.ui.counts()[0],1)
        self.assertIn('not live','\n'.join(line for line,_ in render_lines(self.ui,30,100)))
        snapshot.write_text('malformed'); self.key('r')
        self.assertIsNone(self.ui.observed)
        self.assertEqual(self.ui.counts()[0],0)
        self.assertTrue(self.ui.issues)

    def test_presets_history_and_recovery_are_in_same_session(self):
        self.key('3'); self.key('enter')
        self.assertEqual(self.ui.page,'New job')
        self.assertEqual(self.ui.settings.preset_loaded,1)
        self.assertEqual(self.ui.settings.memory_mb,48000)
        self.h.paths.log_file.write_text('old | 1.server | calculation | /work\n')
        self.h.paths.full_log_file.write_text('old | 2.server | alternate | /work\n')
        self.key('4'); self.assertIn('1.server',self.ui.history()[0]); self.key('h')
        self.assertIn('2.server',self.ui.history()[0]); self.key('/','absent')
        self.assertEqual(self.ui.history(),[])
        self.assertEqual(self.h.scheduler.calls,[])

    def test_invalid_settings_and_missing_files_do_not_close_session(self):
        self.key('2'); self.key('v')
        self.assertIn('Select at least',self.ui.notice)
        self.assertEqual(self.ui.page,'New job')
        with self.assertRaises(ValueError): self.ui.set_field('Cores','0')
        self.assertEqual(self.ui.settings.cores,12)
        self.key('enter'); self.key('a','missing.com')
        self.assertIn('existing .com',self.ui.notice)
        self.assertEqual(self.ui.page,'Files')
        self.assertEqual(self.h.scheduler.calls,[])

    def test_simulation_refuses_external_paths_and_symlink_escapes(self):
        demo = self.root/'demo'; demo.mkdir(); outside = self.root/'outside.com'; outside.write_text(SAMPLE)
        alias = demo/'alias.com'; alias.symlink_to(outside)
        ui = Workstation(h,self.h.manager,self.h.presets,h.SubmitSettings(),demo,demo=True)
        self.assertEqual(ui.candidates(),[])
        for p in (outside,alias):
            with self.assertRaisesRegex(ValueError,'disposable'): ui.add_file(str(p))
        ui.go('Files'); ui.handle('d',lambda *_:str(self.root))
        self.assertEqual(ui.directory,demo)
        ui.files=[outside]; self.assertFalse(ui.prepare()); self.assertEqual(outside.read_text(),SAMPLE)

    def test_review_scroll_can_reach_last_wrapped_line_and_small_window_is_safe(self):
        self.review()
        self.assertEqual(len(render_lines(self.ui,10,40)),1)
        render_lines(self.ui,18,60)
        for _ in range(1000): self.key('pagedown')
        self.assertGreaterEqual(self.ui.scroll,len(wrap_lines(self.ui.review_lines(),60))-10)
        frame=render_lines(self.ui,18,60)
        self.assertLess(len(frame),18)
        self.assertTrue(all(len(line)<60 for line,_ in frame))
        self.assertTrue(any('S submit' in line or 'S confirm' in line for line,_ in frame))

    def test_demo_noninteractive_launch_refuses_without_modifying_home(self):
        # Interactive transport is opt-in; a pipe does not start a session.
        import subprocess, sys
        home=self.root/'fresh'; home.mkdir()
        p=subprocess.run([sys.executable,str(Path(h.__file__).resolve()),'--dashboard'],
                         env=dict(os.environ,HOME=str(home)),capture_output=True,text=True,timeout=5)
        self.assertEqual(p.returncode,1)
        self.assertIn('interactive terminal',p.stderr)
        self.assertEqual(list(home.iterdir()),[])
