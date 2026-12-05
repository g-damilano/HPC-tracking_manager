"""Manual PBS status: use only synthetic receipts and disposable fake executables."""
import errno
import importlib.util
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import hpc_job_submitter as h
import submission as s
from build_gf import build
from test_characterization import Harness
from workstation import Workstation, render_lines


def fixture(jobs):
    return json.dumps(dict(timestamp=int(time.time()) + 1, pbs_server='server',
                           pbs_version='fixture', Jobs=jobs)).encode()


class ManualQueryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.h = Harness(self.root)
        self.journal = self.h.manager.journal
        self.counter = 0
        self.transport = Mock(side_effect=lambda ids: fixture({i: {'job_state': 'R'} for i in ids}))

    def attempt(self, job_id=None, *, name=None):
        self.counter += 1
        path = self.h.input(name or f'job{self.counter}.com')
        result = s.SubmissionResult(True, job_id) if job_id else s.SubmissionResult(False, 'lost', s.UNCERTAIN)
        receipt = self.journal.submit_once(path=path, proposed=path.read_bytes(), script='fixture',
                                          command=['fake-qsub'], apply=lambda: None,
                                          submit=lambda _: result, log=lambda _: None)
        return json.loads(receipt.receipt.read_text())['attempt_id']

    def ui(self, enabled=True, **kwargs):
        return Workstation(h, self.h.manager, self.h.presets, h.SubmitSettings(), self.root,
                           manual_pbs=enabled, status_transport=self.transport, **kwargs)

    def bytes(self):
        return {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def test_empty_and_ambiguous_selections_never_contact_scheduler(self):
        for job in (None, '123', '123.server@route', '55.server', '55.server'):
            self.attempt(job)
        for selected in ([], None):
            report = s.inspect_scheduler_status(self.journal, selected, transport=self.transport)
            self.assertIsNone(report['snapshot'])
            self.assertEqual(report['query']['requested'], 0)
        self.transport.assert_not_called()

    def test_exact_selected_receipt_scope_ignores_unrequested_records(self):
        chosen = self.attempt('123.server')
        self.attempt('124.server')
        self.transport.side_effect = None
        self.transport.return_value = fixture({'123.server': {'job_state': 'R', 'queue': 'workq'},
                                               '124.server': {'job_state': 'F', 'Exit_status': 0},
                                               '999.other': {'Job_Owner': 'private'}})
        before = self.bytes()
        report = s.inspect_scheduler_status(self.journal, [chosen], transport=self.transport)
        self.transport.assert_called_once_with(['123.server'])
        rows = {r['job_id']:r for r in report['attempts']}
        self.assertEqual(rows['123.server']['execution_state'], 'running')
        self.assertEqual(rows['124.server']['reason'], 'not_requested_in_query')
        self.assertEqual(rows['124.server']['execution_state'], 'unknown')
        self.assertNotIn('private', json.dumps(report))
        self.assertNotIn('999.other', json.dumps(report))
        self.assertIn('unrequested', report['issues'][0])
        self.assertEqual(report['snapshot']['source'], 'qstat')
        self.assertEqual(self.bytes(), before)

    def test_missing_requested_job_is_unknown_not_finished(self):
        chosen = self.attempt('123.server')
        self.transport.side_effect = None
        self.transport.return_value = fixture({})
        report = s.inspect_scheduler_status(self.journal, [chosen], transport=self.transport)
        row = report['attempts'][0]
        self.assertEqual((row['execution_state'],row['reason']), ('unknown','not_observed_in_snapshot'))

    def test_current_unfiltered_receipts_are_bounded_to_newest_32(self):
        for n in range(35):
            self.attempt(f'{n+1}.server')
        expected = [r['job_id'] for r in self.journal.inspect()['attempts']][:s.QUERY_LIMIT]
        report = s.inspect_scheduler_status(self.journal, None, transport=self.transport)
        self.transport.assert_called_once_with(expected)
        self.assertEqual(report['query'], {'requested':32, 'eligible':35})
        self.assertEqual(sum(r['execution_state']=='running' for r in report['attempts']),32)
        self.assertEqual(sum(r['reason']=='not_requested_in_query' for r in report['attempts']),3)

    def test_duplicate_ids_excluded_even_when_only_one_duplicate_selected(self):
        chosen = self.attempt('123.server')
        self.attempt('123.server')
        report = s.inspect_scheduler_status(self.journal,[chosen],transport=self.transport)
        self.assertIsNone(report['snapshot'])
        self.transport.assert_not_called()

    def test_changed_local_evidence_during_query_refuses_observations(self):
        chosen = self.attempt('123.server')
        def change(ids):
            self.attempt('456.server')
            return fixture({'123.server':{'job_state':'R'}})
        self.transport.side_effect = change
        with self.assertRaisesRegex(ValueError, 'changed during PBS query'):
            s.inspect_scheduler_status(self.journal,[chosen],transport=self.transport)
        self.assertEqual(len(self.journal.inspect()['attempts']),2)

    def test_malformed_response_rejected_by_shared_snapshot_parser(self):
        chosen = self.attempt('123.server')
        for raw in (b'not JSON', b'{"Jobs":{},"Jobs":{}}', b'{"timestamp":NaN}'):
            self.transport.side_effect = None
            self.transport.return_value = raw
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                s.inspect_scheduler_status(self.journal,[chosen],transport=self.transport)

    def test_default_and_opt_in_launch_never_query_automatically(self):
        self.attempt('123.server')
        default = self.ui(False)
        default.handle('r',lambda *_:None)
        default.handle('p',lambda *_:None)
        model = self.ui()
        for key in ('3','r','4','r','5','r','1'):
            model.handle(key,lambda *_:None)
        for width,height in ((60,18),(80,24),(120,32)):
            frame = '\n'.join(line for line,_ in render_lines(model,height,width))
            self.assertIn('MANUAL PBS', frame)
            self.assertIn('R query', frame)
            self.assertIn('P query one', frame)
            self.assertIn('Q quit', frame)
        self.transport.assert_not_called()

    def test_all_refresh_includes_new_external_receipt_and_p_queries_selected(self):
        self.attempt('123.server')
        model = self.ui()
        self.attempt('124.server')  # a receipt written by another session
        model.handle('R',lambda *_:None)
        self.assertEqual(set(self.transport.call_args.args[0]),{'123.server','124.server'})
        self.assertEqual(model.counts()[0],2)
        chosen = model.selected_job()['job_id']
        model.handle('P',lambda *_:None)
        self.transport.assert_called_with([chosen])
        self.assertEqual(model.counts()[0],1)
        self.assertIn('1/1 IDs','\n'.join(line for line,_ in render_lines(model,24,80)))
        self.assertEqual(model.selected_job()['job_id'],chosen)
        model.open_detail()
        self.assertIn('Manual PBS result','\n'.join(model.detail))

    def test_search_limits_manual_refresh_to_visible_selection(self):
        self.attempt('123.server',name='opt.com')
        self.attempt('124.server',name='freq.com')
        model = self.ui()
        model.handle('/',lambda *_:'opt.com')
        before = self.bytes()
        model.handle('r',lambda *_:None)
        self.transport.assert_called_once_with(['123.server'])
        self.assertEqual(model.selected_job()['job_id'],'123.server')
        self.assertEqual(self.bytes(),before)
        self.assertEqual(self.h.scheduler.calls,[])

    def test_error_and_interrupt_clear_old_observations_and_keep_draft(self):
        self.attempt('123.server')
        model = self.ui()
        path = self.h.input('draft.com')
        model.add_file(str(path))
        model.handle('r',lambda *_:None)
        self.assertEqual(model.counts()[0],1)
        for error in (ValueError('invalid reply'), KeyboardInterrupt()):
            self.transport.side_effect = error
            model.handle('r',lambda *_:None)
            self.assertIsNone(model.observed)
            self.assertEqual(model.counts()[0],0)
            self.assertIn('unavailable',model.notice)
            self.assertEqual(model.files,[path])
            self.assertEqual(model.page,'Jobs')

    def test_import_mode_never_queries_and_clearing_import_does_not_query(self):
        self.attempt('123.server')
        model = self.ui()
        snapshot = self.root/'snapshot.json'
        snapshot.write_bytes(fixture({'123.server':{'job_state':'Q'}}))
        model.handle('o',lambda *_:str(snapshot))
        model.handle('r',lambda *_:None)
        model.handle('p',lambda *_:None)
        self.assertEqual(model.counts()[1],1)
        self.transport.assert_not_called()
        model.handle('o',lambda *_:'')
        self.assertIsNone(model.observed)
        self.transport.assert_not_called()
        model.handle('r',lambda *_:None)
        self.transport.assert_called_once()

    def test_local_reload_keeps_prior_observations_with_original_timestamp(self):
        self.attempt('123.server')
        model = self.ui()
        model.handle('r',lambda *_:None)
        timestamp = model.observed['timestamp']
        self.attempt('124.server')
        model.handle('3',lambda *_:None)
        model.handle('r',lambda *_:None)
        self.transport.assert_called_once()
        self.assertEqual(model.observed['timestamp'],timestamp)
        self.assertEqual(model.observed['retained'],1)
        self.assertEqual(model.counts()[0],1)
        self.assertIn('PBS retained','\n'.join(line for line,_ in render_lines(model,24,80)))
        self.assertEqual(next(r for r in model.rows if r['job_id']=='124.server').get('execution_state','unknown'),'unknown')

    def test_local_duplicate_invalidates_prior_observation(self):
        self.attempt('123.server')
        model = self.ui()
        model.handle('r',lambda *_:None)
        self.attempt('123.server')
        model.handle('3',lambda *_:None)
        model.handle('r',lambda *_:None)
        self.transport.assert_called_once()
        self.assertIsNone(model.observed)
        self.assertEqual(model.counts()[0],0)

    def test_noninteractive_pbs_refuses_in_isolated_home_without_query(self):
        home = self.root/'fresh-home'; home.mkdir()
        stub = self.root/'stub'; stub.mkdir()
        sentinel = self.root/'called'
        fake = stub/'qstat'; fake.write_text('#!/bin/sh\ntouch "$SENTINEL"\nexit 99\n'); fake.chmod(0o700)
        env = dict(os.environ,HOME=str(home),PATH=str(stub)+os.pathsep+os.defpath,SENTINEL=str(sentinel))
        result = subprocess.run([sys.executable,str(Path(h.__file__).resolve()),'--dashboard-pbs'],
                                cwd=home,env=env,capture_output=True,text=True,timeout=5)
        self.assertEqual(result.returncode,1)
        self.assertIn('interactive terminal',result.stderr)
        self.assertFalse(sentinel.exists())
        self.assertEqual(list(home.iterdir()),[])

    def test_submit_returns_to_dashboard_without_status_query(self):
        model = self.ui()
        model.go('New job')
        model.add_file(str(self.h.input('draft.com')))
        self.assertTrue(model.prepare())
        model.submit('SUBMIT')
        self.assertEqual(len(self.h.scheduler.calls),1)
        self.assertEqual(model.page,'Jobs')
        self.transport.assert_not_called()
        self.assertIsNone(model.observed)

    def test_demo_cannot_enable_manual_pbs_and_noninteractive_launch_refuses(self):
        with self.assertRaisesRegex(ValueError,'Simulation'):
            self.ui(demo=True)
        with patch('hpc_job_submitter.build_app',return_value=(self.h.cli,self.h.manager,h.SubmitSettings())), \
             patch('workstation.run_terminal',side_effect=ValueError('terminal required')) as terminal:
            with self.assertRaisesRegex(ValueError,'terminal required'):
                h.main(['--dashboard-pbs'])
            self.assertTrue(terminal.call_args.args[0].manual_pbs)
        self.transport.assert_not_called()
        with self.assertRaises(ValueError):
            h.main(['--dashboard-pbs','unexpected'])


@unittest.skipUnless(os.name=='posix','requires POSIX subprocess pipes')
class TransportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.stub = self.root/'qstat'
        self.args = self.root/'argv.json'
        env = dict(os.environ, PATH=str(self.root), ARGV=str(self.args))
        environment = patch.dict(os.environ,env,clear=True)
        environment.start(); self.addCleanup(environment.stop)

    def fake(self, content):
        self.stub.write_text(f'#!{sys.executable}\nimport os,sys,json,time\n' + content)
        self.stub.chmod(0o700)

    def test_actual_process_argv_is_exact_and_stdout_is_returned(self):
        self.fake('open(os.environ["ARGV"],"w").write(json.dumps(sys.argv[1:]))\nsys.stdout.write("fixture")\n')
        result = s._query_pbs(['123.server','124[1].server'])
        self.assertEqual(result,b'fixture')
        self.assertEqual(json.loads(self.args.read_text()),['-f','-x','-F','json','123.server','124[1].server'])

    def test_nonzero_and_diagnostics_do_not_admit_partial_output(self):
        for body, reason in (("print('partial'); sys.exit(1)",'exit 1'),
                             ("print('partial'); print('private diagnostic',file=sys.stderr)",'diagnostics')):
            self.fake(body+'\n')
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError,reason) as error:
                s._query_pbs(['123.server'])
            self.assertNotIn('private diagnostic',str(error.exception))

    def test_output_bounds_for_both_pipes(self):
        for stream, limit in (('stdout','_SNAPSHOT_LIMIT'),('stderr','_QUERY_STDERR_LIMIT')):
            self.fake(f'sys.{stream}.write("x"*50000)\n')
            with self.subTest(stream=stream), patch.object(s,limit,128), self.assertRaisesRegex(ValueError,stream+' exceeded'):
                s._query_pbs(['123.server'])

    def test_timeout_terminates_disposable_transport(self):
        self.fake('time.sleep(30)\n')
        started = time.monotonic()
        with self.assertRaisesRegex(ValueError,'timed out'):
            s._query_pbs(['123.server'],timeout=.2)
        self.assertLess(time.monotonic()-started,5)

    def test_no_unscoped_or_option_like_or_duplicate_id_is_spawned(self):
        with patch('submission.subprocess.Popen',side_effect=AssertionError('spawned')):
            for ids in ([],['-x'],['123'],['123.server@route'],['1.server','1.server'],
                        [f'{n}.server' for n in range(33)]):
                with self.subTest(ids=ids), self.assertRaises(ValueError):
                    s._query_pbs(ids)

    def test_missing_executable_reports_failure_without_fallback(self):
        with self.assertRaises(FileNotFoundError):
            s._query_pbs(['123.server'])


