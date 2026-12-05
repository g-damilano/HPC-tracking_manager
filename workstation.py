"""Persistent terminal workstation over the existing Gaussian/PBS engine.

Only explicit, reviewed submissions or manual opt-in status refreshes call
the scheduler. Controller and display model are testable
without a terminal; curses is loaded only by the interactive entry point.
"""
from __future__ import annotations

import contextlib
import difflib
import io
import json
import os
import re
import shlex
import stat
import sys
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from submission import (SubmissionResult, UNCERTAIN, inspect_execution_snapshot,
                        inspect_scheduler_status)


TABS = ('Jobs', 'New job', 'Presets', 'History', 'Recovery')
FIELDS = ('Files', 'Preset', 'Queue', 'Cores', 'Memory', 'Walltime',
          'Gaussian version', 'Max disk', 'Auto-correct', 'Priority', 'Review')
PRESET_FIELDS = ('Queue', 'Cores', 'Memory', 'Walltime', 'Gaussian version', 'Max disk')
ANSI = re.compile(r'\x1b\[[0-9;]*m')
JOB_VIEWS = ('All', 'Active', 'Finished', 'Unresolved', 'Review')
ACTIVE_STATES = frozenset(('running', 'array_running', 'queued', 'held', 'waiting', 'suspended', 'exiting', 'transit'))
FINISHED_STATES = frozenset(('finished_zero_exit', 'finished_nonzero_exit', 'finished_unknown', 'finished_or_deleted'))


def job_group(row):
    state = row.get('execution_state', 'unknown')
    return 'Active' if state in ACTIVE_STATES else 'Finished' if state in FINISHED_STATES else 'Unresolved'


def age_label(seconds):
    seconds = abs(int(seconds))
    for unit, scale in (('d', 86400), ('h', 3600), ('m', 60)):
        if seconds >= scale:
            return f'{seconds // scale}{unit}'
    return f'{seconds}s'


def snapshot_label(observed):
    delta = datetime.now(timezone.utc).timestamp() - observed['timestamp']
    age = ('clock ahead ' if delta < 0 else 'age ') + age_label(delta)
    instant = datetime.fromtimestamp(observed['timestamp'], timezone.utc).strftime('%Y-%m-%d %H:%M:%SZ')
    if observed.get('source') == 'qstat':
        kind = 'PBS retained' if 'retained' in observed else 'PBS result'
        scope = (f'{observed["retained"]} retained' if 'retained' in observed else
                 f'{observed["requested"]}/{observed["eligible"]} IDs')
        return f'{kind} | {age} | {scope} | {instant} | {observed["pbs_server"]}'
    return f'Snapshot not live | {age} | {instant} | {observed["pbs_server"]}'


def resource_summary(row):
    fields = row.get('scheduler_fields', {})
    requested, used = fields.get('requested', {}), fields.get('used', {})
    return (f'Queue {fields.get("queue", "-")} | CPU req {requested.get("ncpus", "-")} | '
            f'Mem req {requested.get("mem", "-")} | Wall used {used.get("walltime", "-")}')


def clean(value):
    """Never render terminal escape/control characters from paths or receipts."""
    return ''.join(c if c.isprintable() else '?' for c in ANSI.sub('', str(value)))


def clip(value, width):
    value = clean(value)
    return value if len(value) <= width else value[:max(0, width-1)] + '~'


def execution_label(row):
    if row.get('execution_state', 'unknown') != 'unknown':
        return row['execution_state'].replace('_', ' ')
    if row.get('submission_state') == 'accepted':
        return 'not observed'
    return row.get('submission_state', 'unknown')


HISTORY_SCAN_LIMIT = 16 * 1024 * 1024
HISTORY_DISPLAY_LIMIT = 4
HISTORY_ROW_LIMIT = 100_000


def recovery_reason(row):
    """Local review reason, not an inferred scheduler state."""
    state, history = row.get('submission_state'), row.get('history')
    if state == 'pending':
        return 'Active or interrupted'
    if state == 'uncertain':
        return 'Acceptance unknown'
    if state == 'unknown':
        return 'Conflicting evidence'
    if state == 'accepted' and history in ('pending', 'incomplete'):
        return 'History incomplete'
    if row.get('guard'):
        return 'Guard remains'
    return 'Evidence needs review'


def read_history_lines(path, *, replace_invalid=False):
    """One bounded, stable, read-only legacy log observation.

    Refuse nonregular files and final-component links. Check the opened file
    and pathname identity before/after reading; this is not a filesystem lock.
    """
    path = Path(path)
    def identity(info):
        return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    initial = path.lstat()
    if not stat.S_ISREG(initial.st_mode):
        raise ValueError('not a regular file; symbolic links are not followed')
    flags = os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, 'rb') as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError('not a regular file')
        if identity(initial) != identity(before):
            raise ValueError('history changed before read; reload')
        if before.st_size > HISTORY_SCAN_LIMIT:
            raise ValueError('history exceeds size limit; inspect separately')
        raw = handle.read(HISTORY_SCAN_LIMIT + 1)
        if len(raw) > HISTORY_SCAN_LIMIT:
            raise ValueError('history exceeds size limit; inspect separately')
        after = os.fstat(handle.fileno())
    current = path.lstat()
    if (not stat.S_ISREG(current.st_mode) or identity(before) != identity(after)
            or identity(after) != identity(current)):
        raise ValueError('history changed during read; reload')
    warning = None
    try:
        text = raw.decode('utf-8')
    except UnicodeError:
        if not replace_invalid:
            raise
        text = raw.decode('utf-8', errors='replace')
        warning = 'Invalid UTF-8 replaced for display only.'
    # Bound the number of Python objects before allocating splitlines(). Match
    # str.splitlines separators, including CRLF as one boundary.
    for count, _ in enumerate(re.finditer(r'\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]', text), 1):
        if count > HISTORY_ROW_LIMIT:
            raise ValueError('history exceeds row limit; inspect separately')
    lines = text.splitlines()
    if len(lines) > HISTORY_ROW_LIMIT:
        raise ValueError('history exceeds row limit; inspect separately')
    return lines, warning


