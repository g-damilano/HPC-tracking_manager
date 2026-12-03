"""Real packaged CLI replay with isolated HOME, fake qsub, module and Gaussian."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from build_gf import COMMAND, MODULES, archive_bytes, build, remove
from test_characterization import SAMPLE


SOURCE = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == 'posix' and shutil.which('sh'), 'requires POSIX shell')
class BuildTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / 'home'
        self.bin = self.home / 'bin'
        self.work = self.root / 'work with spaces'
        self.scratch = self.root / 'scratch'
        self.stub = self.root / 'stub'
        for directory in (self.bin, self.work, self.scratch, self.stub):
            directory.mkdir(parents=True)
        (self.stub / 'python3').symlink_to(sys.executable)
        self.capture = self.root / 'captured.pbs'
        self.sentinel = self.root / 'scheduler-called'
        self.job = self.work / 'sample.com'
        self.job.write_text(SAMPLE)
        self.fake('qsub', '''#!/bin/sh
touch "$SENTINEL"
for last do :; done
cp "$last" "$CAPTURE" || exit 1
printf '%s\\n' '123.server'
''')
        self.fake('module', '#!/bin/sh\nexit 0\n')
        self.fake('g09', '''#!/bin/sh
[ -f "$1" ] || exit 42
printf 'new checkpoint' > "$TMPDIR/sample.chk"
printf 'wavefunction' > "$TMPDIR/sample.wfx"
''')
        self.env = dict(os.environ, HOME=str(self.home),
                        PATH=str(self.stub) + os.pathsep + os.defpath,
                        TMPDIR=str(self.scratch), PBS_O_WORKDIR=str(self.work),
                        CAPTURE=str(self.capture), SENTINEL=str(self.sentinel))

    def fake(self, name, content):
        path = self.stub / name
        path.write_text(content)
        path.chmod(0o700)

    def run_cli(self, *args):
        return subprocess.run([str(self.bin / COMMAND), *args], cwd=self.work,
                              env=self.env, capture_output=True, text=True, timeout=10)

    def test_archive_is_deterministic_and_contains_exact_runtime_sources_only(self):
        first = archive_bytes(SOURCE)
        second = archive_bytes(SOURCE)
        self.assertEqual(first, second)
        target, digest = build(SOURCE, self.bin)
        self.assertEqual(target.read_bytes(), first)
        self.assertEqual(digest, hashlib.sha256(first).hexdigest())
        self.assertEqual(target.stat().st_mode & 0o777, 0o755)
        with zipfile.ZipFile(target) as archive:
            self.assertEqual(set(archive.namelist()), set(MODULES) | {'__main__.py', 'gf-manifest.json'})
            manifest = json.loads(archive.read('gf-manifest.json'))
            for name in MODULES:
                content = archive.read(name)
                self.assertEqual(content, (SOURCE / name).read_bytes())
                self.assertEqual(manifest['files'][name], hashlib.sha256(content).hexdigest())

    def test_existing_target_and_symlink_are_never_overwritten(self):
        path = self.bin / COMMAND
        path.write_bytes(b'existing command')
        with self.assertRaises(FileExistsError):
            build(SOURCE, self.bin)
        self.assertEqual(path.read_bytes(), b'existing command')
        path.unlink()
        path.symlink_to(self.bin / 'missing-target')
        with self.assertRaises(FileExistsError):
            build(SOURCE, self.bin)
        self.assertTrue(path.is_symlink())
        self.assertFalse(list(self.bin.glob('.gf-build-*')))

    def test_rollback_requires_exact_digest_and_preserves_legacy_and_configuration(self):
        protected = {'gf': b'legacy bash', '.rng': b'custom site script',
                     '.presets': b'custom presets', '.wlog': b'legacy log', '.wulog': b'full log'}
        for name, content in protected.items():
            (self.bin / name).write_bytes(content)
        target, digest = build(SOURCE, self.bin)
        with self.assertRaises(ValueError):
            remove(self.bin, '0' * 64)
        self.assertTrue(target.exists())
        self.assertEqual(remove(self.bin, digest), target)
        self.assertFalse(target.exists())
        self.assertEqual({p.name: p.read_bytes() for p in self.bin.iterdir()}, protected)

    def test_invalid_source_fails_before_publication(self):
        source = self.root / 'bad-source'
        source.mkdir()
        for name in MODULES:
            shutil.copyfile(SOURCE / name, source / name)
        (source / 'submission.py').write_text('def invalid(:\n')
        with self.assertRaises(SyntaxError):
            build(source, self.bin)
        self.assertEqual(list(self.bin.iterdir()), [])

    def test_packaged_help_and_preview_leave_user_state_untouched(self):
        build(SOURCE, self.bin)
        before = self.job.read_bytes()
        help_result = self.run_cli('--help')
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn('gaussian function', help_result.stdout)
        preview = self.run_cli('-r', '-p1', 'sample.com')
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn('Proposed PBS script (not written)', preview.stdout)
        self.assertEqual(self.job.read_bytes(), before)
        self.assertEqual([p.name for p in self.bin.iterdir()], [COMMAND])
        self.assertFalse(self.sentinel.exists())

    def test_real_packaged_cli_fake_scheduler_and_batch_runner(self):
        build(SOURCE, self.bin)
        result = self.run_cli('sample.com', '-c8', '-m16GB')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('123.server', result.stdout)
        self.assertTrue(self.sentinel.exists())
        self.assertIn('%mem=12000MB', self.job.read_text())
        self.assertIn('%nprocshared=8', self.job.read_text())
        self.assertIn('%chk=sample.chk', self.job.read_text())
        self.assertIn('ncpus=8:mem=16000MB', self.capture.read_text())
        log = (self.bin / '.wlog').read_text()
        self.assertIn(f'| 123.server | sample | {self.work}', log)
        self.assertEqual(log, (self.bin / '.wulog').read_text())
        attempts = self.bin / '.gf-receipts' / 'attempts'
        records = [json.loads(p.read_text()) for p in attempts.glob('*.json')]
        self.assertEqual(len(records), 1)
        self.assertEqual((records[0]['state'], records[0]['history']), ('accepted', 'complete'))
        self.assertEqual(list((self.bin / '.gf-receipts' / 'pending').iterdir()), [])
        self.assertEqual(records[0]['script_sha256'], hashlib.sha256(self.capture.read_bytes()).hexdigest())
        self.assertEqual(records[0]['input_sha256'], hashlib.sha256(self.job.read_bytes()).hexdigest())
        batch = subprocess.run([shutil.which('sh'), str(self.capture)], cwd=self.work,
                               env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(batch.returncode, 0, batch.stderr)
        self.assertEqual((self.work / 'sample.chk').read_text(), 'new checkpoint')
        self.assertEqual((self.work / 'sample.wfx').read_text(), 'wavefunction')

    def test_packaged_ambiguous_submission_stops_and_blocks_retry(self):
        build(SOURCE, self.bin)
        self.fake('qsub', '#!/bin/sh\nprintf "call\\n" >> "$SENTINEL"\nexit 1\n')
        first = self.run_cli('sample.com')
        self.assertEqual(first.returncode, 2, first.stderr)
        second = self.run_cli('sample.com')
        self.assertEqual(second.returncode, 2, second.stderr)
        self.assertIn('Unresolved submission', second.stderr)
        self.assertEqual(self.sentinel.read_text(), 'call\n')
        self.assertEqual((self.bin / '.wlog').read_bytes(), b'')


if __name__ == '__main__':
    unittest.main()