@unittest.skipUnless(os.name=='posix' and importlib.util.find_spec('curses'), 'requires POSIX curses terminal')
class PackagedManualQueryTests(unittest.TestCase):
    def test_actual_packaged_terminal_requires_explicit_refresh(self):
        import curses, fcntl, pty, termios
        try:
            curses.setupterm(term='xterm')
        except curses.error as exc:
            self.skipTest(str(exc))
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            home = root/'home'; home.mkdir()
            work = root/'work'; work.mkdir()
            paths = h.Paths(bin_dir=home/'bin',script_file=home/'bin'/'.rng',
                            presets_file=home/'bin'/'.presets',log_file=home/'bin'/'.wlog',
                            full_log_file=home/'bin'/'.wulog')
            path = work/'sample.com'; path.write_bytes(b'synthetic')
            journal = s.AttemptJournal(paths.bin_dir/'.gf-receipts')
            journal.submit_once(path=path,proposed=b'synthetic',script='fixture',command=['fake'],
                                apply=lambda:None,submit=lambda _:s.SubmissionResult(True,'123.server'),log=lambda _:None)
            stub = root/'stub'; stub.mkdir()
            trace = root/'argv.jsonl'; sentinel = root/'forbidden'
            fake = stub/'qstat'
            fake.write_text(f'#!{sys.executable}\nimport sys,json,os,time\n'
                            'with open(os.environ["TRACE"],"a") as f: f.write(json.dumps(sys.argv[1:])+"\\n")\n'
                            'print(json.dumps(dict(timestamp=int(time.time())+1,pbs_server="server",pbs_version="fixture",Jobs={"123.server":{"job_state":"R"}})))\n')
            fake.chmod(0o700)
            for cmd in ('qsub','qdel','g09'):
                p=stub/cmd; p.write_text('#!/bin/sh\ntouch "$SENTINEL"\nexit 99\n'); p.chmod(0o700)
            (stub/'python3').symlink_to(sys.executable)
            exe,_=build(Path(__file__).resolve().parents[1],root/'dist')
            before={p:p.read_bytes() for p in home.rglob('*') if p.is_file()}
            master,slave=pty.openpty()
            fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',24,80,0,0))
            env=dict(os.environ,HOME=str(home),TERM='xterm',ESCDELAY='40',
                     PATH=str(stub)+os.pathsep+os.defpath,TRACE=str(trace),SENTINEL=str(sentinel))
            proc=subprocess.Popen([str(exe),'--dashboard-pbs'],stdin=slave,stdout=slave,stderr=slave,env=env,cwd=work)
            os.close(slave)
            pending=b''
            def expect(text):
                nonlocal pending
                target=text.encode(); deadline=time.monotonic()+6
                while target not in pending:
                    remaining=deadline-time.monotonic()
                    if remaining<=0 or not select.select([master],[],[],remaining)[0]:
                        self.fail(f'Terminal did not display {text!r}; tail {pending[-400:]!r}')
                    try: chunk=os.read(master,65536)
                    except OSError as exc:
                        if exc.errno!=errno.EIO: raise
                        chunk=b''
                    if not chunk: self.fail(f'Terminal exited before {text!r}')
                    pending+=chunk
                pending=pending.split(target,1)[1]
            try:
                expect('MANUAL PBS'); expect('R query')
                self.assertFalse(trace.exists())
                os.write(master,b'R'); expect('PBS result')
                self.assertEqual([json.loads(line) for line in trace.read_text().splitlines()],
                                 [['-f','-x','-F','json','123.server']])
                time.sleep(1.2)
                self.assertEqual(len(trace.read_text().splitlines()),1)
                os.write(master,b'3'); expect('PRESETS | Enter')
                os.write(master,b'R'); time.sleep(.2)
                self.assertEqual(len(trace.read_text().splitlines()),1)
                os.write(master,b'1'); expect('JOBS [All]')
                os.write(master,b'P'); expect('PBS query: 1/1 eligible IDs requested')
                self.assertEqual(len(trace.read_text().splitlines()),2)
                os.write(master,b'q'); self.assertEqual(proc.wait(timeout=6),0)
            finally:
                if proc.poll() is None: proc.kill(); proc.wait(timeout=5)
                os.close(master)
            self.assertFalse(sentinel.exists())
            self.assertEqual(before,{p:p.read_bytes() for p in home.rglob('*') if p.is_file()})