def legacy_history_evidence(path, job_id):
    """Bounded read of exact-ID candidates, not unique attempt identification.

    Legacy timestamps have no year and IDs can be reused. A candidate is not
    authority to repair a log, release a guard or infer a scheduler outcome.
    """
    try:
        lines, _ = read_history_lines(path)
        count, malformed, matches = 0, 0, []
        for line in lines:
            if not line.strip():
                continue
            fields = line.split(' | ')
            if len(fields) != 4 or not re.fullmatch(r'[0-9]{2}/[0-9]{2} - [0-9]{2}:[0-9]{2}', fields[0]):
                malformed += 1
                continue
            if fields[1] == job_id:
                count += 1
                if len(matches) < HISTORY_DISPLAY_LIMIT:
                    matches.append(line)
        return dict(count=count, malformed=malformed, matches=matches, error=None)
    except (OSError, ValueError, UnicodeError) as exc:
        return dict(count=None, malformed=None, matches=[], error=str(exc))


def recovery_guidance(row, paths, *, duplicate_id=False):
    """Give next actions without mutating either history or attempt custody."""
    state, job_id = row['submission_state'], row.get('job_id')
    lines = [f'RECOVERY: {recovery_reason(row)}']
    if state == 'accepted':
        lines.append(f'Job {job_id} was accepted; do not submit again.')
        lines.append('Ask the operator to verify this job in site accounting and reconcile history.')
    elif state == 'pending':
        lines.append('The attempt may still be active; interruption is not established.')
        lines.append('Do not retry. Confirm the original process and scheduler accounting with the operator.')
    elif state == 'rejected':
        lines.append('Local evidence reports nonacceptance; a remaining guard still needs review.')
        lines.append('Do not retry until the operator has checked the guard and original attempt.')
    else:
        lines.append('Do not retry. Ask the operator to establish acceptance from site accounting.')
    lines.append('Keep the guard and receipts intact; this view cannot reconcile or release them.')
    if state != 'accepted' or not job_id:
        lines.append('No confirmed job ID; history correlation unavailable.')
    elif duplicate_id:
        lines.append('Multiple local receipts share this job ID; history identity is ambiguous.')
    else:
        lines += ['', 'LEGACY HISTORY CHECK (exact job ID only; not proof of identity)']
        results = []
        for label, path in (('.wlog', paths.log_file), ('.wulog', paths.full_log_file)):
            result = legacy_history_evidence(path, job_id)
            results.append(result)
            if result['error'] is not None:
                lines.append(f'{label}: unavailable ({result["error"]})')
                continue
            count = result['count']
            lines.append(f'{label}: {count} exact-ID candidate' + ('s' if count != 1 else '') +
                         f'; {result["malformed"]} malformed row(s)')
            lines.extend('  ' + match for match in result['matches'])
            if count > len(result['matches']):
                lines.append(f'  {count-len(result["matches"])} additional candidate(s) not displayed')
        a, b = results
        if any(r['count'] is not None and r['count'] > 1 for r in results):
            lines.append('Multiple candidates: inspect job identity before any repair.')
        elif a['count'] == b['count'] == 1 and a['matches'] == b['matches']:
            lines.append('Same candidate row in both logs; not proof of identity or guard clearance.')
        else:
            lines.append('History is missing, divergent or unavailable; do not infer rejection.')
    lines += [f'Guard: {row.get("guard") or "not observed"}',
              f'Receipt: {row.get("receipt") or "not observed"}', '']
    return lines


