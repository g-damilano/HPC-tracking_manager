"""Persistent terminal workstation over the existing Gaussian/PBS engine.

Only explicit, reviewed submissions call the scheduler. Status is imported
observation, never a live query. Controller and display model are testable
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
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from submission import SubmissionResult, UNCERTAIN, inspect_execution_snapshot


TABS = ('Jobs', 'New job', 'Presets', 'History', 'Recovery')
FIELDS = ('Files', 'Preset', 'Queue', 'Cores', 'Memory', 'Walltime',
          'Gaussian version', 'Max disk', 'Auto-correct', 'Priority', 'Review')
ANSI = re.compile(r'\x1b\[[0-9;]*m')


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


class Workstation:
    def __init__(self, engine, manager, presets, settings, directory, snapshot=None, demo=False):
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
        self.refresh()

    def refresh(self):
        """A failed snapshot refresh must not display old statuses as current."""
        selected = self.selected_job()
        selected_id = selected.get('attempt_id') if selected else None
        self.observed = None
        try:
            report = self.manager.journal.inspect()
        except (ValueError, OSError) as exc:
            self.rows, self.issues = [], [f'Local evidence unavailable: {exc}']
            return
        if self.snapshot:
            try:
                report = inspect_execution_snapshot(self.manager.journal, self.snapshot)
                self.observed = report['snapshot']
            except (ValueError, OSError) as exc:
                report['issues'].append(f'Snapshot unavailable: {exc}')
        self.rows, self.issues = report['attempts'], report['issues']
        if self.page in ('Jobs', 'Recovery'):
            visible = self.visible_jobs()
            self.cursor = next((i for i, r in enumerate(visible) if r['attempt_id'] == selected_id),
                               min(self.cursor, max(0, len(visible)-1)))

    def visible_jobs(self):
        rows = self.rows if self.page != 'Recovery' else [r for r in self.rows if r['needs_review']]
        q = self.query.casefold()
        return [r for r in rows if q in ' '.join(str(r.get(k, '')) for k in
                ('input_path', 'job_id', 'attempt_id', 'submission_state', 'execution_state')).casefold()]

    def selected_job(self):
        if self.page not in ('Jobs', 'Recovery'):
            return None
        rows = self.visible_jobs()
        return rows[self.cursor] if 0 <= self.cursor < len(rows) else None

    def go(self, page):
        self.page, self.cursor, self.scroll = page, 0, 0
        self.query = ''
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

    def add_file(self, value):
        path = Path(value).expanduser()
        path = (self.directory / path).absolute() if not path.is_absolute() else path
        path = self.manager._resolve_input_file(str(path))
        self.permitted_path(path)
        if not path.is_file() or path.suffix.lower() != '.com':
            raise ValueError('Select an existing .com input')
        if path not in self.files:
            self.files.append(path)
        self.batch = None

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
        candidate = self.settings.with_updates(**{attrs[field]:value})
        candidate.validate()
        self.settings = candidate
        self.batch = None

    def apply_preset(self, number):
        candidate = self.settings.update_from_preset(number, self.presets.get_preset(number))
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
        self.go('Jobs')
        self.refresh()
        self.last_result = output.getvalue().splitlines()
        self.detail = self.last_result
        self.notice = {0:'Submission bookkeeping completed. Execution is not confirmed.',
                       1:'One or more submissions were not accepted. Inspect receipts.',
                       2:'Stopped or uncertain. Inspect recovery evidence; do not retry blindly.'}.get(code, 'Review result.')
        return code

    def history(self):
        path = self.manager.paths.full_log_file if self.history_full else self.manager.paths.log_file
        try:
            # Retain the established format and avoid claiming historical identity.
            lines = path.read_text(errors='replace').splitlines()
        except FileNotFoundError:
            lines = []
        except OSError as exc:
            return [f'History unavailable: {exc}']
        return [line for line in reversed(lines) if self.query.casefold() in line.casefold()]

    def open_detail(self):
        row = self.selected_job()
        if not row:
            return
        try:
            evidence = self.manager.journal.inspect(attempt_id=row['attempt_id'])
            self.detail = json.dumps({'observation':row, 'local_evidence':evidence}, indent=2).splitlines()
            self.go('Details')
        except (OSError, ValueError) as exc:
            self.notice = str(exc)

    def body(self, width):
        """Return a title, selectable or scrollable lines, and fixed context."""
        if self.page in ('Jobs', 'Recovery'):
            name_width = max(10, width - 49)
            title = f'{"INPUT":<{name_width}} {"JOB ID":<17} {"EXECUTION / SUBMISSION":<25}'
            rows = self.visible_jobs()
            lines = [f'{clip(Path(r["input_path"]).name,name_width):<{name_width}} '
                     f'{clip(r.get("job_id") or "-",17):<17} {clip(execution_label(r),25):<25}' +
                     (' !' if r['needs_review'] else '') for r in rows]
            row = self.selected_job()
            context = [f'Selected: {row["input_path"]}',
                       f'Submission: {row["submission_state"]} | History: {row["history"]} | '
                       f'Evidence: {row.get("reason") or row.get("correlation") or "local receipt"}'] if row else ['No matching local attempts.']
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
            paths = self.candidates()
            return 'SELECT INPUTS | ' + str(self.directory), [f'[{"x" if p in self.files else " "}] {p.name}' for p in paths], [
                f'{len(self.files)} selected | A add path | D change directory | C clear | Esc back to draft']
        if self.page == 'Presets':
            return 'PRESETS | Enter to apply to new-job draft', [f'{i:>3}  {p.to_line()}' for i,p in self.presets.iter_presets()], [
                'Applying a preset changes only the draft. Editing the preset file is not in this increment.']
        if self.page == 'Review':
            return 'REVIEW | exact prepared batch', self.review_lines(), ['S confirm submission | Esc return to draft; review invalidated']
        if self.page == 'History':
            return 'LEGACY HISTORY | ' + ('.wulog' if self.history_full else '.wlog'), self.history(), ['H switch history file | / filter | Historical records are not execution status.']
        if self.page == 'Issues':
            return 'EVIDENCE ISSUES', self.issues, ['Esc return to Jobs; no guards are released here.']
        return 'DETAIL / LAST RESULT', self.detail, ['Esc return to Jobs']

    def handle(self, key, ask):
        """Handle one action; ask(prompt, initial) returns text or None on cancel."""
        if key in ('1','2','3','4','5'):
            self.go(TABS[int(key)-1]); return True
        if key in ('q','Q'):
            return False
        if key == 'esc':
            self.go('New job' if self.page in ('Review','Files') else 'Jobs'); return True
        if key == 'n': self.go('New job'); return True
        if key == 'r': self.refresh(); self.notice = 'Local evidence refreshed; no scheduler query.'; return True
        if key == 'i': self.go('Issues'); return True
        if key == 'l': self.detail = self.last_result or ['No submission result in this session.']; self.go('Details'); return True
        try:
            if key == 'o':
                value = ask('Import PBS JSON file (blank clears source)', str(self.snapshot or ''))
                if value is not None:
                    path = Path(value).expanduser() if value else None
                    if self.demo and path is not None and path.resolve() != self.demo_root.parent / 'snapshot.json':
                        raise ValueError('Simulation uses its disposable snapshot only')
                    self.snapshot = path
                    self.refresh(); self.notice = 'Snapshot source updated; no live query.'
            elif key == '/' and self.page in ('Jobs','Recovery','History'):
                value = ask('Filter', self.query)
                if value is not None: self.query, self.cursor, self.scroll = value, 0, 0
            elif key in ('up','down','pageup','pagedown'):
                delta = {'up':-1,'down':1,'pageup':-8,'pagedown':8}[key]
                _, lines, _ = self.body(self.view_width-1)
                if self.page in ('Review','Details','Issues','History'):
                    lines = wrap_lines(lines, self.view_width)
                    self.scroll = min(max(0,self.scroll+delta), max(0,len(lines)-1))
                else: self.cursor = min(max(0,self.cursor+delta),max(0,len(lines)-1))
            elif self.page == 'Files' and key in ('enter',' '):
                paths = self.candidates()
                if self.cursor < len(paths):
                    path = paths[self.cursor]
                    if path in self.files: self.files.remove(path)
                    else: self.add_file(str(path))
            elif self.page == 'Files' and key == 'a':
                value = ask('Input path', '')
                if value: self.add_file(value)
            elif self.page == 'Files' and key == 'd':
                value = ask('Directory', str(self.directory))
                if value:
                    path = Path(value).expanduser().absolute()
                    self.permitted_path(path)
                    if not path.is_dir(): raise ValueError('Directory not found')
                    self.directory, self.cursor = path, 0
            elif self.page == 'Files' and key == 'c': self.files = []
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
                options = list(self.presets.iter_presets())
                if self.cursor < len(options): self.apply_preset(options[self.cursor][0])
            elif self.page in ('Jobs','Recovery') and key == 'enter': self.open_detail()
            elif self.page == 'History' and key == 'h': self.history_full = not self.history_full; self.scroll = 0
            elif self.page == 'Review' and key == 'S': self.submit(ask('Type SUBMIT to apply this exact batch and queue it', ''))
        except (ValueError, OSError) as exc:
            self.notice = str(exc)
        return True


def wrap_lines(lines, width):
    # Character wrapping preserves leading whitespace and the complete text.
    width = max(10, width-2)
    return [part for line in lines for part in ([clean(line)[i:i+width]
            for i in range(0,len(clean(line)),width)] or [''])]


def render_lines(model, height, width):
    """Bounded terminal frame; global navigation and state remain on every page."""
    if height < 18 or width < 60:
        return [('Resize terminal to at least 60 columns x 18 rows; Q exits.', 'bold')]
    model.view_width, model.view_height = width, height
    running, queued, finished, review, unknown = model.counts()
    source = (f'Snapshot {model.observed["pbs_server"]} @ {model.observed["observed_utc"]} (not live)'
              if model.observed else 'Local receipts only | execution not observed')
    title, lines, context = model.body(width-1)
    issue_label = f'{len(model.issues)} evidence issue(s) | I inspect' if model.issues else 'No reported evidence issues'
    prefix = [('GF / HPC WORKSTATION' + ('  [SIMULATION]' if model.demo else '  [LOCAL / IMPORTED]'), 'bold'),
              (f'OBSERVED: RUN {running}  QUEUED {queued}  FINISHED {finished} | REVIEW {review}  UNKNOWN {unknown}', 'bold'),
              (source, 'normal'), (issue_label, 'warning' if model.issues else 'normal'),
              (' | '.join(f'{i+1} {tab}' + (' *' if model.page==tab else '') for i,tab in enumerate(TABS)), 'bold'),
              (title, 'bold')]
    tail = [(c,'normal') for c in context[:2]] + [(model.notice,'warning'),
            ('N new | R refresh | O import | / filter | I issues | L result | Q quit', 'bold'),
            ('Up/Down navigate | Enter select | Esc back | V review draft | S submit review', 'normal')]
    count = max(1,height-len(prefix)-len(tail)-1)
    selectable = model.page in ('Jobs','Recovery','New job','Files','Presets')
    if not selectable:
        lines = wrap_lines(lines,width)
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
            draw(); key=screen.get_wch(); h,w=screen.getmaxyx()
            if (h<18 or w<60) and key not in ('q','Q'): continue
            if not model.handle(keys.get(key,key),ask): return 0
    try:
        return curses.wrapper(session)
    except KeyboardInterrupt:
        return 130
    except curses.error as exc:
        raise ValueError(f'Terminal could not initialise: {exc}') from exc


def launch(engine, *, demo=False, snapshot=None):
    if not demo:
        cli, manager, settings = engine.build_app()
        return run_terminal(Workstation(engine,manager,cli.preset_manager,settings,Path.cwd(),snapshot))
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
            if state: jobs[job_id]={'job_state':state,'Exit_status':0}
        for filename in ('new_opt.com','new_freq.com'): (work/filename).write_text(sample)
        snapshot=root/'snapshot.json'; snapshot.write_text(json.dumps({'timestamp':int(datetime.now(timezone.utc).timestamp()),
                            'pbs_version':'demo','pbs_server':'demo','Jobs':jobs}))
        return run_terminal(Workstation(engine,manager,presets,engine.SubmitSettings(),work,snapshot,demo=True))
