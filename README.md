# HPC-tracking_manager
A BASH script aimed at sending Gaussian works to HPC, recording the works sent to the HPC, and track their execution. Auto input files correction and work profile pre-setting included.
The script had been translated into python later on by my former Master supervisor Patricia Hunt. I am sure she has done a great job at translating it to python. Here you may find the python revamp of my code: https://sagacioushours.org.uk/wiki/index.php?title=Mod:Hunt_Research_Group/new_gf_script

---

# 🧠 `gf` — Speed Up Your HPC Job Queuing

This is a tiny but powerful helper script to **speed up job submission** to your HPC queue system—especially for Gaussian jobs. It also **auto-corrects** your `.com` input files on the fly, syncing memory, core count, checkpoint filenames, and more based on your terminal input.

Big thanks to Claire for the original script this is based on!

---

## 🚀 Installation

In your HPC terminal:

```bash
vi ~/bin/gf
```

Paste the contents of the script (see below) into the file. Then save and make it executable:

```bash
chmod +x ~/bin/gf
```

You're all set! Use `gf` just like any regular terminal command.

---

## 🧰 Features

- Fast job queuing with customizable settings
- Auto-correction of:
  - `%mem=...`
  - `%nprocshared=...`
  - `%chk=...`
  - `maxdisk=...` (if present)
- Preset system for different job types
- Easy log access to previously sent jobs
- Silent (auto-submit) or interactive modes
- Built-in editor for preset configuration

---

## 📦 Usage

```bash
gf your_job_file.com [options]
```

If `your_job_file.com` is not specified, the script shows help.

---

## 🛠 Options

| Option         | Description                                                                 |
|----------------|-----------------------------------------------------------------------------|
| `-q [cue]`     | Set the queue for the job (default: `pqph`)                                |
| `-c [cores]`   | Set number of cores (default: 12)                                           |
| `-m [memory]`  | Set memory in MB or GB (e.g. `16000MB` or `16GB`)                          |
| `-w [time]`    | Set walltime (e.g. `72:00:00`)                                              |
| `-g [version]` | Set Gaussian version (e.g. `d01`)                                           |
| `-s`           | Silent mode – skips preview, submits directly                              |
| `-n`           | Disable auto-correction of input file                                       |
| `-d [disk]`    | Set max disk space in MB/GB                                                 |
| `-p [preset]`  | Load preset by index, or use `show`/`set` to manage them                    |
| `-l [id/all]`  | View logs – either all, or by job ID                                        |
| `-f`           | Force priority submission (`qsub -p 100`)                                  |
| `-h`           | Show help message                                                           |

---

## 🎛 Presets

You can define presets in `~/bin/.presets` for fast loading via `-p`:

```txt
pqph;8;16000MB;72:00:00;d01;400GB
```

To view available presets:

```bash
gf -p show
```

To edit presets:

```bash
gf -p set
```

---

## 📄 Input File Correction

If enabled (default), `gf` will:

- Set `%chk=` to match the input filename
- Update `%mem=` to a safe 75% of total memory
- Set `%nprocshared=` to match `-c` option
- Adjust `maxdisk=...` if found in the file

Disable this with `-n`.

---

## 📜 Logging

Every job submission is logged in:

- `~/.wlog` – all jobs
- `~/.wulog` – alternate log format

Check logs with:

```bash
gf -l all        # show all logs
gf -l 7197851    # show a specific job by ID
```

---

## 📌 Example

```bash
gf mycalc.com -c 8 -m 16000MB -q pqph -w 72:00:00 -g d01
```

Will:
- Correct your input file with 8 cores and 12GB mem
- Submit to the `pqph` queue
- Use Gaussian `g09-d01`
- Log everything automatically

---

## ✅ Pro Tip

Short command name = faster workflow:

```bash
gf job.com -s
```

---

## ❤️ Credits

Original batch script adapted from Claire — thanks!

---

## Python replacement — development branch

Keep the four runtime modules (`hpc_job_submitter.py`, `pbs_job.py`, `submission.py`, `workstation.py`) together. From the checkout root, use `python3 hpc_job_submitter.py --help` or `python3 hpc_job_submitter.py --dry-run sample.com`. Dry-run shows the input changes and generated PBS script without writing job files or submitting. The original Bash script remains unchanged. This branch is not yet qualified for live HPC operation; see [the development plan](docs/REFRACTOR_PLAN.md) and [PBS checkpoint](docs/receipts/2026-12-03-pbs-isolation.md). Do not install or submit production jobs until the intended cluster contract has been checked.

### Submission outcomes (development branch)