class Workstation:
    def __init__(self, engine, manager, presets, settings, directory, snapshot=None, demo=False,
                 *, manual_pbs=False, status_transport=None):
        if demo and manual_pbs:
            raise ValueError('Simulation cannot enable native PBS queries')
        self.manual_pbs = manual_pbs
        self.status_transport = status_transport
        self.engine, self.manager, self.presets = engine, manager, presets
        self.settings = settings.with_updates(quiet=True, dry_run=False, show_summary=False)
        self.directory = Path(directory).absolute()
        self.snapshot = Path(snapshot) if snapshot else None
        self.demo = demo
        self.demo_root = self.directory.resolve() if demo else None
        self.view_width = 100
        self.view_height = 24
        self.page, self.cursor, self.scroll = 'Jobs', 0, 0
        self.query, self.notice = '', 'Ready. Select a job or press N to prepare a submission.'
        self.files, self.batch, self.detail, self.last_result = [], None, [], []
        self.rows, self.issues, self.observed = [], [], None
        self.history_full = False
        self._clear_history()
        self.job_view = 'All'
        self._saved_views = {}
        self._detail_attempt, self._detail_origin = None, 'Jobs'
        self.file_query, self.selected_only, self._file_rows = '', False, []
        self._other_file_query = ''
        self.preset_library, self.preset_edit, self.preset_number = None, None, None
        self._preset_origin = 'Jobs'
        self.refresh()

    def can_query(self):
        return self.manual_pbs and not self.demo and not self.snapshot and self.page == 'Jobs'

    def refresh(self, *, query=False, one=False):
        """Reload evidence; a PBS call requires an explicit Jobs-page action."""
        selected = self.selected_job()
        selected_id = selected.get('attempt_id') if selected else None
        query = query and self.can_query()
        requested = ([selected_id] if selected_id else []) if one else (
            None if self.job_view == 'All' and not self.query else
            [row['attempt_id'] for row in self.visible_jobs()])
        previous_observed = self.observed
        self.observed = None
        failure = None
        try:
            if query:
                try:
                    report = inspect_scheduler_status(self.manager.journal, requested,
                                                      transport=self.status_transport)
                    self.observed = report['snapshot']
                except (ValueError, OSError, KeyboardInterrupt) as exc:
                    detail = 'interrupted' if isinstance(exc, KeyboardInterrupt) else str(exc)
                    failure = f'PBS query unavailable: {detail}. Try P or narrow search.'
                    report = self.manager.journal.inspect()
                    report['issues'].append(failure)
            elif self.snapshot:
                try:
                    report = inspect_execution_snapshot(self.manager.journal, self.snapshot)
                    self.observed = report['snapshot']
                except (ValueError, OSError) as exc:
                    failure = f'Snapshot unavailable: {exc}'
                    report = self.manager.journal.inspect()
                    report['issues'].append(failure)
            else:
                report = self.manager.journal.inspect()
                # Keep the original timestamp on unchanged, uniquely matched
                # observations during local-only reloads (including post-submit).
                # Drop prior observations on a failed query, changed identity,
                # duplicated job ID or evidence issues. No new status is inferred.
                if (self.manual_pbs and previous_observed and previous_observed.get('source') == 'qstat'
                        and not self.issues and not report['issues']):
                    prior = {row['attempt_id']: row for row in self.rows}
                    counts = Counter(row.get('job_id') for row in report['attempts']
                                     if row['submission_state'] == 'accepted')
                    retained = 0
                    for index, row in enumerate(report['attempts']):
                        old = prior.get(row['attempt_id'])
                        if (old and row['submission_state'] == 'accepted' and counts[row['job_id']] == 1
                                and old.get('execution_state', 'unknown') != 'unknown'
                                and all(old.get(key) == value for key, value in row.items())):
                            report['attempts'][index] = old
                            retained += 1
                    if retained:
                        self.observed = dict(previous_observed, retained=retained)
        except (ValueError, OSError) as exc:
            failure = f'Local evidence unavailable: {exc}'
            report = {'attempts': [], 'issues': [failure]}
        self.rows, self.issues = report['attempts'], report['issues']
        if self.page in ('Jobs', 'Recovery'):
            self._select_attempt(selected_id, self.cursor)
        elif self.page == 'Details' and self._detail_attempt:
            row = next((r for r in self.rows if r['attempt_id'] == self._detail_attempt), None)
            self.detail = self._detail_lines(row) if row else ['Selected attempt unavailable after refresh.']
            self.scroll = 0
        if failure:
            return failure
        if query:
            if self.observed:
                return (f'PBS query: {self.observed["requested"]}/{self.observed["eligible"]} eligible IDs requested. '
                        'Other jobs not observed; no job changes.')
            return 'No eligible confirmed IDs in selection; no query made. Choose All or search.'
        if self.observed and self.observed.get('source') == 'qstat':
            return 'Previous PBS observations retained; no new scheduler query.'
        return 'Imported snapshot reloaded; no live query.' if self.observed else 'Local evidence refreshed; no scheduler query.'

    def visible_jobs(self):
        rows = self.rows
        if self.page == 'Recovery' or self.job_view == 'Review':
            rows = [r for r in rows if r['needs_review']]
        elif self.job_view != 'All':
            rows = [r for r in rows if job_group(r) == self.job_view]
        q = self.query.casefold()
        return [r for r in rows if q in ' '.join(str(r.get(k, '')) for k in
                ('input_path', 'job_id', 'attempt_id', 'submission_state', 'execution_state', 'scheduler_fields')).casefold()]

    def selected_job(self):
        if self.page not in ('Jobs', 'Recovery'):
            return None
        rows = self.visible_jobs()
        return rows[self.cursor] if 0 <= self.cursor < len(rows) else None

    def _select_attempt(self, attempt_id, fallback=0):
        visible = self.visible_jobs()
        self.cursor = next((i for i, r in enumerate(visible) if r['attempt_id'] == attempt_id),
                           min(max(0, fallback), max(0, len(visible)-1)))

    def go(self, page):
        if self.page in ('Jobs', 'Recovery'):
            row = self.selected_job()
            self._saved_views[self.page] = (self.query, row['attempt_id'] if row else None, self.cursor)
        previous = self.page
        if previous == 'History' and page != 'History':
            self._clear_history()
        self.page, self.cursor, self.scroll = page, 0, 0
        if page == 'Files':
            self.refresh_files()
        if page == 'Presets':
            if previous != 'Preset edit':
                self._preset_origin = 'New job' if previous == 'New job' else 'Jobs'
            self.reload_presets()
        if page != 'Preset edit':
            self.preset_edit = None
        self.query = ''
        if page == 'History':
            self.reload_history()
        if page in self._saved_views:
            self.query, attempt_id, index = self._saved_views[page]
            self._select_attempt(attempt_id, index)
        if page != 'Details':
            self._detail_attempt = None
        if page != 'Review':
            self.batch = None

    def counts(self):
        states = Counter(r.get('execution_state', 'unknown') for r in self.rows)
        return (states['running'] + states['array_running'], states['queued'],
                sum(states[k] for k in ('finished_zero_exit', 'finished_nonzero_exit', 'finished_unknown', 'finished_or_deleted')),
                sum(r['needs_review'] for r in self.rows), states['unknown'])

    def permitted_path(self, path):
        if self.demo_root is not None and not Path(path).resolve().is_relative_to(self.demo_root):
            raise ValueError("Simulation inputs must remain inside the disposable demo directory")

    def candidates(self):
        try:
            return sorted((p for p in self.directory.iterdir() if p.is_file() and p.suffix.lower() == '.com'
                           and (self.demo_root is None or p.resolve().is_relative_to(self.demo_root))),
                          key=lambda p: p.name.casefold())
        except OSError as exc:
            self.notice = str(exc)
            return []

    def refresh_files(self):
        previous = self._file_rows[self.cursor] if 0 <= self.cursor < len(self._file_rows) else None
        paths = self.files if self.selected_only else self.candidates()
        self._file_rows = [p for p in paths if self.file_query.casefold() in str(p).casefold()]
        self.cursor = (self._file_rows.index(previous) if previous in self._file_rows else
                       min(self.cursor, max(0, len(self._file_rows)-1)))

    def _checked_file(self, value):
        path = Path(value).expanduser()
        path = (self.directory / path).absolute() if not path.is_absolute() else path
        path = self.manager._resolve_input_file(str(path))
        self.permitted_path(path)
        if not path.is_file() or path.suffix.lower() != '.com':
            raise ValueError('Select an existing .com input')
        return path

    @staticmethod
    def _file_key(path):
        try:
            info = path.stat()
            return info.st_dev, info.st_ino
        except OSError:
            return str(path.absolute())

    def add_files(self, values):
        # Validate the whole selection before changing the draft; retain the
        # visible path spelling and deduplicate equivalent file identities.
        paths = [self._checked_file(value) for value in values]
        keys = {self._file_key(p) for p in self.files}
        added = []
        for path in paths:
            key = self._file_key(path)
            if key not in keys:
                added.append(path)
                keys.add(key)
        self.files.extend(added)
        self.batch = None
        if self.page == 'Files': self.refresh_files()
        return len(added)

    def add_file(self, value):
        return self.add_files([value])

    def reload_presets(self):
        try:
            self.preset_library = self.presets.capture_library()
        except (ValueError, OSError) as exc:
            self.preset_library = None
            self.notice = f'Preset library unavailable: {exc}'
        self.cursor = min(self.cursor, max(0, len(self.preset_library.entries)-1)) if self.preset_library else 0

    def begin_preset(self, number=None):
        if self.preset_library is None:
            raise ValueError('Reload the preset library first')
        self.presets.require_current(self.preset_library)
        if number is None:
            s = self.settings
            preset = self.engine.Preset(s.queue, s.cores, s.memory_mb, s.walltime,
                                        s.gaussian_version, s.maxdisk_mb)
        else:
            preset = self.preset_library.entries[number-1][1]
        self.preset_number = number
        self.preset_edit = preset.to_line().split(';')
        self.go('Preset edit')
        self.notice = 'Edit fields; W reviews and saves. Esc discards edits.'

    def save_preset(self, ask):
        if any(';' in value or '\n' in value or '\r' in value for value in self.preset_edit):
            raise ValueError('Use one value per preset field')
        preset = self.engine.Preset.from_line(';'.join(self.preset_edit))
        self.presets.validate_preset(preset)
        if ask('Type SAVE to write this preset only', '') != 'SAVE':
            self.notice = 'Preset not saved.'
            return
        number = self.preset_number
        self.presets.save_preset(self.preset_library, number, preset)
        if self.settings.preset_loaded == number and number is not None:
            self.settings = self.settings.with_updates(preset_loaded=None, whitestripes='')
        self.go('Presets')
        self.cursor = (number-1 if number is not None else len(self.preset_library.entries)-1) if self.preset_library else 0
        self.notice = 'Preset saved. Job draft values unchanged; Enter applies selected preset.'

    def delete_preset(self, ask):
        if not self.preset_library or not 0 <= self.cursor < len(self.preset_library.entries):
            return
        number = self.cursor+1
        if ask(f'Type DELETE to remove preset {number}; later numbers shift', '') != 'DELETE':
            self.notice = 'Preset not deleted.'
            return
        self.presets.save_preset(self.preset_library, number, None)
        if self.settings.preset_loaded is not None and self.settings.preset_loaded >= number:
            self.settings = self.settings.with_updates(preset_loaded=None, whitestripes='')
        self.reload_presets()
        self.notice = 'Preset removed. Later indexes shifted; job draft values unchanged.'

    def set_field(self, field, value):
        attrs = {'Queue':'queue', 'Cores':'cores', 'Memory':'memory_mb', 'Walltime':'walltime',
                 'Gaussian version':'gaussian_version', 'Max disk':'maxdisk_mb'}
        if field == 'Cores':
            value = int(value)
        elif field in ('Memory', 'Max disk'):
            value = self.engine.UnitParser.parse_to_mb(value)
            if field == 'Memory' and value is None:
                raise ValueError('Memory is required')
        elif field == 'Gaussian version':
            value = value.strip() or None
        candidate = self.settings.with_updates(preset_loaded=None, whitestripes="", **{attrs[field]:value})
        candidate.validate()
        self.settings = candidate
        self.batch = None

    def apply_preset(self, number):
        if self.preset_library is not None:
            self.presets.require_current(self.preset_library)
            if not 1 <= number <= len(self.preset_library.entries):
                raise ValueError('Preset index no longer exists')
            preset = self.preset_library.entries[number-1][1]
        else:
            preset = self.presets.get_preset(number)
        candidate = self.settings.update_from_preset(number, preset)
        candidate.validate()
        self.settings = candidate
        self.go('New job')
        self.notice = f'Preset {number} applied to draft; not submitted.'

    def prepare(self):
        output = io.StringIO()
        try:
            for path in self.files:
                self.permitted_path(path)
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                batch = self.manager.prepare_batch([str(p) for p in self.files], self.settings)
        except (SystemExit, OSError, ValueError) as exc:
            self.notice = clean(output.getvalue().strip() or str(exc))
            self.batch = None
            return False
        self.batch = batch
        self.page, self.scroll, self.cursor = 'Review', 0, 0
        self.notice = 'Review exact input changes and PBS script. S opens explicit confirmation.'
        return True

    def review_lines(self):
        if self.batch is None:
            return ['No prepared batch. Return to New job.']
        lines = [self.batch.settings.summary(), f'{len(self.batch.jobs)} job(s); not yet applied.', '']
        for job, plan in self.batch.jobs:
            lines += [f'INPUT: {job.path}', 'COMMAND: ' + shlex.join(plan.command('<temporary PBS script>')),
                      'Proposed input changes:']
            diff = list(difflib.unified_diff(job.original.decode('utf-8', 'replace').splitlines(),
                        job.proposed.decode('utf-8', 'replace').splitlines(), 'original', 'proposed', lineterm=''))
            lines += diff or ['No input changes.']
            lines += ['PBS script:'] + plan.script.splitlines() + ['']
        return lines

    def submit(self, confirmation):
        if self.page != 'Review' or self.batch is None or confirmation != 'SUBMIT':
            self.notice = 'No submission made.'
            return None
        batch, self.batch = self.batch, None  # single use, including ambiguous outcomes
        output = io.StringIO()
        try:
            # Check the complete reviewed batch again before the first submission.
            for job, _ in batch.jobs:
                self.permitted_path(job.path)
                job.check_unchanged()
            with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                code = self.manager.execute_batch(batch)
        except (OSError, ValueError, SystemExit, KeyboardInterrupt) as exc:
            code = 2
            output.write(f'\nStopped: {exc}. Inspect receipts before retrying.\n')
        self.files = []  # never retain a one-key resubmission of a possibly accepted batch
        self.job_view = 'All'
        self._saved_views.pop('Jobs', None)
        self.go('Jobs')
        self.refresh()
        self.cursor = 0
        self.last_result = output.getvalue().splitlines()
        self.detail = self.last_result
        self.notice = {0:'Submission bookkeeping completed. Execution is not confirmed.',
                       1:'One or more submissions were not accepted. Inspect receipts.',
                       2:'Stopped or uncertain. Inspect recovery evidence; do not retry blindly.'}.get(code, 'Review result.')
        return code

    def _clear_history(self):
        self._history_rows = []
        self._history_loaded = None
        self._history_error = None
        self._history_warning = None
        self._history_filter = None
        self._history_filtered = []
        self._history_wrap_key = None
        self._history_wrapped = []

    def reload_history(self):
        """Read on entry, explicit reload or log switch; never on redraw."""
        self._clear_history()
        self.scroll = 0
        path = self.manager.paths.full_log_file if self.history_full else self.manager.paths.log_file
        try:
            lines, self._history_warning = read_history_lines(path, replace_invalid=True)
        except FileNotFoundError:
            self._history_error = 'History file missing; R reload.'
        except (OSError, ValueError, UnicodeError) as exc:
            self._history_error = f'History unavailable: {exc}'
        else:
            self._history_rows = list(reversed(lines))
            self._history_loaded = datetime.now(timezone.utc).strftime('%H:%M:%SZ')

    def history(self):
        """Filter the current observation in memory, retaining newest-first order."""
        query = self.query.casefold()
        if self._history_filter != query:
            self._history_filtered = ([line for line in self._history_rows if query in line.casefold()]
                                      if query else self._history_rows)
            self._history_filter = query
            self._history_wrap_key = None
        return self._history_filtered

    def _wrapped_history(self, lines, width):
        key = (self._history_filter, width)
        if self._history_wrap_key != key:
            self._history_wrapped = wrap_lines(lines, width)
            self._history_wrap_key = key
        return self._history_wrapped

    def _detail_lines(self, row):
        try:
            evidence = self.manager.journal.inspect(attempt_id=row['attempt_id'])
        except (OSError, ValueError) as exc:
            return [f'Calculation: {row["input_path"]}', f'Local detail unavailable: {exc}',
                    'R reload; do not retry or clear a guard from stale evidence.']
        current = evidence['attempts']
        keys = ('input_path', 'created_utc', 'submission_state', 'history', 'job_id',
                'guard', 'receipt', 'needs_review')
        if len(current) != 1 or any(current[0].get(k) != row.get(k) for k in keys):
            return [f'Calculation: {row["input_path"]}', 'Local evidence changed; R reload before proceeding.',
                    'Do not retry or clear a guard from stale evidence.', '',
                    *json.dumps(evidence, indent=2).splitlines()]
        fields = row.get('scheduler_fields', {})
        lines = [f'Calculation: {row["input_path"]}', f'Job ID: {row.get("job_id") or "not confirmed"}',
                 f'Submission: {row["submission_state"]} | History: {row["history"]}',
                 f'Execution: {execution_label(row)} | Review required: {"yes" if row["needs_review"] else "no"}',
                 f'Evidence: {row.get("reason") or row.get("correlation") or "local receipt"}',
                 ((('Manual PBS result: ' if self.observed.get('source') == 'qstat' else 'Imported snapshot: ') +
                   f'{self.observed["observed_utc"]} | {self.observed["pbs_server"]}')
                  if self.observed else 'No execution observation.'),
                 'Scheduler fields (as reported; not scientific progress):',
                 f'Queue: {fields.get("queue", "unavailable")}']
        for title, key in (('Requested', 'requested'), ('Used', 'used'), ('Times (as reported)', 'times')):
            values = fields.get(key, {})
            lines.append(f'{title}: ' + (', '.join(f'{k}={v}' for k,v in values.items()) or 'unavailable'))
        if row.get('exit_status') is not None:
            lines.append(f'Exit status: {row["exit_status"]} (not proof of scientific success)')
        if row['needs_review']:
            duplicate = sum(r.get('submission_state') == 'accepted' and r.get('job_id') == row.get('job_id')
                            for r in self.rows) > 1
            lines[1:1] = recovery_guidance(row, self.manager.paths, duplicate_id=duplicate)
        lines += ['', 'Local evidence / exact observation:', *json.dumps({'observation':row, 'local_evidence':evidence}, indent=2).splitlines()]
        return lines

    def open_detail(self):
        row = self.selected_job()
        if row:
            self._detail_origin = self.page
            self.detail = self._detail_lines(row)
            self.go('Details')
            self._detail_attempt = row['attempt_id']

    def body(self, width):
        """Return a title, selectable or scrollable lines, and fixed context."""
        if self.page in ('Jobs', 'Recovery'):
            wide = width >= 106
            columns = [('JOB ID',17), ('REVIEW REASON' if self.page == 'Recovery' else 'STATE',22)]
            if wide:
                columns += [('QUEUE',10), ('CPU REQ',7), ('WALL USED',15)]
            name_width = max(10, width - sum(n+1 for _,n in columns) - 2)
            columns.insert(0, ('INPUT',name_width))
            title = ' '.join(f'{label:<{n}}' for label,n in columns)
            rows = self.visible_jobs()
            lines = []
            for r in rows:
                values = [Path(r['input_path']).name, r.get('job_id') or '-', recovery_reason(r) if self.page == 'Recovery' else execution_label(r)]
                if wide:
                    fields = r.get('scheduler_fields', {})
                    values += [fields.get('queue','-'), fields.get('requested',{}).get('ncpus','-'), fields.get('used',{}).get('walltime','-')]
                lines.append(' '.join(f'{clip(value,n):<{n}}' for value,(_,n) in zip(values,columns)) + (' !' if r['needs_review'] else ''))
            row = self.selected_job()
            context = [f'Selected: {row["input_path"]}',
                       f'Submission: {row["submission_state"]} | History: {row["history"]} | '
                       f'Evidence: {row.get("reason") or row.get("correlation") or "local receipt"}',
                       resource_summary(row)] if row else ['No matching local attempts.']
            if self.page == 'Recovery':
                if row:
                    context[2] = 'Enter review actions | Keep guard and receipts intact.'
                elif self.issues:
                    context = ['Evidence issues may hide unresolved attempts. I inspect; R reload.']
            return title, lines, context
        if self.page == 'New job':
            s = self.settings
            values = [f'{len(self.files)} selected', str(s.preset_loaded or 'default / custom'), s.queue,
                      s.cores, f'{s.memory_mb} MB', s.walltime, s.gaussian_version or 'site default',
                      f'{s.maxdisk_mb} MB' if s.maxdisk_mb is not None else 'unspecified',
                      'on' if s.correction_enabled else 'off', 'forced' if s.force_priority else 'normal',
                      'Inspect input changes + generated PBS script']
            return 'NEW SUBMISSION | Enter to edit or choose', [f'{k:<20} {v}' for k,v in zip(FIELDS,values)], [
                'Draft only. No input writes or scheduler contact until reviewed and confirmed.',
                'Inputs: ' + (', '.join(p.name for p in self.files) or 'none')]
        if self.page == 'Files':
            paths = self._file_rows
            title = 'SELECTED INPUTS' if self.selected_only else 'SELECT INPUTS | ' + str(self.directory)
            return title, [f'[{"x" if p in self.files else " "}] {p if self.selected_only else p.name}' for p in paths], [
                f'{len(self.files)} selected | {len(paths)} visible | Filter: {self.file_query or "all"}',
                'A add path | D dir | U parent | C clear']
        if self.page == 'Presets':
            if self.preset_library is None:
                return 'PRESETS | unavailable', [], ['R reload; no changes made.']
            options = [f'{i:>3}  {p.to_line()}' for i,(_,p) in enumerate(self.preset_library.entries,1)]
            context = ['Enter apply | A add from draft | E edit | D delete',
                       f'{len(self.preset_library.issues)} unparsed line(s) preserved | R reload']
            return 'PRESETS | Enter to apply to new-job draft', options, context
        if self.page == 'Preset edit':
            title = 'PRESET EDITOR | ' + (f'Edit {self.preset_number}' if self.preset_number else 'New from draft')
            return title, [f'{k:<20} {v or "(empty)"}' for k,v in zip(PRESET_FIELDS,self.preset_edit)], [
                'W save | Enter edit | Esc discard | No job submission',
                'Draft resources are not changed by saving the library.']
        if self.page == 'Review':
            return 'REVIEW | exact prepared batch', self.review_lines(), ['S confirm submission | Esc return to draft; review invalidated']
        if self.page == 'History':
            title = 'LEGACY HISTORY | ' + ('.wulog' if self.history_full else '.wlog')
            rows = self.history()
            context = ['Historical records are not execution status.']
            if self._history_error:
                return title, [self._history_error], ['History unavailable | R reload', *context]
            status = (f'Loaded {self._history_loaded} | {len(rows)}/{len(self._history_rows)} rows | R reload')
            if self._history_warning:
                context.insert(0, self._history_warning)
            context.insert(0, status)
            if not self._history_rows:
                rows = ['Empty log.']
            elif not rows:
                rows = ['No matching history rows.']
            return title, rows, context
        if self.page == 'Issues':
            return 'EVIDENCE ISSUES', self.issues, ['Esc return to Jobs; no guards are released here.']
        context = [f'Esc return to {self._detail_origin}']
        if self._detail_attempt:
            selected = next((r for r in self.rows if r['attempt_id'] == self._detail_attempt), None)
            if not selected or selected['needs_review']:
                context.insert(0, 'Read-only recovery | Do not retry or clear guards.')
        return 'DETAIL / LAST RESULT', self.detail, context

    def handle(self, key, ask):
        """Handle one action; ask(prompt, initial) returns text or None on cancel."""
        if isinstance(key, str) and len(key) == 1 and key.isascii() and key.isalpha():
            key = key.lower()
        if key in ('1','2','3','4','5'):
            self.go(TABS[int(key)-1]); return True
        if key in ('q','Q'):
            return False
        if key == 'esc':
            self.go('Presets' if self.page == 'Preset edit' else self._preset_origin if self.page == 'Presets' else 'New job' if self.page in ('Review','Files') else self._detail_origin if self.page == 'Details' else 'Jobs'); return True
        if key == 'n': self.go('New job'); return True
        if key == 'p' and self.can_query():
            self.notice = self.refresh(query=True, one=True)
            return True
        if key == 'r':
            self.notice = self.refresh(query=self.can_query())
            if self.page == 'Files': self.refresh_files()
            if self.page == 'Presets': self.reload_presets()
            if self.page == 'History': self.reload_history()
            return True
        if key == 'i': self.go('Issues'); return True
        if key == 'l':
            self._detail_origin = self.page if self.page in ('Jobs','Recovery') else 'Jobs'
            self._detail_attempt = None
            self.detail = self.last_result or ['No submission result in this session.']; self.go('Details'); return True
        if key == 'f' and self.page == 'Jobs':
            selected = self.selected_job()
            self.job_view = JOB_VIEWS[(JOB_VIEWS.index(self.job_view)+1) % len(JOB_VIEWS)]
            self._select_attempt(selected['attempt_id'] if selected else None)
            return True
        try:
            if key == 'o':
                value = ask('Import PBS JSON file (blank clears source)', str(self.snapshot or ''))
                if value is not None:
                    path = Path(value).expanduser() if value else None
                    if self.demo and path is not None and path.resolve() != self.demo_root.parent / 'snapshot.json':
                        raise ValueError('Simulation uses its disposable snapshot only')
                    self.snapshot = path
                    self.notice = self.refresh()
            elif key == '/' and self.page == 'Files':
                value = ask('Filter inputs', self.file_query)
                if value is not None:
                    self.file_query, self.cursor = value, 0
                    self.refresh_files()
            elif key == '/' and self.page in ('Jobs','Recovery','History'):
                value = ask('Filter', self.query)
                if value is not None: self.query, self.cursor, self.scroll = value, 0, 0
            elif key in ('up','down','pageup','pagedown'):
                delta = {'up':-1,'down':1,'pageup':-8,'pagedown':8}[key]
                _, lines, _ = self.body(self.view_width-1)
                if self.page in ('Review','Details','Issues','History'):
                    lines = (self._wrapped_history(lines, self.view_width) if self.page == 'History'
                             else wrap_lines(lines, self.view_width))
                    self.scroll = min(max(0,self.scroll+delta), max(0,len(lines)-1))
                else: self.cursor = min(max(0,self.cursor+delta),max(0,len(lines)-1))
            elif self.page == 'Files' and key in ('enter',' '):
                paths = self._file_rows
                if self.cursor < len(paths):
                    path = paths[self.cursor]
                    if path in self.files:
                        self.files.remove(path)
                        self.batch = None
                        self.refresh_files()
                    else: self.add_file(str(path))
            elif self.page == 'Files' and key == 'a':
                value = ask('Input path', '')
                if value: self.add_file(value)
            elif self.page == 'Files' and key == 'd':
                value = ask('Directory', str(self.directory))
                if value:
                    path = Path(value).expanduser()
                    path = (self.directory / path).absolute() if not path.is_absolute() else path
                    self.permitted_path(path)
                    if not path.is_dir(): raise ValueError('Directory not found')
                    self.directory, self.cursor = path, 0
                    if self.selected_only:
                        self.file_query, self._other_file_query = self._other_file_query, self.file_query
                    self.selected_only = False
                    self.refresh_files()
            elif self.page == 'Files' and key == 'u':
                path = self.directory.parent
                self.permitted_path(path)
                if self.selected_only:
                    self.file_query, self._other_file_query = self._other_file_query, self.file_query
                self.directory, self.cursor, self.selected_only = path, 0, False
                self.refresh_files()
            elif self.page == 'Files' and key == 'm':
                self.selected_only = not self.selected_only
                self.file_query, self._other_file_query = self._other_file_query, self.file_query
                self.cursor = 0
                self.refresh_files()
            elif self.page == 'Files' and key == 'b':
                if not self.selected_only:
                    count = self.add_files([str(p) for p in self._file_rows])
                    self.notice = f'{count} additional input(s) selected; not submitted.'
            elif self.page == 'Files' and key == 'c':
                self.files, self.batch = [], None
                self.refresh_files()
            elif self.page == 'New job' and key == 'enter':
                field = FIELDS[self.cursor]
                if field == 'Files': self.go('Files')
                elif field == 'Preset': self.go('Presets')
                elif field == 'Review': self.prepare()
                elif field == 'Auto-correct': self.settings = self.settings.with_updates(correction_enabled=not self.settings.correction_enabled)
                elif field == 'Priority': self.settings = self.settings.with_updates(force_priority=not self.settings.force_priority)
                else:
                    s = self.settings
                    initial = {'Queue':s.queue,'Cores':s.cores,'Memory':s.memory_mb,'Walltime':s.walltime,
                               'Gaussian version':s.gaussian_version or '', 'Max disk':s.maxdisk_mb or ''}[field]
                    value = ask(field, str(initial))
                    if value is not None: self.set_field(field,value)
            elif self.page == 'New job' and key == 'v': self.prepare()
            elif self.page == 'Presets' and key == 'enter':
                if self.preset_library and self.cursor < len(self.preset_library.entries):
                    self.apply_preset(self.cursor+1)
            elif self.page == 'Presets' and key == 'a': self.begin_preset()
            elif self.page == 'Presets' and key == 'e':
                if self.preset_library and self.cursor < len(self.preset_library.entries):
                    self.begin_preset(self.cursor+1)
            elif self.page == 'Presets' and key == 'd': self.delete_preset(ask)
            elif self.page == 'Preset edit' and key == 'enter':
                value = ask(PRESET_FIELDS[self.cursor], self.preset_edit[self.cursor])
                if value is not None: self.preset_edit[self.cursor] = value
            elif self.page == 'Preset edit' and key == 'w': self.save_preset(ask)
            elif self.page in ('Jobs','Recovery') and key == 'enter': self.open_detail()
            elif self.page == 'History' and key == 'h':
                self.history_full = not self.history_full
                self.reload_history()
            elif self.page == 'Review' and key == 's': self.submit(ask('Type SUBMIT to apply this exact batch and queue it', ''))
        except (ValueError, OSError) as exc:
            self.notice = str(exc)
        return True


