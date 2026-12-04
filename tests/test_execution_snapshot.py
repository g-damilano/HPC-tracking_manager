"""Offline status correlation; all PBS responses and local records are synthetic."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from submission import AttemptJournal, SubmissionResult, UNCERTAIN, inspect_execution_snapshot


class ExecutionSnapshotTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        self.journal = AttemptJournal(self.home / 'bin' / '.gf-receipts')
        self.snapshot = self.root / 'snapshot.json'
        self.counter = 0
        self.timestamp = 2000000000

    def attempt(self, job_id=None, *, state=None, history_fail=False):
        self.counter += 1
        path = self.root / f'job{self.counter}.com'
        path.write_bytes(b'input')
        def log(_):
            if history_fail:
                raise OSError('synthetic history failure')
        result = SubmissionResult(job_id is not None, job_id or 'no response', state)
        report = self.journal.submit_once(path=path, proposed=b'input', script='fixture',
                                          command=['fake-qsub'], apply=lambda: None,
                                          submit=lambda _: result, log=log)
        return report

    def fixture(self, jobs, **changes):
        doc = dict(timestamp=self.timestamp, pbs_server='server', pbs_version='fixture', Jobs=jobs)
        doc.update(changes)
        self.snapshot.write_text(json.dumps(doc))
        return doc

    def report(self, jobs, **changes):
        self.fixture(jobs, **changes)
        return inspect_execution_snapshot(self.journal, self.snapshot)

    def by_id(self, report):
        return {row['job_id']: row for row in report['attempts']}

    def files(self):
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def test_state_matrix_and_exit_status(self):
        states = [('Q','queued'),('R','running'),('H','held'),('W','waiting'),
                  ('S','suspended'),('U','suspended'),('E','exiting'),('T','transit'),
                  ('M','moved'),('B','array_running'),('X','finished_or_deleted')]
        jobs = {}
        for i, (code, _) in enumerate(states):
            key = f'{i+1}.server'
            self.attempt(key)
            jobs[key] = {'job_state': code, 'Exit_status':0}
        for key, exit_status in [('20.server',0),('21.server',7),('22.server',-3),('23.server','0')]:
            self.attempt(key)
            jobs[key] = {'job_state':'F','Exit_status':exit_status}
        self.attempt('24.server')
        jobs['24.server'] = {'job_state':'F'}
        result = self.report(jobs)
        by_id = self.by_id(result)
        for i, (_, expected) in enumerate(states):
            self.assertEqual(by_id[f'{i+1}.server']['execution_state'], expected)
        for key, expected in [('20.server','finished_zero_exit'),('21.server','finished_nonzero_exit'),
                              ('22.server','finished_nonzero_exit'),('23.server','finished_zero_exit'),
                              ('24.server','finished_unknown')]:
            self.assertEqual(by_id[key]['execution_state'], expected)
        self.assertFalse(result['issues'])
        self.assertIn('not live status',result['scope'])

    def test_missing_does_not_mean_completed_and_ignores_unrelated_jobs(self):
        self.attempt('123.server')
        result = self.report({'123.other':{'job_state':'F','Exit_status':0},
                              '999.server':{'job_state':'R','Variable_List':{'SECRET':'do not expose'}}})
        self.assertEqual(len(result['attempts']),1)
        self.assertEqual(result['attempts'][0]['reason'],'not_observed_in_snapshot')
        self.assertEqual(result['attempts'][0]['execution_state'],'unknown')
        self.assertNotIn('SECRET',json.dumps(result))

    def test_uncertain_and_rejected_never_correlate(self):
        self.attempt(state=UNCERTAIN)
        self.attempt()
        report = self.report({'123.server':{'job_state':'R'}})
        self.assertEqual(len(report['attempts']),2)
        for row in report['attempts']:
            self.assertEqual(row['execution_state'],'unknown')
            self.assertEqual(row['reason'],'no_confirmed_submission_id')

    def test_accepted_incomplete_history_stays_visible_and_not_reconciled(self):
        self.attempt('123.server',history_fail=True)
        self.fixture({'123.server':{'job_state':'R'}})
        before = self.files()
        result = inspect_execution_snapshot(self.journal,self.snapshot)
        self.assertEqual(result['attempts'][0]['execution_state'],'running')
        self.assertTrue(result['attempts'][0]['needs_review'])
        self.assertEqual(result['attempts'][0]['history'],'incomplete')
        self.assertEqual(before,self.files())

    def test_duplicate_local_id_blocks_correlation(self):
        self.attempt('123.server')
        self.attempt('123.server')
        result = self.report({'123.server':{'job_state':'F','Exit_status':0}})
        self.assertEqual(len(result['issues']),1)
        self.assertTrue(all(row['reason']=='duplicate_local_job_id' for row in result['attempts']))

    def test_bare_id_never_matches_bare_or_qualified_id(self):
        self.attempt('123')
        result = self.report({'123':{'job_state':'R'},'123.server':{'job_state':'R'}})
        self.assertEqual(result['attempts'][0]['reason'],'job_id_not_server_qualified')

    def test_snapshot_before_submission_is_unknown(self):
        self.attempt('123.server')
        result = self.report({'123.server':{'job_state':'F','Exit_status':0}},timestamp=1)
        self.assertEqual(result['attempts'][0]['reason'],'snapshot_predates_attempt')

    def test_numeric_creation_time_can_disprove_identity(self):
        self.attempt('123.server')
        for ctime, expected in [(1,'pbs_job_predates_attempt'),(self.timestamp+1,'pbs_job_postdates_snapshot')]:
            with self.subTest(ctime=ctime):
                result = self.report({'123.server':{'job_state':'R','ctime':ctime}})
                self.assertEqual(result['attempts'][0]['reason'],expected)
                self.assertTrue(result['issues'])
        result = self.report({'123.server':{'job_state':'R','ctime':'local text time'}})
        self.assertEqual(result['attempts'][0]['correlation'],'exact_job_id_only')
        self.assertEqual(result['attempts'][0]['execution_state'],'running')

    def test_array_parent_and_contradictory_terminal_outcome(self):
        self.attempt('123[].server')
        self.attempt('124.server')
        self.attempt('125[1].server')
        result = self.report({'123[].server':{'job_state':'F','Exit_status':0},
                              '124.server':{'job_state':'F','Exit_status':0,'substate':93},
                              '125[1].server':{'job_state':'F','Exit_status':0}})
        rows = self.by_id(result)
        self.assertEqual(rows['123[].server']['execution_state'],'finished_unknown')
        self.assertEqual(rows['124.server']['reason'],'contradictory_terminal_evidence')
        self.assertEqual(rows['125[1].server']['execution_state'],'finished_zero_exit')
        self.assertTrue(result['issues'])

    def test_invalid_job_fields_are_not_promoted(self):
        self.attempt('123.server')
        for record in [None,{'job_state':'C'}, {'job_state':[]}, {'job_state':'F','Exit_status':True},
                       {'job_state':'F','Exit_status':'zero'}]:
            with self.subTest(record=record):
                result = self.report({'123.server':record})
                self.assertTrue(result['issues'])
                self.assertIn(result['attempts'][0]['execution_state'],('unknown','finished_unknown'))

    def test_invalid_snapshot_and_duplicate_keys_fail_closed(self):
        for changes in [{'timestamp':True},{'timestamp':-1},{'timestamp':'1'},
                        {'timestamp':10**30},{'pbs_server':''},{'pbs_version':None},{'Jobs':[]}]:
            with self.subTest(changes=changes):
                self.fixture({},**changes)
                with self.assertRaises(ValueError):
                    inspect_execution_snapshot(self.journal,self.snapshot)
        for raw in ['not JSON','{"Jobs":{},"Jobs":{}}','{"timestamp":NaN}',
                    '{"timestamp":2,"pbs_server":"s","pbs_version":"v","Jobs":{"1.s":{"job_state":"R","job_state":"F"}}}']:
            with self.subTest(raw=raw):
                self.snapshot.write_text(raw)
                with self.assertRaises(ValueError):
                    inspect_execution_snapshot(self.journal,self.snapshot)
        self.assertFalse(self.journal.root.exists())

    def test_exact_snapshot_provenance_and_read_only_empty_journal(self):
        self.fixture({'1.server':{'job_state':'R'}})
        before = self.files()
        with patch('submission.subprocess.run',side_effect=AssertionError('scheduler called')):
            report = inspect_execution_snapshot(self.journal,self.snapshot)
        self.assertEqual(report['attempts'],[])
        self.assertEqual(report['snapshot']['sha256'],hashlib.sha256(self.snapshot.read_bytes()).hexdigest())
        self.assertEqual(report['snapshot']['timestamp'],self.timestamp)
        self.assertEqual(before,self.files())
        self.assertFalse(self.journal.root.exists())

    def test_local_journal_issue_is_propagated(self):
        self.attempt(state=UNCERTAIN)
        guard = next((self.journal.root/'pending').glob('*.json'))
        guard.write_text('broken')
        result = self.report({})
        self.assertTrue(result['issues'])
        self.assertTrue(guard.exists())

    @unittest.skipUnless(os.name=='posix','requires POSIX HOME and PATH fixture')
    def test_real_cli_no_scheduler_or_write(self):
        self.attempt('123.server')
        self.fixture({'123.server':{'job_state':'R'}})
        stub = self.root/'stub'; stub.mkdir()
        sentinel = self.root/'called'
        for name in ('qsub','qstat','qdel','g09'):
            p = stub/name; p.write_text('#!/bin/sh\ntouch "$SENTINEL"\nexit 99\n'); p.chmod(0o700)
        env = dict(os.environ,HOME=str(self.home),PATH=str(stub)+os.pathsep+os.defpath,
                   SENTINEL=str(sentinel),PYTHONDONTWRITEBYTECODE='1')
        script = Path(__file__).resolve().parents[1]/'hpc_job_submitter.py'
        before = self.files()
        result = subprocess.run([sys.executable,str(script),'--status',str(self.snapshot)],
                                env=env,cwd=self.root,capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)['attempts'][0]['execution_state'],'running')
        invalid = subprocess.run([sys.executable,str(script),'--status',str(self.snapshot),'job.com'],
                                 env=env,cwd=self.root,capture_output=True,text=True,timeout=10)
        self.assertEqual(invalid.returncode,1,invalid.stderr)
        self.assertFalse(sentinel.exists())
        self.assertEqual(before,self.files())

    def test_snapshot_must_be_a_regular_file_and_fit_size_bound(self):
        with self.assertRaisesRegex(ValueError,'regular file'):
            inspect_execution_snapshot(self.journal,self.root)
        self.fixture({})
        with patch('submission._SNAPSHOT_LIMIT',10):
            with self.assertRaisesRegex(ValueError,'exceeds'):
                inspect_execution_snapshot(self.journal,self.snapshot)
        self.assertFalse(self.journal.root.exists())

    @unittest.skipUnless(os.name=='posix','requires POSIX executable fixture')
    def test_packaged_status_and_existing_inspection_commands(self):
        from build_gf import build
        self.attempt('123.server')
        self.fixture({'123.server':{'job_state':'F','Exit_status':0}})
        source = Path(__file__).resolve().parents[1]
        command, digest = build(source,self.root/'dist')
        stub = self.root/'stub'; stub.mkdir()
        (stub/'python3').symlink_to(sys.executable)
        sentinel = self.root/'called'
        for name in ('qsub','qstat','qdel','g09'):
            p = stub/name; p.write_text('#!/bin/sh\ntouch "$SENTINEL"\nexit 99\n'); p.chmod(0o700)
        env = dict(os.environ,HOME=str(self.home),PATH=str(stub)+os.pathsep+os.defpath,
                   SENTINEL=str(sentinel),PYTHONDONTWRITEBYTECODE='1')
        before = self.files()
        for args in (['--status',str(self.snapshot)],['--attempts'],['--pending']):
            with self.subTest(args=args):
                proc = subprocess.run([str(command),*args],env=env,cwd=self.root,
                                      capture_output=True,text=True,timeout=10)
                self.assertEqual(proc.returncode,0,proc.stderr)
                if args[0]=='--status':
                    self.assertEqual(json.loads(proc.stdout)['attempts'][0]['execution_state'],'finished_zero_exit')
                elif args[0]=='--pending':
                    self.assertEqual(json.loads(proc.stdout)['attempts'],[])
                else:
                    self.assertEqual(json.loads(proc.stdout)['attempts'][0]['submission_state'],'accepted')
        self.assertEqual(digest,hashlib.sha256(command.read_bytes()).hexdigest())
        self.assertEqual(before,self.files())
        self.assertFalse(sentinel.exists())


if __name__=='__main__':
    unittest.main()