The Python command returns 0 for completed submission bookkeeping or non-submitting preview/decline; 1 for known nonacceptance; 2 for an uncertain attempt or incomplete bookkeeping. Accepted means a confirmed submission response, not a completed calculation. The PBS adapter waits up to 120 seconds for qsub and treats ambiguous replies conservatively. Before apply/submit, the tool reserves the resolved input path in `~/bin/.gf-receipts/pending`; attempt JSON records are kept in `~/bin/.gf-receipts/attempts`. These are private local files; do not upload them. The existing `.wlog` and `.wulog` remain compatible for ordinary paths. Percent signs and delimiter characters are escaped in new entries. If history writing fails or submission is uncertain, stop and inspect the printed receipt/guard; do not retry until the site accounting and history have been reconciled by an authorized operator. See [I05 receipt and limits](docs/receipts/2026-12-03-submission-outcomes.md). This remains an unqualified development branch, not a live installation.

### Build a standalone Python command (offline development)

From the repository root, using the same Python interpreter as the tests:

```sh
python3 build_gf.py build --directory dist
./dist/gf-python --help
./dist/gf-python --dry-run sample.com
```

The last command requires an existing synthetic Gaussian input in the current directory. Dry-run does not submit or change the input. The executable contains the three runtime modules and their SHA-256 manifest. Build refuses to overwrite an existing gf-python, including a dangling symlink. The builder does not install anything by default. The original Bash gf, presets, site template, logs and receipt records remain unchanged. Python 3.9+ is the declared minimum; actual offline replay used Python 3.13.5. POSIX same-filesystem hard links are required for no-clobber publication.

After separate intended-host qualification and authorization, a side-by-side build can use `python3 build_gf.py build --directory "$HOME/bin"`. Do not replace the original gf during development. To roll back a build, use `python3 build_gf.py remove --directory dist --sha256 <full-build-sha256>` (or specify the exact directory used for the side-by-side build); replace the placeholder with the SHA-256 printed by that build. Remove refuses a mismatched digest or a non-regular target. It removes only gf-python, not job data or history. These operations assume a trusted directory; concurrent external edits and site filesystem semantics remain unqualified.

### Artifact preservation and qualification

For the recognized stock runner, the distinct work and scratch directories are compared by content before and after Gaussian execution. Unchanged scratch artifacts are not published. If scratch and work-directory results conflict, the work-directory result is retained and the scratch result is staged in a private .gf-recovery.* directory with an explicit error. This requires sha256sum and mktemp on the compute host and does not change a custom site's executable body. Do not treat synthetic tests as proof of actual Gaussian scratch semantics or arbitrary concurrent/crash recovery.

The I06 candidate passed the complete inherited suite and 14 additional controls (76 total); see [I06 receipt](docs/receipts/2026-12-03-integrated-packaging.md) and [replay evidence](docs/evidence/2026-12-03-i06-replay.txt). Native HPC operation and actual execution-status tracking remain open. No production installation or submission is authorized by this checkpoint.

### Input safety and local submission recovery

The Python command stages changed inputs in the same directory, verifies supported file metadata and publishes by replacement. It rejects changes to linked inputs, read-only inputs and duplicate file identities in one batch. Use `--no-correction` or a separate writable copy if a linked input must be retained. Do not modify an input concurrently with submission. Pre-publication failure preserves the original; a directory-sync failure after publication reports the changed file and stops that submission before qsub. Atomic replacement requires appropriate directory permissions and site filesystem semantics.

Inspect local submission evidence without contacting the scheduler or modifying any receipts:

```sh
./dist/gf-python --attempts
./dist/gf-python --pending
./dist/gf-python --attempt <full-32-character-attempt-id>
```

These commands are separate from submission flags. Output is JSON; the scope is local submission evidence, not actual running/completed job status. A pending guard may belong to an active or interrupted attempt. Structural issues are reported with exit 2; a missing requested ID returns 1; a successful read returns 0 even when some attempts need review. Never clear a guard or retry until the authorized operator establishes the site accounting and history state. No automatic guard clearance or history repair is provided.

See [I09 receipt](docs/receipts/2026-12-03-input-recovery.md) and [raw test evidence](docs/evidence/i09-raw-logs.tar.gz). The exact complete offline candidate passed 97/97 tests. Native host qualification and actual execution-status tracking remain open. No live operation or installation is authorized by this development checkpoint.

### Imported execution-status evidence (I08)

Use `gf-python --status PBS_JSON_FILE` to correlate a supplied OpenPBS-style JSON snapshot with accepted local submission receipts. No live scheduler contact, journal modification or automatic retry. Output distinguishes imported scheduler states from submission acceptance and scientific success. Absent jobs, unqualified or ambiguous job IDs and contradictory evidence are not inferred complete. The snapshot is not authenticated live status. Legacy text logs are not imported. See [I08 receipt](docs/receipts/2026-12-04-execution-status.md) for scope and [raw logs](docs/evidence/i08-raw-logs.tar.gz). Current focused replay: 44/44 (16 new, 28 inherited); full suite and native site remain unqualified. Prior 97/97 applies to I09 only.

