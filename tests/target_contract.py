"""Proposed target contracts; run explicitly, separate from baseline tests.

These probes are expected to expose shortcomings in the inherited port.
Do not mark them expectedFailure or weaken them to obtain green results.
Review the proposed contracts against real requirements before promotion.
"""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import hpc_job_submitter as h
from test_characterization import Harness


class TargetContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.h = Harness(self.temp.name)

    def test_dry_run_does_not_mutate_input_or_template(self):
        path = self.h.input()
        before = (path.read_bytes(), self.h.paths.script_file.read_bytes())
        self.h.run([path], h.SubmitSettings(cores=8, memory_mb=16000, dry_run=True))
        self.assertEqual(self.h.scheduler.calls, [])
        self.assertEqual((path.read_bytes(), self.h.paths.script_file.read_bytes()), before)

    def test_refusal_does_not_mutate_input_or_template(self):
        path = self.h.input()
        before = (path.read_bytes(), self.h.paths.script_file.read_bytes())
        with patch("builtins.input", return_value="n"):
            self.h.run([path], h.SubmitSettings(cores=8, memory_mb=16000, quiet=False))
        self.assertEqual(self.h.scheduler.calls, [])
        self.assertEqual((path.read_bytes(), self.h.paths.script_file.read_bytes()), before)

    def test_maxdisk_not_appended_after_scientific_input(self):
        path = self.h.input()
        h.GaussianInputCorrector().correct(path, h.SubmitSettings(maxdisk_mb=400000))
        text = path.read_text()
        self.assertTrue(text.endswith("H 0 0 0\n\n"))
        self.assertNotIn("\nmaxdisk=", text.lower())

    def test_grouped_short_boolean_flags(self):
        parsed = self.h.cli.parse(["-nf", "sample.com"], h.SubmitSettings())
        self.assertFalse(parsed.settings.correction_enabled)
        self.assertTrue(parsed.settings.force_priority)

    @unittest.skipUnless(os.name == "posix", "isolated HOME process check needs POSIX")
    def test_help_does_not_initialize_support_files(self):
        script = Path(h.__file__).resolve()
        fresh = Path(self.temp.name) / "fresh-home"
        fresh.mkdir()
        env = dict(os.environ, HOME=str(fresh))
        proc = subprocess.run([sys.executable, str(script), "--help"],
                              cwd=fresh, env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(list(fresh.iterdir()), [])

    def test_dry_run_not_log(self):
        self.h.run([self.h.input()], h.SubmitSettings(dry_run=True))
        self.assertEqual(self.h.paths.log_file.read_bytes(), b"")
        self.assertEqual(self.h.paths.full_log_file.read_bytes(), b"")


if __name__ == "__main__":
    unittest.main()
