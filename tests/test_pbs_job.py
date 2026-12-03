"""Offline PBS planning and batch replay; no actual scheduler or Gaussian."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from pbs_job import prepare_job, render_resources


LEGACY = '''#!/bin/sh
#PBS -l walltime=119:59:00
#PBS -lselect=1:ncpus=12:mem=48000MB:tmpspace=400gb
#PBS -j oe
#PBS -q pqph
#PBS -m ae
module load gaussian/g09-d01
   test -r $PBS_O_WORKDIR/${in%.com}.chk
   if [ $? -eq 0 ]
   then
     echo "located $PBS_O_WORKDIR/${in%.com}.chk"
     cp $PBS_O_WORKDIR/${in%.com}.chk $TMPDIR/.
   else
     echo "no checkpoint file $PBS_O_WORKDIR/${in%.com}.chk"
   fi
  g09 $PBS_O_WORKDIR/${in}
  cp $TMPDIR/${in%.com}.chk /$PBS_O_WORKDIR/.
  cp $TMPDIR/${in%.com}.wfx /$PBS_O_WORKDIR/.
'''
SETTINGS = dict(cores=8, memory_mb=16000, walltime='72:00:00', queue='pqph',
                maxdisk_mb=400000, gaussian_version='d01')


class PBSJobTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = self.root / "jobs and 'notes'"
        self.work.mkdir()
        self.path = self.work / 'sample, 1.COM'
        self.path.write_text('synthetic input\n')
        self.scratch = self.root / 'scratch'
        self.scratch.mkdir()

    def plan(self, template=LEGACY, path=None, **changes):
        settings = dict(SETTINGS, force_priority=False)
        settings.update(changes)
        return prepare_job(template, LEGACY, path or self.path,
                           submission_dir=self.root, **settings)

    def test_resource_header_and_site_options(self):
        template = LEGACY.replace('tmpspace=400gb', 'tmpspace=400gb:ngpus=2').replace(
            '#PBS -j oe', '#PBS -j oe\n#PBS -A test_account')
        script = self.plan(template, queue='PUBLIC', gaussian_version='e01').script
        self.assertIn('#PBS -lselect=1:ncpus=8:mem=16000MB:ngpus=2:tmpspace=400000MB', script)
        self.assertIn('#PBS -l walltime=72:00:00', script)
        self.assertNotIn('#PBS -q ', script)
        self.assertIn('#PBS -A test_account', script)
        self.assertIn('module load gaussian/g09-e01 || exit 1', script)

    def test_missing_directives_inserted_before_executable_body(self):
        text = '#!/bin/sh\n# site comment\necho body\n'
        script = render_resources(text, **dict(SETTINGS, gaussian_version=None))
        for directive in ('#PBS -lselect=', '#PBS -l walltime=', '#PBS -q '):
            self.assertLess(script.index(directive), script.index('echo body'))

    def test_unsupported_or_conflicting_resources_are_not_silently_replaced(self):
        cases = (LEGACY.replace('select=1:', 'select=2:'),
                 LEGACY.replace('select=1:', 'select=1:ncpus=4:'),
                 LEGACY.replace('#PBS -q pqph', '#PBS -q pqph\n#PBS -q other'),
                 LEGACY + '#PBS -q too_late\n',
                 LEGACY.replace('select=1:ncpus=12:mem=48000MB:tmpspace=400gb', 'nodes=1:ppn=12'))
        for template in cases:
            with self.subTest(template=template), self.assertRaises(ValueError):
                self.plan(template)

    def test_custom_template_retains_body_and_legacy_argument(self):
        custom = LEGACY + 'echo custom-site-hook\n'
        simple = self.root / 'simple.com'
        simple.touch()
        plan = self.plan(custom, simple)
        self.assertIn('echo custom-site-hook', plan.script)
        self.assertIn('in=simple', plan.command('job.pbs'))
        with self.assertRaisesRegex(ValueError, 'Custom PBS template'):
            self.plan(custom)

    def test_no_side_effects_during_planning_and_staging_cleanup(self):
        before = self.path.read_bytes()
        plan = self.plan(force_priority=True)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.assertEqual(plan.command('preview')[:3], ['qsub', '-p', '100'])
        self.assertNotIn('-v', plan.command('preview'))
        with plan.staged_command() as first, plan.staged_command() as second:
            a, b = Path(first[-1]), Path(second[-1])
            self.assertNotEqual(a, b)
            self.assertEqual(a.read_text(), plan.script)
            self.assertEqual(b.read_text(), plan.script)
            self.assertEqual(a.stat().st_mode & 0o777, 0o700)
        self.assertFalse(a.exists())
        self.assertFalse(b.exists())
        with self.assertRaises(RuntimeError):
            with plan.staged_command() as command:
                script = Path(command[-1])
                raise RuntimeError('simulated scheduler exception')
        self.assertFalse(script.exists())

    @unittest.skipUnless(os.name == 'posix' and shutil.which('sh'), 'requires POSIX shell')
    def test_stock_runner_replays_exact_filename_and_checkpoint_copy(self):
        result, observed = self.run_fake(gaussian_status=0, module_status=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(observed.read_text().splitlines(), [str(self.path), str(self.work), 'old checkpoint'])
        self.assertEqual(self.path.with_suffix('.chk').read_text(), 'new checkpoint')
        self.assertEqual(self.path.with_suffix('.wfx').read_text(), 'wavefunction')

    @unittest.skipUnless(os.name == 'posix' and shutil.which('sh'), 'requires POSIX shell')
    def test_gaussian_failure_not_masked_by_artifact_copy(self):
        result, observed = self.run_fake(gaussian_status=17, module_status=0)
        self.assertEqual(result.returncode, 17)
        self.assertTrue(observed.exists())
        self.assertEqual(self.path.with_suffix('.chk').read_text(), 'new checkpoint')

    @unittest.skipUnless(os.name == 'posix' and shutil.which('sh'), 'requires POSIX shell')
    def test_module_failure_prevents_gaussian_execution(self):
        result, observed = self.run_fake(gaussian_status=0, module_status=3)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(observed.exists())
        self.assertEqual(self.path.with_suffix('.chk').read_text(), 'old checkpoint')

    def run_fake(self, gaussian_status, module_status):
        self.path.with_suffix('.chk').write_text('old checkpoint')
        stub = self.root / 'stub'
        stub.mkdir()
        observed = self.root / 'observed.txt'
        commands = {
            'module': '#!/bin/sh\nexit "$MODULE_STATUS"\n',
            'g09': '''#!/bin/sh
printf '%s\\n%s\\n' "$1" "$PWD" > "$OBSERVED"
cat "$TMPDIR/${STEM}.chk" >> "$OBSERVED"
printf 'new checkpoint' > "$TMPDIR/${STEM}.chk"
printf 'wavefunction' > "$TMPDIR/${STEM}.wfx"
exit "$GAUSSIAN_STATUS"
''',
        }
        for name, content in commands.items():
            file = stub / name
            file.write_text(content)
            file.chmod(0o700)
        env = dict(os.environ, PATH=str(stub) + os.pathsep + os.defpath,
                   TMPDIR=str(self.scratch), PBS_O_WORKDIR=str(self.root),
                   OBSERVED=str(observed), STEM=self.path.stem,
                   GAUSSIAN_STATUS=str(gaussian_status), MODULE_STATUS=str(module_status))
        with self.plan().staged_command() as command:
            result = subprocess.run([shutil.which('sh'), command[-1]], cwd=self.root,
                                    env=env, capture_output=True, text=True, timeout=10)
        return result, observed


if __name__ == '__main__':
    unittest.main()