### I08 integrated qualification

Complete offline regression of the unchanged I08 runtime passed 113/113 tests (107 discovery, 6 target contracts). Three additional public-source format checks passed separately, covering documented queued and reported finished output projections and a synthetic moved-job case. See [I08-R02 receipt](docs/receipts/2026-12-04-i08-integrated-qualification.md), [raw logs](docs/evidence/i08-r02-raw-logs.tar.gz), and [exact source/test manifest](docs/evidence/i08-r02-source-manifest.json). Public examples are not intended-cluster evidence. Native environment, identity/accounting/clock semantics and operator-confirmed reconciliation remain held; the receipt defines minimum evidence before further runtime changes. No production installation or live queries.

## GF / HPC Workstation — interactive development version

The product target is an integrated terminal dashboard, not merely command-line parity. Use the standalone executable from the existing builder:

```sh
python3 build_gf.py build --directory dist
./dist/gf-python --dashboard-demo
```

Demo uses disposable synthetic jobs and a fake scheduler. It does not read real submission history or submit jobs. In a suitable POSIX terminal, `./dist/gf-python --dashboard` opens the actual local-receipt workspace; an optional PBS JSON snapshot path enables imported execution-status evidence. Existing direct CLI flags and no-argument help remain unchanged. Native HPC operation is not qualified; do not deploy or use real submission until the native gates are satisfied.

Navigate with 1 Jobs, 2 New job, 3 Presets, 4 History, 5 Recovery. Arrow keys and Enter select; Esc returns; N opens the draft; R reloads local/imported evidence; O selects a snapshot; / filters; I opens issues; L shows the last result; Q quits. New job: choose files, apply a preset or edit resource fields, press V to review the exact changes and PBS script. In Review, S opens confirmation; type SUBMIT to execute the reviewed batch. Demo submission is simulated. Drafts survive navigation; confirmed batches are single-use. Native status refresh and in-session preset editing are not implemented yet.

See [workstation specification](docs/WORKSTATION_SPEC.md), [W01 receipt](docs/receipts/2026-12-04-workstation-w01.md), [exact source/test manifest](docs/evidence/workstation-source-manifest.json) and [raw logs](docs/evidence/workstation-raw-logs.tar.gz). Full offline suite: 128/128, including actual packaged curses sessions at two terminal sizes. This is a tested vertical slice, not final usability or native site acceptance.

### W02-R01 dashboard refinement

Press F in Jobs to cycle All, Active, Finished, Unresolved and Review. Search and selection persist when navigating away and returning, where the selected attempt remains visible. The header counts are scoped to tracked local attempts, not the entire cluster. Wide terminal rows show queue, requested CPUs and used walltime; selected-job context and details expose requested versus used resources, reported times and submission/history evidence. Missing or malformed optional data are never invented. Snapshot age updates during idle terminal display; R reloads evidence and O imports a snapshot, neither queries a scheduler. A failed reload clears execution observations. The interface still relies on local receipts and supplied snapshots, not live status; resource semantics of the intended site remain unverified.

Current complete offline regression: 138/138 (132 discovery, 6 target), including extended real packaged terminal replay. See [W02-R01 receipt](docs/receipts/2026-12-04-workstation-w02-r01.md), [exact manifest](docs/evidence/w02-source-manifest.json) and [raw logs](docs/evidence/w02-raw-logs.tar.gz). No installation or live HPC operation authorized.

### W03-R01 — integrated management

In Presets, A starts a new preset from the current job draft, E edits the selected entry, Enter edits fields, W asks for SAVE, Esc discards edits. Enter on the library applies a preset to the draft; saving does not apply it. D requires DELETE and warns that later numeric indexes shift. Existing non-target rows/comments and compatible metadata are retained. Reload after external edits; changed linked files and invalid values are refused. The library retains the original six-field format.

In Files, / filters path text, B adds all visible inputs, M switches between browsing and the selected-input list across directories, Enter/Space toggles or removes a row. A adds a path, D changes directory, U goes to parent, C clears selection. R reloads evidence and file rows. The reviewed batch still requires explicit SUBMIT and the original engine checks. Demo remains disposable and fake-scheduler only.

Complete candidate offline regression: 152/152 (146 discovery, 6 target). [W03-R01 receipt](docs/receipts/2026-12-04-workstation-w03-r01.md), [exact manifest](docs/evidence/w03-source-manifest.json), [raw validation logs](docs/evidence/w03-raw-logs.tar.xz). Native live status, actual site/accounting, operator-confirmed reconciliation and human task acceptance remain open. No production operation authorized.

