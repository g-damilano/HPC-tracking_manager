"""History is a bounded, explicit read-only snapshot, not a per-frame disk read."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import hpc_job_submitter as h
import workstation as w
from test_characterization import Harness


class HistoryViewTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.h = Harness(t.name)
        self.model = w.Workstation(h, self.h.manager, self.h.presets,
                                   h.SubmitSettings(), self.h.root)
        self.log = self.h.paths.log_file
        self.full = self.h.paths.full_log_file
        self.log.write_text('first | 1.server | alpha | /work\nsecond | 2.server | beta | /work\n')
        self.full.write_text('alternate | 3.server | gamma | /work\n')

    def key(self, key, response=None):
        self.assertTrue(self.model.handle(key, lambda *args: response))

    def rendered(self, height=18, width=60):
        return '\n'.join(line for line, _ in w.render_lines(self.model, height, width))

    def test_redraw_and_search_do_not_reopen_log(self):
        self.key('4')
        before = self.model.history()
        self.log.write_text('new external record\n')
        self.assertEqual(self.model.history(), before)
        for _ in range(5):
            self.assertIn('second', self.rendered(24,80))
        self.key('/', 'ALPHA')
        self.assertEqual(self.model.history(), [before[1]])
        self.assertEqual(self.h.scheduler.calls, [])

    def test_reload_switch_and_reenter_read_new_snapshot(self):
        self.key('4')
        self.log.write_text('changed\n')
        self.key('R')
        self.assertEqual(self.model.history(), ['changed'])
        self.key('H')
        self.assertIn('gamma', self.model.history()[0])
        self.full.write_text('new alternate\n')
        self.key('1'); self.key('4')
        self.assertEqual(self.model.history(), ['new alternate'])
        self.key('H')
        self.assertEqual(self.model.history(), ['changed'])

    def test_missing_empty_and_no_matches_are_distinct(self):
        self.log.unlink()
        self.key('4')
        self.assertIn('missing', self.rendered().lower())
        self.log.touch(); self.key('r')
        self.assertIn('empty', self.rendered().lower())
        self.log.write_text('record\n'); self.key('r'); self.key('/', 'absent')
        self.assertIn('0/1', self.rendered())
        self.assertNotIn('empty log', self.rendered().lower())

    def test_oversize_refuses_and_discards_old_snapshot(self):
        self.key('4')
        with patch('workstation.HISTORY_SCAN_LIMIT', 8):
            self.key('r')
        self.assertEqual(self.model.history(), [])
        self.assertIn('size limit', self.rendered().lower())
        self.assertNotIn('second', self.rendered())

    def test_nonregular_log_is_unavailable(self):
        self.log.unlink(); self.log.mkdir(); self.key('4')
        self.assertIn('not a regular file', self.rendered().lower())
        self.assertEqual(self.model.history(), [])

    def test_symbolic_link_not_followed(self):
        self.log.unlink(); self.log.symlink_to(self.full)
        self.key('4')
        self.assertIn('unavailable', self.rendered().lower())
        self.assertNotIn('gamma', self.rendered())
        self.assertEqual(self.model.history(), [])

    def test_bad_utf8_is_explicit_and_display_only(self):
        self.log.write_bytes(b'first | alpha\xff\n')
        self.key('4')
        self.assertIn('UTF-8', self.rendered())
        self.assertEqual(self.model.history(), ['first | alpha\ufffd'])
        self.assertEqual(self.log.read_bytes(), b'first | alpha\xff\n')
        result = w.legacy_history_evidence(self.log, '1.server')
        self.assertIsNotNone(result['error'])

    def test_row_limit_prevents_pathological_tiny_records(self):
        self.log.write_text('a\nb\nc\n')
        # create=True allows the NO_CHANGE implementation to run the test.
        with patch('workstation.HISTORY_ROW_LIMIT', 2, create=True):
            self.key('4')
        self.assertEqual(self.model.history(), [])
        self.assertIn('row limit', self.rendered().lower())

    def test_wrap_is_linear_in_characters(self):
        line = 'X' * 2000
        with patch('workstation.clean', wraps=w.clean) as cleaned:
            parts = w.wrap_lines([line], 60)
        self.assertEqual(''.join(parts), line)
        self.assertEqual(cleaned.call_count, 1)

    def test_wrapping_reused_on_idle_and_scroll_but_invalidated_on_filter_resize_reload(self):
        self.key('4')
        with patch('workstation.wrap_lines', wraps=w.wrap_lines) as wrap:
            self.rendered(24,80)
            self.rendered(24,80); self.key('down'); self.rendered(24,80)
            self.assertEqual(wrap.call_count, 1)
            self.key('/', 'alpha'); self.rendered(24,80)
            self.assertEqual(wrap.call_count, 2)
            self.rendered(24,120); self.assertEqual(wrap.call_count, 3)
            self.key('r'); self.rendered(24,120)
            self.assertEqual(wrap.call_count, 4)

    def test_history_read_only_preserves_draft_and_records(self):
        path = self.h.input('calculation.com')
        self.model.add_file(str(path))
        before = {p: p.read_bytes() for p in self.h.root.rglob('*') if p.is_file()}
        self.key('4'); self.key('r'); self.key('h'); self.key('/', 'alternate'); self.key('2')
        self.assertEqual(self.model.files, [path])
        self.assertEqual(before, {p:p.read_bytes() for p in self.h.root.rglob('*') if p.is_file()})
        self.assertEqual(self.h.scheduler.calls, [])

    @unittest.skipUnless(os.name == 'posix', 'requires POSIX named pipe')
    def test_fifo_rejected_without_opening_stream(self):
        self.log.unlink()
        os.mkfifo(self.log)
        with patch('workstation.os.open', side_effect=AssertionError('opened FIFO')):
            self.key('4')
        self.assertIn('not a regular file', self.rendered().lower())
        self.assertEqual(self.model.history(), [])

    def test_replaced_during_read_is_not_published_as_current_history(self):
        self.key('4')
        real_fstat = os.fstat
        replacement = self.log.with_name('replacement')
        replacement.write_text('external replacement\n')
        calls = 0
        def replaced(fd):
            nonlocal calls
            result = real_fstat(fd)
            calls += 1
            if calls == 2:
                replacement.replace(self.log)
            return result
        with patch('workstation.os.fstat', side_effect=replaced):
            # Explicitly reload just the history observation, not the journal.
            self.model.reload_history()
        self.assertEqual(self.model.history(), [])
        self.assertIn('changed during read', self.rendered().lower())
        self.assertEqual(self.log.read_text(), 'external replacement\n')

    def test_read_count_per_explicit_action(self):
        with patch('workstation.read_history_lines', wraps=w.read_history_lines) as read:
            self.key('4'); self.rendered(); self.rendered(); self.key('down'); self.rendered()
            self.key('/', 'alpha'); self.rendered()
            self.assertEqual(read.call_count, 1)
            self.key('H'); self.rendered(); self.assertEqual(read.call_count, 2)
            self.key('R'); self.rendered(); self.assertEqual(read.call_count, 3)
            self.key('1'); self.key('4'); self.rendered(); self.assertEqual(read.call_count, 4)

    def test_history_reload_in_manual_pbs_mode_never_queries_scheduler(self):
        def transport(ids):
            self.fail('unexpected scheduler status request')
        self.model = w.Workstation(h, self.h.manager, self.h.presets,
                                   h.SubmitSettings(), self.h.root,
                                   manual_pbs=True, status_transport=transport)
        self.key('4'); self.key('r'); self.key('h'); self.rendered()
        self.assertIn('gamma', self.model.history()[0])
        self.assertEqual(self.h.scheduler.calls, [])


class HistoryTerminalTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'posix', 'requires POSIX pseudo-terminal')
    def test_packaged_history_reload_and_navigation(self):
        import errno
        import importlib.util
        import json
        import select
        import struct
        import subprocess
        import sys
        import time
        if not importlib.util.find_spec('curses'):
            self.skipTest('curses unavailable')
        import fcntl
        import pty
        import termios
        from build_gf import build
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            home = root/'home'; bin_dir = home/'bin'; bin_dir.mkdir(parents=True)
            stub = root/'stub'; stub.mkdir()
            (stub/'python3').symlink_to(sys.executable)
            sentinel = root/'called'
            for cmd in ('qsub','qstat','qdel','g09'):
                path = stub/cmd
                path.write_text('#!/bin/sh\ntouch "$SENTINEL"\nexit 99\n')
                path.chmod(0o700)
            snapshot = root/'snapshot.json'
            snapshot.write_text(json.dumps(dict(timestamp=int(time.time()), pbs_server='fixture',
                                                pbs_version='fixture', Jobs={})))
            executable, _ = build(Path(__file__).resolve().parents[1], root/'dist')
            for height, width in ((18,60),(24,80)):
                with self.subTest(height=height,width=width):
                    log, full = bin_dir/'.wlog', bin_dir/'.wulog'
                    log.write_text('AAAAA11111\n'); full.write_text('ZZZZZZ333333\n')
                    master, slave = pty.openpty()
                    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH',height,width,0,0))
                    env = dict(os.environ, HOME=str(home), TERM='xterm', ESCDELAY='40',
                               PATH=str(stub)+os.pathsep+os.defpath, SENTINEL=str(sentinel))
                    proc = subprocess.Popen([str(executable),'--dashboard',str(snapshot)], stdin=slave,
                                            stdout=slave,stderr=slave,env=env,cwd=root)
                    os.close(slave)
                    pending = b''
                    def expect(text):
                        nonlocal pending
                        needle = text.encode()
                        deadline = time.monotonic()+7
                        while needle not in pending:
                            timeout = max(0,deadline-time.monotonic())
                            if not timeout or not select.select([master],[],[],timeout)[0]:
                                self.fail(f'Terminal did not display {text!r}; tail {pending[-400:]!r}')
                            try: chunk = os.read(master,65536)
                            except OSError as exc:
                                if exc.errno != errno.EIO: raise
                                chunk = b''
                            if not chunk: self.fail(f'Terminal exited before {text!r}')
                            pending += chunk
                        pending = pending[pending.index(needle)+len(needle):]
                    def send(key): os.write(master,key)
                    try:
                        expect('GF / HPC WORKSTATION'); send(b'4'); expect('AAAAA11111')
                        expect('Loaded ')
                        send(b'H'); expect('ZZZZZZ333333')
                        send(b'H'); expect('AAAAA11111')
                        log.write_text('BBBBBB222222\n')
                        send(b'R'); expect('BBBBBB222222')
                        send(b'/'); expect('Filter'); send(b'ABSENT\r'); expect('No matching history rows.')
                        send(b'2'); expect('NEW SUBMISSION'); send(b'Q')
                        self.assertEqual(proc.wait(timeout=7),0)
                    finally:
                        if proc.poll() is None: proc.kill(); proc.wait(timeout=5)
                        os.close(master)
                    self.assertEqual(log.read_text(),'BBBBBB222222\n')
                    self.assertEqual(full.read_text(),'ZZZZZZ333333\n')
            self.assertFalse(sentinel.exists())
            self.assertEqual(sorted(p.name for p in bin_dir.iterdir()), ['.wlog','.wulog'])
