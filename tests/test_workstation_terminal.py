"""Real packaged TUI transport, using only the standard library and disposable data."""
import errno
import importlib.util
import os
from pathlib import Path
import select
import struct
import subprocess
import tempfile
import time
import unittest

from build_gf import build


@unittest.skipUnless(os.name == 'posix' and importlib.util.find_spec('curses'),
                     'requires POSIX pseudo-terminal and curses')
class TerminalTests(unittest.TestCase):
    def test_packaged_demo_navigation_and_submission(self):
        import curses
        import fcntl
        import pty
        import termios
        try:
            curses.setupterm(term='xterm')
        except curses.error as exc:
            self.skipTest(str(exc))
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            home = root/'home'; home.mkdir()
            stub = root/'stub'; stub.mkdir()
            import sys
            (stub/'python3').symlink_to(sys.executable)
            sentinel = root/'called'
            for cmd in ('qsub','qstat','qdel','g09'):
                path=stub/cmd
                path.write_text('#!/bin/sh\ntouch "$SENTINEL"\nexit 99\n')
                path.chmod(0o700)
            executable,_ = build(Path(__file__).resolve().parents[1],root/'dist')
            for height,width in ((24,80),(32,120)):
                with self.subTest(height=height,width=width):
                    master,slave=pty.openpty()
                    fcntl.ioctl(slave,termios.TIOCSWINSZ,struct.pack('HHHH',height,width,0,0))
                    env=dict(os.environ,HOME=str(home),TERM='xterm',ESCDELAY='40',
                             PATH=str(stub)+os.pathsep+os.defpath,SENTINEL=str(sentinel))
                    process=subprocess.Popen([str(executable),'--dashboard-demo'],stdin=slave,
                                             stdout=slave,stderr=slave,env=env,cwd=root)
                    os.close(slave)
                    pending=b''
                    def expect(text):
                        nonlocal pending
                        needle=text.encode(); deadline=time.monotonic()+7
                        while needle not in pending:
                            timeout=max(0,deadline-time.monotonic())
                            if timeout==0 or not select.select([master],[],[],timeout)[0]:
                                self.fail(f'Terminal did not display {text!r}; tail {pending[-400:]!r}')
                            try: chunk=os.read(master,65536)
                            except OSError as exc:
                                if exc.errno!=errno.EIO: raise
                                chunk=b''
                            if not chunk: self.fail(f'Terminal exited before {text!r}')
                            pending+=chunk
                        pending=pending[pending.index(needle)+len(needle):]
                    def send(key):
                        os.write(master,key)
                    try:
                        expect('GF / HPC WORKSTATION'); expect('OBSERVED: RUN 2'); expect('Selected:')
                        send(b'2'); expect('NEW SUBMISSION')
                        send(b'\r'); expect('SELECT INPUTS'); expect('new_freq.com')
                        send(b'\x1bOB'); time.sleep(.1); send(b' '); time.sleep(.1)
                        send(b'\x1b'); expect('NEW SUBMISSION')
                        send(b'v'); expect('exact prepared batch')
                        send(b'S'); expect('Type SUBMIT'); send(b'SUBMIT\r')
                        expect('bookkeeping completed')
                        send(b'5'); expect('scan_03.com'); send(b'q')
                        self.assertEqual(process.wait(timeout=7),0)
                    finally:
                        if process.poll() is None: process.kill(); process.wait(timeout=5)
                        os.close(master)
            self.assertFalse(sentinel.exists())
            self.assertEqual(list(home.iterdir()),[])
