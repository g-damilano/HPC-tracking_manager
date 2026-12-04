"""Format projections from public PBS evidence; local receipts are synthetic.

These are deliberately small field projections, not complete native captures.
They do not qualify the intended HPC site or authenticate job identity.
"""
import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from submission import AttemptJournal, SubmissionResult, inspect_execution_snapshot


class PublicPBSFormatTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.journal = AttemptJournal(self.root / 'journal')
        self.input = self.root / 'fixture.com'
        self.input.write_bytes(b'synthetic input')
        self.snapshot = self.root / 'snapshot.json'

    def replay(self, snapshot, job_id):
        # Use a synthetic receipt time preceding the public observation. Do not
        # manufacture a real historical submission or guess the source timezone.
        instant = datetime.fromtimestamp(snapshot['timestamp'] - 60, timezone.utc)
        with patch('submission.datetime', wraps=datetime) as clock:
            clock.now.return_value = instant
            self.journal.submit_once(path=self.input, proposed=b'synthetic input',
                                     script='fixture', command=['fake-qsub'],
                                     apply=lambda: None,
                                     submit=lambda _: SubmissionResult(True, job_id),
                                     log=lambda _: None)
        self.snapshot.write_text(json.dumps(snapshot))
        before = {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with patch('submission.subprocess.run', side_effect=AssertionError('scheduler contact')):
            result = inspect_execution_snapshot(self.journal, self.snapshot)
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        self.assertFalse(result['issues'])
        self.assertEqual(len(result['attempts']), 1)
        return result['attempts'][0]

    def test_documented_json_envelope_and_queued_state(self):
        # OpenPBS qstat(1B), -F json example; server and job key renamed.
        # https://github.com/openpbs/openpbs/blob/master/doc/man1/qstat.1B
        row = self.replay(dict(timestamp=1479277336, pbs_version='14.1',
                               pbs_server='fixture', Jobs={'1.fixture': {'job_state': 'Q'}}),
                          '1.fixture')
        self.assertEqual(row['execution_state'], 'queued')
        self.assertEqual(row['submission_state'], 'accepted')
        self.assertEqual(row['correlation'], 'exact_job_id_only')

    def test_reported_finished_snapshot_and_textual_creation_time(self):
        # OpenPBS issue #2541 (reported qstat -fx -F json, PBS 19.1.1).
        # https://github.com/openpbs/openpbs/issues/2541
        # Only relevant public fields retained; server and key renamed. The
        # public report is not proof that this synthetic receipt is that job.
        row = self.replay(dict(timestamp=1656687200, pbs_version='19.1.1',
                               pbs_server='fixture', Jobs={'4.fixture': {
                                   'job_state': 'F', 'substate': 92, 'Exit_status': 0,
                                   'ctime': 'Fri Jul  1 14:42:57 2022',
                               }}), '4.fixture')
        self.assertEqual(row['execution_state'], 'finished_zero_exit')
        self.assertEqual(row['exit_status'], 0)
        self.assertEqual(row['correlation'], 'exact_job_id_only')

    def test_moved_job_preserves_exact_original_job_identifier(self):
        # qstat(1B) describes jobs moving between servers; this is a synthetic
        # instance of that documented condition, not a captured scheduler row.
        row = self.replay(dict(timestamp=1656687200, pbs_version='fixture',
                               pbs_server='destination', Jobs={'7.origin': {
                                   'job_state': 'M', 'server': 'destination',
                               }}), '7.origin')
        self.assertEqual(row['execution_state'], 'moved')
        self.assertEqual(row['correlation'], 'exact_job_id_only')
