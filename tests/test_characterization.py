"""Offline characterization of the inherited Python port and isolated Bash reference.

These are proposed baseline probes, not evidence that the baseline passed.
No real scheduler or real home-directory files are used.
"""
import contextlib
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import hpc_job_submitter as h


SAMPLE = "%mem=1000MB\n%nprocshared=1\n%chk=old.chk\n#p hf/sto-3g\n\nTitle\n\n0 1\nH 0 0 0\n\n"


class FakeScheduler(h.Scheduler):
    def __init__(self, result=None):
        self.calls = []
        self.result = result if result is not None else h.SubmissionResult(True, "123.server")

    def submit(self, command):
        self.calls.append(list(command))
        return self.result


class Harness:
    def __init__(self, root, result=None):
        self.root = Path(root)
        bin_dir = self.root / "bin"
        self.paths = h.Paths(
            bin_dir=bin_dir,
            script_file=bin_dir / ".rng",
            presets_file=bin_dir / ".presets",
            log_file=bin_dir / ".wlog",
            full_log_file=bin_dir / ".wulog",
        )
        self.paths.ensure_support_files()
        self.scheduler = FakeScheduler(result)
        self.logger = h.JobLogger(self.paths)
        self.presets = h.PresetManager(self.paths)
        self.cli = h.GaussianJobCLI(self.presets, self.logger)
        self.manager = h.GaussianJobManager(
            self.paths, h.PBSScriptManager(self.paths),
            h.GaussianInputCorrector(), self.scheduler, self.logger,
        )

    def input(self, name="sample.com", content=SAMPLE):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    def run(self, files, settings):
        with contextlib.redirect_stdout(io.StringIO()):
            self.manager.process_jobs([str(p) for p in files], settings)


class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.h = Harness(self.temp.name)

    def test_defaults(self):
        s = h.SubmitSettings()
        self.assertEqual((s.queue, s.cores, s.memory_mb, s.walltime),
                         ("pqph", 12, 47988, "119:59:00"))
        self.assertTrue(s.quiet and s.correction_enabled)
        self.assertFalse(s.force_priority)

    def test_decimal_units(self):
        for value, expected in (("16GB", 16000), ("16000MB", 16000),
                                ("8gb", 8000), ("123", 123)):
            with self.subTest(value=value):
                self.assertEqual(h.UnitParser.parse_to_mb(value), expected)
        with self.assertRaises(ValueError):
            h.UnitParser.parse_to_mb("not-memory")

    def test_interspersed_flags_and_preset_overrides(self):
        a = self.h.cli.parse(["sample.com", "-p", "1", "--cores=8", "-m", "16GB",
                              "-w", "72:00:00", "second.com"], h.SubmitSettings())
        self.assertEqual(a.files, ["sample.com", "second.com"])
        self.assertEqual((a.settings.cores, a.settings.memory_mb, a.settings.walltime),
                         (8, 16000, "72:00:00"))
        self.assertEqual(a.settings.preset_loaded, 1)

    def test_preset_roundtrip(self):
        p = h.Preset.from_line("pqph;8;16GB;72:00:00;d01;400GB")
        self.assertEqual(h.Preset.from_line(p.to_line()), p)
        self.assertEqual(self.h.presets.get_preset(1).cores, 12)

    def test_existing_gaussian_directives(self):
        p = self.h.input()
        h.GaussianInputCorrector().correct(p, h.SubmitSettings(cores=8, memory_mb=16000))
        text = p.read_text()
        self.assertIn("%mem=12000MB\n", text)
        self.assertIn("%nprocshared=8\n", text)
        self.assertIn("%chk=sample.chk\n", text)
        self.assertIn("#p hf/sto-3g\n\nTitle\n\n0 1\nH 0 0 0\n\n", text)

    def test_no_correction_byte_preservation(self):
        p = self.h.input()
        before = p.read_bytes()
        h.GaussianInputCorrector().correct(p, h.SubmitSettings(correction_enabled=False))
        self.assertEqual(p.read_bytes(), before)

    def test_pbs_resources_and_public(self):
        manager = h.PBSScriptManager(self.h.paths)
        manager.update(h.SubmitSettings(queue="PUBLIC", cores=8, memory_mb=16000,
                                        maxdisk_mb=400000, gaussian_version="d01",
                                        walltime="72:00:00"))
        text = self.h.paths.script_file.read_text()
        self.assertIn("#PBS -lselect=1:ncpus=8:mem=16000MB:tmpspace=400000MB", text)
        self.assertIn("#PBS -l walltime=72:00:00", text)
        self.assertNotIn("#PBS -q ", text)
        self.assertIn("module load gaussian/g09-d01", text)

    def test_successful_submission_and_dual_log(self):
        self.h.run([self.h.input()], h.SubmitSettings(correction_enabled=False))
        self.assertEqual(len(self.h.scheduler.calls), 1)
        cmd = self.h.scheduler.calls[0]
        self.assertEqual(cmd[0], "qsub")
        self.assertNotIn("-p", cmd)
        self.assertEqual(cmd[cmd.index("-N") + 1], "sample")
        for log in (self.h.paths.log_file, self.h.paths.full_log_file):
            self.assertIn("| 123.server | sample |", log.read_text())
        self.assertEqual(self.h.paths.log_file.read_bytes(), self.h.paths.full_log_file.read_bytes())

    def test_force_priority_and_multiple_inputs(self):
        self.h.run([self.h.input("long_calculation_name.com"), self.h.input("second.com")],
                   h.SubmitSettings(force_priority=True, correction_enabled=False))
        self.assertEqual(len(self.h.scheduler.calls), 2)
        for command in self.h.scheduler.calls:
            self.assertEqual(command[1:3], ["-p", "100"])
        self.assertEqual(self.h.scheduler.calls[0][4], "long_calculatio")

    def test_failed_submission_not_logged_as_success(self):
        self.h.scheduler.result = h.SubmissionResult(False, "rejected")
        self.h.run([self.h.input()], h.SubmitSettings(correction_enabled=False))
        self.assertEqual(len(self.h.scheduler.calls), 1)
        self.assertEqual(self.h.paths.log_file.read_bytes(), b"")
        self.assertEqual(self.h.paths.full_log_file.read_bytes(), b"")

    def test_interactive_refusal_never_calls_scheduler(self):
        with patch("builtins.input", return_value="n"):
            self.h.run([self.h.input()], h.SubmitSettings(quiet=False))
        self.assertEqual(self.h.scheduler.calls, [])

    def test_dry_run_never_calls_scheduler(self):
        self.h.run([self.h.input()], h.SubmitSettings(dry_run=True))
        self.assertEqual(self.h.scheduler.calls, [])
        self.assertEqual(self.h.paths.log_file.read_bytes(), b"")