def wrap_lines(lines, width):
    # Character wrapping preserves leading whitespace and the complete text.
    width = max(10, width-2)
    result = []
    for line in lines:
        text = clean(line)
        result.extend(text[i:i+width] for i in range(0, len(text), width))
        if not text:
            result.append('')
    return result


def render_lines(model, height, width):
    """Bounded terminal frame; global navigation and state remain on every page."""
    if height < 18 or width < 60:
        return [('Resize terminal to at least 60 columns x 18 rows; Q exits.', 'bold')]
    model.view_width, model.view_height = width, height
    running, queued, finished, review, unknown = model.counts()
    source = (snapshot_label(model.observed) if model.observed else
              'Snapshot unavailable | local receipts only' if model.snapshot else
              'Manual PBS | R in Jobs to query; no current result' if model.manual_pbs else
              'Local receipts only | execution not observed')
    title, lines, context = model.body(width-1)
    issue_label = f'{len(model.issues)} evidence issue(s) | I inspect' if model.issues else 'No reported evidence issues'
    mode = 'SIMULATION' if model.demo else 'MANUAL PBS' if model.manual_pbs and not model.snapshot else 'LOCAL / IMPORTED'
    prefix = [('GF / HPC WORKSTATION  [' + mode + ']', 'bold'),
              (f'OBSERVED: RUN {running}  QUEUED {queued}  FINISHED {finished} | REVIEW {review}  UNKNOWN {unknown}' if width >= 80 else
               f'OBSERVED: RUN {running} QUEUED {queued} FINISHED {finished} | REV {review} UNK {unknown}', 'bold'),
              (source, 'normal'), (issue_label, 'warning' if model.issues else 'normal'),
              (' | '.join(f'{i+1} {tab}' + (' *' if model.page==tab else '') for i,tab in enumerate(TABS)), 'bold'),
              (title, 'bold')]
    if model.page in ('Jobs', 'Recovery'):
        group = model.job_view if model.page == 'Jobs' else 'Review'
        prefix.insert(-1, (f'{model.page.upper()} [{group}] {len(model.visible_jobs())}/{len(model.rows)}' +
                          (' | F view | / search' if model.page == 'Jobs' else ' | / search'), 'bold'))
    actions = {
        'Jobs': ('F view | / search | P query one | Enter details | Esc' if model.can_query() else
                 'F view | / search | Enter details | Arrows/Pg | Esc'),
        'Recovery': '/ search | Enter review | Arrows/Pg | Esc',
        'New job': 'V review | Enter edit | Arrows/Pg move | Esc back',
        'Review': 'S submit | Arrows/Pg scroll | Esc back',
        'Files': ('/ filter | M browse | Enter remove | Esc' if model.selected_only else
                  '/ filter | B add visible | M selected | Enter toggle | Esc'),
        'Presets': 'Enter apply | A add | E edit | D delete | Esc',
        'Preset edit': 'Enter edit | W save | Arrows/Pg move | Esc discard',
        'History': 'H history | / search | Arrows/Pg scroll | Esc back',
    }
    tail = [(c,'normal') for c in context[:3]] + [(model.notice,'warning'),
            ('N new | R query | O import | I issues | L result | Q quit' if model.can_query() else
             'N new | R reload | O import | I issues | L result | Q quit', 'bold'),
            (actions.get(model.page, 'Arrows/Pg scroll | Esc back'), 'normal')]
    count = max(1,height-len(prefix)-len(tail)-1)
    selectable = model.page in ('Jobs','Recovery','New job','Files','Presets','Preset edit')
    if not selectable:
        lines = model._wrapped_history(lines, width) if model.page == 'History' else wrap_lines(lines,width)
        start = min(model.scroll,max(0,len(lines)-count))
    else:
        start = max(0, model.cursor-count+1)
    body = [(line,'selected' if selectable and start+i==model.cursor else 'normal') for i,line in enumerate(lines[start:start+count])]
    body += [('', 'normal')]*(count-len(body))
    return [(clip(line,width-1),style) for line,style in prefix+body+tail]


