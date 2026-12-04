"""Offline dashboard workflows, resource projection and observation limits."""
import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import hpc_job_submitter as h
from submission import SubmissionResult, UNCERTAIN, inspect_execution_snapshot
from test_characterization import Harness
from workstation import Workstation, render_lines


class DashboardProjectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.h = Harness(temp.name)
        self.snapshot = self.root / 'snapshot.json'
        self.jobs = {}
        self.counter = 0
        self.epoch = 2000000000
        self.ui = Workstation(h, self.h.manager, self.h.presets, h.SubmitSettings(), self.root)

    def attempt(self, filename, job_id, state=None, **extra):
        path = self.h.input(filename)
        result = SubmissionResult(bool(job_id), job_id or 'lost reply', None if job_id else UNCERTAIN)
        self.counter += 1
        instant = datetime.fromtimestamp(self.epoch - 100 + self.counter, timezone.utc)
        with patch('submission.datetime', wraps=datetime) as clock:
            clock.now.return_value = instant
            self.h.manager.journal.submit_once(path=path, proposed=path.read_bytes(), script='fixture',
                command=['fake-qsub'], apply=lambda: None, submit=lambda _: result, log=lambda _: None)
        if state is not None:
            self.jobs[job_id] = dict(job_state=state, **extra)

    def load(self):
        self.snapshot.write_text(json.dumps(dict(timestamp=self.epoch, pbs_server='fixture',
                                                 pbs_version='fixture', Jobs=self.jobs)))
        self.ui.snapshot = self.snapshot
        return self.ui.refresh()

    def key(self, key, value=None):
        self.ui.handle(key, lambda *_: value)

    def frame(self, width=100, height=26):
        return '\n'.join(line for line, _ in render_lines(self.ui, height, width))

    def names(self):
        return [Path(r['input_path']).name for r in self.ui.visible_jobs()]

    def by_id(self):
        return {r['job_id']: r for r in self.ui.rows}

    def populate(self):
        self.attempt('running.com', '1.server', 'R', queue='workq',
                     Resource_List={'ncpus':8,'mem':'16gb','walltime':'72:00:00'},
                     resources_used={'ncpus':8,'mem':'2gb','walltime':'01:30:00','cput':'10:00:00'},
                     qtime='Fri Jul  1 14:42:57 2022', stime='Fri Jul  1 14:43:07 2022')
        self.attempt('queued.com','2.server','Q')
        self.attempt('held.com','3.server','H')
        self.attempt('finished.com','4.server','F',Exit_status=0)
        self.attempt('moved.com','5.server','M')
        self.attempt('missing.com','6.server')
        self.attempt('uncertain.com',None)
        self.load()

    def test_resource_projection_preserves_reported_units_and_separates_request_usage(self):
        self.populate()
        row = self.by_id()['1.server']
        self.assertEqual(row['scheduler_fields'], {'queue':'workq',
            'requested':{'ncpus':8,'mem':'16gb','walltime':'72:00:00'},
            'used':{'ncpus':8,'mem':'2gb','walltime':'01:30:00','cput':'10:00:00'},
            'times':{'qtime':'Fri Jul  1 14:42:57 2022','stime':'Fri Jul  1 14:43:07 2022'}})
        self.assertEqual(row['correlation'],'exact_job_id_only')
        self.assertNotIn('scheduler_fields', self.by_id()['6.server'])

    def test_projection_does_not_expose_environment_or_unrelated_jobs(self):
        self.attempt('a.com','1.server','R',queue='workq',Variable_List={'SECRET':'private'},
                     Resource_List={'ncpus':4,'site_secret':'private'},
                     resources_used={'hook_private':'private'})
        self.jobs['999.server']={'job_state':'R','Job_Owner':'unrelated','queue':'other'}
        self.load()
        report = inspect_execution_snapshot(self.h.manager.journal,self.snapshot)
        self.assertEqual(len(report['attempts']),1)
        self.assertEqual(report['attempts'][0]['scheduler_fields'],{'queue':'workq','requested':{'ncpus':4}})
        self.assertNotIn('private',json.dumps(report))
        self.assertNotIn('999.server',json.dumps(report))

    def test_malformed_optional_fields_are_omitted_and_reported_without_losing_state(self):
        self.attempt('a.com','1.server','R',queue='bad\nqueue',
                     Resource_List={'ncpus':True,'mem':'untyped','walltime':'1:99:00'},
                     resources_used={'mem':'0kb','ncpus':'0','walltime':'0:00:00'},qtime=[])
        self.load()
        row=self.by_id()['1.server']
        self.assertEqual(row['execution_state'],'running')
        self.assertEqual(row['scheduler_fields'],{'used':{'ncpus':0,'mem':'0kb','walltime':'0:00:00'}})
        self.assertEqual(len(self.ui.issues),5)

    def test_optional_fields_do_not_cross_a_disproved_identity(self):
        self.attempt('a.com','1.server','R',ctime=1,queue='workq',Resource_List={'ncpus':4})
        self.load()
        row=self.by_id()['1.server']
        self.assertEqual(row['reason'],'pbs_job_predates_attempt')
        self.assertNotIn('scheduler_fields',row)

    def test_status_views_partition_and_filter_without_changing_global_counts(self):
        self.populate(); counts=self.ui.counts()
        self.assertEqual(len(self.names()),7)
        self.key('F'); self.assertEqual(set(self.names()),{'running.com','queued.com','held.com'})
        self.key('/','workq'); self.assertEqual(self.names(),['running.com'])
        self.key('/',''); self.key('f'); self.assertEqual(self.names(),['finished.com'])
        self.key('f'); self.assertEqual(set(self.names()),{'moved.com','missing.com','uncertain.com'})
        self.key('f'); self.assertEqual(self.names(),['uncertain.com'])
        self.key('f'); self.assertEqual(len(self.names()),7)
        self.assertEqual(self.ui.counts(),counts)

    def test_selection_and_filter_survive_tabs_refresh_and_back_from_detail(self):
        self.populate(); self.key('f'); self.key('/','com')
        self.ui.cursor=self.names().index('queued.com')
        selected=self.ui.selected_job()['attempt_id']
        self.key('2'); self.key('3'); self.key('1')
        self.assertEqual(self.ui.query,'com'); self.assertEqual(self.ui.selected_job()['attempt_id'],selected)
        self.attempt('newer.com','7.server','Q'); self.load()
        self.assertEqual(self.ui.selected_job()['attempt_id'],selected)
        self.key('enter'); self.assertEqual(self.ui.page,'Details')
        self.key('esc'); self.assertEqual(self.ui.selected_job()['attempt_id'],selected)
        self.key('5'); self.key('enter'); self.key('esc')
        self.assertEqual(self.ui.page,'Recovery')

    def test_refresh_rebuilds_open_details_and_missing_snapshot_clears_old_observation(self):
        self.populate(); self.ui.cursor=self.names().index('running.com'); self.key('enter')
        self.assertTrue(any('01:30:00' in l for l in self.ui.detail))
        self.jobs['1.server']['resources_used']['walltime']='02:30:00'; self.load()
        self.assertTrue(any('02:30:00' in l for l in self.ui.detail))
        self.snapshot.write_text('broken'); self.key('r')
        self.assertIsNone(self.ui.observed)
        self.assertNotIn('02:30:00','\n'.join(self.ui.detail))
        self.assertIn('unavailable',self.ui.notice.lower())
        self.assertIn('Snapshot unavailable',self.frame())

    def test_snapshot_age_uses_render_clock_and_flags_future_clock(self):
        self.populate()
        with patch('workstation.datetime',wraps=datetime) as clock:
            clock.now.return_value=datetime.fromtimestamp(self.epoch+125,timezone.utc)
            frame=self.frame(80,24)
            self.assertIn('age 2m',frame); self.assertIn('not live',frame)
            clock.now.return_value=datetime.fromtimestamp(self.epoch-125,timezone.utc)
            self.assertIn('clock ahead 2m',self.frame(80,24))

    def test_compact_wide_frame_and_detail_preserve_context(self):
        self.populate(); self.ui.cursor=self.names().index('running.com')
        for height,width in ((18,60),(24,80),(32,120)):
            with self.subTest(width=width):
                lines=render_lines(self.ui,height,width)
                self.assertLess(len(lines),height)
                self.assertTrue(all(len(line)<width for line,_ in lines))
                frame='\n'.join(line for line,_ in lines)
                self.assertIn('F view',frame); self.assertIn('workq',frame)
                self.assertIn('1 Jobs',frame)
                self.assertIn('Q quit',frame)
                self.assertIn('Enter',frame)
        self.assertIn('WALL USED',self.frame(120,32))
        self.key('enter')
        text='\n'.join(self.ui.detail)
        for value in ('Requested','Used','72:00:00','01:30:00','as reported','exact_job_id_only'):
            self.assertIn(value,text)

    def test_dashboard_read_only_navigation_and_refresh(self):
        self.populate()
        before={p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with patch('submission.subprocess.run',side_effect=AssertionError('scheduler contact')):
            self.key('f'); self.key('enter'); self.key('r'); self.key('esc'); self.key('3'); self.key('1'); self.key('r')
        self.assertEqual(before,{p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        self.assertEqual(self.h.scheduler.calls,[])
