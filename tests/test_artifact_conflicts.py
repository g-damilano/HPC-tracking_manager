"""Stock PBS runner must not replace newer work-directory artifacts with stale scratch data."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

import hpc_job_submitter as h
from pbs_job import prepare_job


@unittest.skipUnless(os.name == 'posix' and shutil.which('sh'), 'requires POSIX shell')
class ArtifactConflictTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.work = self.root / 'work'
        self.scratch = self.root / 'scratch'
        self.stub = self.root / 'stub'
        for path in (self.work, self.scratch, self.stub):
            path.mkdir()
        self.input = self.work / 'sample.com'
        self.input.write_text('#p hf/sto-3g\n\nTitle\n\n0 1\nH 0 0 0\n\n')
        self.chk = self.work / 'sample.chk'
        self.chk.write_bytes(b'original checkpoint')
        self.fake('module', '#!/bin/sh\nexit 0\n')
        self.fake('g09', '''#!/bin/sh
case "$MODE" in
    work) printf 'new work checkpoint' > sample.chk ;;
    both)
        printf 'new work checkpoint' > sample.chk
        printf 'new scratch checkpoint' > "$TMPDIR/sample.chk" ;;
    same)
        printf 'new shared checkpoint' > sample.chk
        printf 'new shared checkpoint' > "$TMPDIR/sample.chk" ;;
    scratch) printf 'new scratch checkpoint' > "$TMPDIR/sample.chk" ;;
    none) : ;;
esac
exit 0
''')

    def fake(self, name, content):
        path = self.stub / name
        path.write_text(content)
        path.chmod(0o700)

    def run_job(self, mode):
        plan = prepare_job(h.DEFAULT_SCRIPT_TEMPLATE, h.DEFAULT_SCRIPT_TEMPLATE, self.input,
                           cores=8, memory_mb=16000, walltime='72:00:00', queue='pqph',
                           maxdisk_mb=None, gaussian_version='d01', force_priority=False)
        env = dict(os.environ, PATH=str(self.stub) + os.pathsep + os.defpath,
                   TMPDIR=str(self.scratch), PBS_O_WORKDIR=str(self.work), MODE=mode)
        with plan.staged_command() as command:
            return subprocess.run([shutil.which('sh'), command[-1]], cwd=self.work,
                                  env=env, text=True, capture_output=True, timeout=10)

    def test_unchanged_restored_scratch_must_not_overwrite_workdir_output(self):
        result = self.run_job('work')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.chk.read_bytes(), b'new work checkpoint')
        self.assertEqual(list(self.work.glob('.gf-recovery.*')), [])

    def test_conflicting_changes_preserve_both_and_return_failure(self):
        result = self.run_job('both')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.chk.read_bytes(), b'new work checkpoint')
        files = list(self.work.glob('.gf-recovery.*/sample.chk'))
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].read_bytes(), b'new scratch checkpoint')
        self.assertIn(str(files[0]), result.stderr)

    def test_unchanged_preexisting_scratch_wavefunction_not_admitted(self):
        (self.scratch / 'sample.wfx').write_bytes(b'old unrelated wavefunction')
        result = self.run_job('none')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.work / 'sample.wfx').exists())
        self.assertEqual(self.chk.read_bytes(), b'original checkpoint')

    def test_identical_changed_outputs_are_not_a_conflict(self):
        result = self.run_job('same')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.chk.read_bytes(), b'new shared checkpoint')
        self.assertEqual(list(self.work.glob('.gf-recovery.*')), [])

    def test_only_scratch_changed_is_copied_back(self):
        result = self.run_job('scratch')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.chk.read_bytes(), b'new scratch checkpoint')


    def test_existing_artifact_symlink_is_rejected_before_execution(self):
        target = self.work / 'protected.chk'
        target.write_bytes(b'protected bytes')
        self.chk.unlink()
        self.chk.symlink_to(target)
        result = self.run_job('work')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Unsupported artifact symlink', result.stderr)
        self.assertTrue(self.chk.is_symlink())
        self.assertEqual(target.read_bytes(), b'protected bytes')

    def test_failed_staging_copy_does_not_truncate_previous_checkpoint(self):
        import shlex
        cp = shutil.which('cp')
        self.assertIsNotNone(cp)
        self.fake('cp', '#!/bin/sh\ncase "$*" in *.gf-recovery.*) exit 5;; esac\n'
                  'exec ' + shlex.quote(cp) + ' "$@"\n')
        result = self.run_job('scratch')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Artifact copy failed', result.stderr)
        self.assertEqual(self.chk.read_bytes(), b'original checkpoint')
        self.assertEqual((self.scratch / 'sample.chk').read_bytes(), b'new scratch checkpoint')


if __name__ == '__main__':
    unittest.main()