def run_terminal(model):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError('Dashboard requires an interactive terminal; batch CLI remains available')
    try:
        import curses
    except ImportError as exc:
        raise ValueError('Dashboard requires the Python curses module on this host') from exc
    def session(screen):
        screen.keypad(True)
        try: curses.curs_set(0)
        except curses.error: pass
        keys = {curses.KEY_UP:'up',curses.KEY_DOWN:'down',curses.KEY_PPAGE:'pageup',curses.KEY_NPAGE:'pagedown',
                curses.KEY_ENTER:'enter','\n':'enter','\r':'enter','\x1b':'esc'}
        def draw():
            screen.erase(); h,w = screen.getmaxyx()
            for i,(line,style) in enumerate(render_lines(model,h,w)):
                try: screen.addnstr(i,0,line,w-1,{'selected':curses.A_REVERSE,'bold':curses.A_BOLD,'warning':curses.A_BOLD}.get(style,0))
                except curses.error: pass
            screen.refresh()
        def ask(prompt, initial):
            screen.timeout(-1)  # prompts remain blocking and preserve the typed value
            value = initial
            while True:
                draw(); h,w = screen.getmaxyx()
                try:
                    screen.move(h-2,0); screen.clrtoeol(); screen.addnstr(h-2,0,clip(prompt,w-1),w-1,curses.A_BOLD)
                    screen.move(h-1,0); screen.clrtoeol(); screen.addnstr(h-1,0,clean(value)[-(w-2):],w-1,curses.A_REVERSE)
                    screen.refresh()
                except curses.error: pass
                key = screen.get_wch()
                if key in ('\n','\r',curses.KEY_ENTER):
                    if prompt.startswith('Type SUBMIT') and value == 'SUBMIT':
                        model.notice = 'Submitting reviewed batch. Awaiting scheduler response; do not retry.'
                        draw()
                    return value
                if key == '\x1b': return None
                if key in ('\x7f','\b',curses.KEY_BACKSPACE): value=value[:-1]
                elif key == '\x15': value=''
                elif isinstance(key,str) and key.isprintable(): value+=key
        while True:
            draw()
            label = snapshot_label(model.observed) if model.observed else None
            screen.timeout(1000 if model.observed else -1)
            while True:
                started = time.monotonic()
                try:
                    key = screen.get_wch()
                    break
                except curses.error:
                    # Do not spin on a closed/broken terminal returning immediate ERR.
                    if not model.observed or time.monotonic() - started < 0.1:
                        raise
                    updated = snapshot_label(model.observed)
                    if updated != label:
                        draw()
                        label = updated
            h,w=screen.getmaxyx()
            if (h<18 or w<60) and key not in ('q','Q'): continue
            action = keys.get(key, key)
            if model.can_query() and action in ('r','R','p','P'):
                model.notice = 'Requesting bounded PBS status; no job changes. Ctrl-C interrupts.'
                draw()
            if not model.handle(action,ask): return 0
    try:
        return curses.wrapper(session)
    except KeyboardInterrupt:
        return 130
    except curses.error as exc:
        raise ValueError(f'Terminal could not initialise: {exc}') from exc