### W03-R02 — actionable recovery

Open Recovery (5), select an unresolved attempt and press Enter. Review reasons distinguish potentially active attempts, uncertain acceptance, conflicting records and incomplete history. The detail provides next operator checks and, for a confirmed non-duplicated local job ID, read-only exact-ID candidate counts from both history files. A missing, malformed or duplicate row is not a scheduler outcome. Even matching candidate rows do not establish unique attempt identity. Keep guards and receipts; never blindly retry. The warning stays visible during scrolling. If selected evidence changes, reload before interpreting it. Bounded history reads may be unavailable (16 MiB per log; no more than four displayed candidate rows per log); original logs remain unchanged. This view does not query the scheduler or clear any guard.

Current complete offline regression: 165/165 (159 discovery, 6 target). [W03-R02 receipt](docs/receipts/2026-12-04-workstation-w03-r02.md), [exact manifest](docs/evidence/w03r02-source-manifest.json), [raw logs](docs/evidence/w03r02-raw-logs.tar.xz). Native status/identity/accounting and operator-confirmed reconciliation remain held.

## W02-R02 — Manual PBS monitoring candidate (2026-12-05)

Use the existing disposable `gf-python --dashboard-demo` for offline exploration. The explicit `gf-python --dashboard-pbs` mode is a candidate for use only after intended-site qualification and authorization; it makes no startup request. In Jobs, R queries up to 32 eligible locally confirmed IDs; P queries the selected eligible ID. O imports a snapshot; clearing the import resumes the opted-in mode. No automatic polling, refresh after submission, or whole-cluster query. A retained observation keeps its original timestamp and is invalidated if local evidence changes or identity becomes ambiguous. Query failure clears previous observations. Narrow the current view or use P if a batch cannot be qualified. Existing imported/default/demo behavior and W03 management remain protected. Native qstat compatibility and accounting/identity semantics are unverified.

Exact final source: 189 distinct passing test methods across final interrupted discovery (182 completed), separate inherited terminal replay (1) and six target contracts. No uninterrupted full-suite claim. See [W02-R02 receipt](docs/receipts/2026-12-05-workstation-w02-r02.md), [manifest](docs/evidence/w02r02-source-manifest.json) and [raw logs](docs/evidence/w02r02-raw-logs.tar.xz). No native HPC operations or production changes authorized.

### W04-R01 native evidence preparation

Use `python3 tools/site_preflight.py` on the intended login host to collect scoped runtime, terminal and PATH evidence without executing scheduler commands. Optional package pin/manifest checks, disposable storage probes and aggregate inspection of existing PBS JSON are described in the [operator guide](NATIVE_PREFLIGHT.md). Review the output privately. N1–N5 remain held; the collector does not establish site compatibility, job identity, crash durability or authorize native operations.

The standalone preflight passed 18 focused tests. The workstation runtime and previous 189 distinct split-run test results remain unchanged historical evidence; no complete new runtime replay asserted. See [W04-R01 receipt](docs/receipts/2026-12-05-workstation-w04-r01.md) and [raw logs](docs/evidence/w04-r01-raw-logs.tar.xz).

### W04-R02 integrated replay and demo

The exact W04-R01 source/test set was recovered locally without runtime changes. Complete uninterrupted discovery 201/201 and separate target contracts 6/6 passed (207/207). The rebuilt standalone matches the previous W02-R02 SHA-256 pin. Use the [operator demo acceptance guide](DEMO_ACCEPTANCE.md) to exercise the integrated tasks with disposable data. Native host and actual user acceptance remain held. See [W04-R02 receipt](docs/receipts/2026-12-05-workstation-w04-r02.md), [verified manifest](docs/evidence/w04-r02-verified-manifest.json) and [raw regression](docs/evidence/w04-r02-regression.tar.xz).

### W03-R03 — responsive History

W03-R03 makes History a bounded read-only observation, caches filtered/wrapped rows, and shares protected file reading with Recovery. Press 4 for History, H to switch logs, R to explicitly reload, / to search. Observation time and counts distinguish missing, empty, no matches and unavailable; redraw does not re-read. Limits: 16 MiB and 100,000 rows, no live authority or mutation. Current scoped replay 157/157 (141 inherited + 16 new), 66 inherited not run; prior 207/207 belongs to W04-R02 only. Local matched 10,000-row benchmark: median 1.446675 to 0.046564 s across 20 renders; 20 to one file open/wrap. Native and user acceptance remain held.

See [receipt](docs/receipts/2026-12-05-workstation-w03-r03.md), [manifest](docs/evidence/w03r03-source-manifest.json) and [raw evidence](docs/evidence/w03r03-raw-logs.tar.xz).