@unittest.skipUnless(os.name == "posix" and shutil.which("bash") and shutil.which("sed"),
                     "requires POSIX Bash and GNU-compatible sed")
class BashReferenceTests(unittest.TestCase):
    def test_legacy_submission_reaches_only_fake_qsub(self):
        sed = subprocess.run(["sed", "--version"], capture_output=True, text=True, timeout=5)
        if sed.returncode or "GNU" not in sed.stdout:
            self.skipTest("legacy gf needs GNU-compatible sed -i")
        gf = Path(__file__).resolve().parents[1] / "gf"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home, work, stub = root / "home", root / "work", root / "stub"
            for p in (home, work, stub):
                p.mkdir()
            capture = root / "qsub-argv.txt"
            fake = stub / "qsub"
            fake.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$QSUB_CAPTURE\"\nprintf '123.server\\n'\n")
            fake.chmod(0o755)
            env = os.environ.copy()
            env.update(HOME=str(home), QSUB_CAPTURE=str(capture),
                       PATH=str(stub) + os.pathsep + os.defpath)
            # No inherited Bash startup code or exported function can bypass the stub.
            env = {k: v for k, v in env.items()
                   if k not in ("BASH_ENV", "ENV", "SHELLOPTS", "BASHOPTS")
                   and not k.startswith("BASH_FUNC_")}
            (work / "sample.com").write_text(SAMPLE)
            proc = subprocess.run([shutil.which("bash"), str(gf), "-n", "sample.com"],
                                  cwd=work, env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(capture.is_file(), proc.stdout + proc.stderr)
            args = capture.read_text().splitlines()
            self.assertIn("in=sample", args)  # historical, not final input contract
            self.assertIn("123.server", (home / "bin" / ".wlog").read_text())
            self.assertEqual((work / "sample.com").read_text(), SAMPLE)


if __name__ == "__main__":
    unittest.main()