def launch(engine, *, demo=False, snapshot=None, manual_pbs=False):
    if demo and manual_pbs:
        raise ValueError('Simulation cannot enable native PBS queries')
    if not demo:
        cli, manager, settings = engine.build_app()
        return run_terminal(Workstation(engine,manager,cli.preset_manager,settings,Path.cwd(),snapshot,
                                        manual_pbs=manual_pbs))
    # No real user paths or scheduler, even when Submit is selected in demo.
    with tempfile.TemporaryDirectory(prefix='gf-demo-') as name:
        root=Path(name); work=root/'jobs'; work.mkdir(); bin_dir=root/'bin'
        paths=engine.Paths(bin_dir=bin_dir,script_file=bin_dir/'.rng',presets_file=bin_dir/'.presets',
                           log_file=bin_dir/'.wlog',full_log_file=bin_dir/'.wulog')
        class DemoScheduler(engine.Scheduler):
            def __init__(self): self.number=48000
            def submit(self, command):
                self.number+=1
                return SubmissionResult(True,f'{self.number}.demo')
        logger=engine.JobLogger(paths); presets=engine.PresetManager(paths)
        manager=engine.GaussianJobManager(paths,engine.PBSScriptManager(paths),engine.GaussianInputCorrector(),DemoScheduler(),logger)
        sample='%mem=1000MB\n%nprocshared=1\n%chk=old.chk\n#p hf/sto-3g\n\nDemo\n\n0 1\nH 0 0 0\n\n'
        jobs={}; paths.ensure_support_files()
        for i,(filename,state) in enumerate((('opt_01.com','R'),('freq_01.com','Q'),('solvent_02.com','R'),('scan_03.com',None),('opt_02.com','F'))):
            path=work/filename; path.write_text(sample); job_id=f'{48121+i}.demo'
            result=SubmissionResult(True,job_id) if state else SubmissionResult(False,'simulated lost reply',UNCERTAIN)
            manager.journal.submit_once(path=path,proposed=path.read_bytes(),script='demo',command=['fake-qsub'],apply=lambda:None,
                                        submit=lambda _:result,log=lambda j:logger.append(logger.log_line(j,path.stem,work)))
            if state:
                jobs[job_id]={'job_state':state, 'queue':'demoq',
                              'Resource_List':{'ncpus':8, 'mem':'16gb', 'walltime':'72:00:00'}}
                if state in ('R','F'):
                    jobs[job_id]['resources_used']={'ncpus':8,'mem':'2gb','walltime':'01:30:00'}
                if state == 'F':
                    jobs[job_id]['Exit_status']=0
        for filename in ('new_opt.com','new_freq.com'): (work/filename).write_text(sample)
        snapshot=root/'snapshot.json'; snapshot.write_text(json.dumps({'timestamp':int(datetime.now(timezone.utc).timestamp()),
                            'pbs_version':'demo','pbs_server':'demo','Jobs':jobs}))
        return run_terminal(Workstation(engine,manager,presets,engine.SubmitSettings(),work,snapshot,demo=True))
