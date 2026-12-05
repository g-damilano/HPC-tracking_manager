# GF / HPC Workstation — product specification v0.1

## Authority and objective delta (2026-12-04)

The author's current direction changes the product acceptance target from Bash/Python parity to an integrated, persistent terminal interface for monitoring calculations and submitting new jobs. Preserve the previously developed Python engine and legacy CLI. Parity is a prerequisite, not proof of product readiness. The interaction requirement is explicit; the layout, keyboard map and first implementation choices below are engineering proposals, not author-approved final designs. No live scheduler access or deployment is authorized by development work.

## Product interaction contract

Open one session; keep job context visible as the user moves between work. The job dashboard is the primary screen. New submission, presets, history and recovery are contextual views, not unrelated commands that exit the application. A change of view does not discard the current draft. Return to the job dashboard after an attempted submission, preserving its outcome and any unresolved guard. Keep direct CLI commands available for automation and backward compatibility. Do not invent execution status, capacity, job identity or completion when the scheduler evidence does not support them.

### First interface grammar

| Region | Content and function |
|---|---|
| Persistent header | Product name, local/imported or simulation mode, observed job counts, snapshot server/time, evidence-issue count. Counts are scoped to local attempts and imported observations, not cluster utilization; review/unknown can overlap. |
| Persistent navigation | 1 Jobs, 2 New job, 3 Presets, 4 History, 5 Recovery; keyboard shortcuts, no external menu shell. |
| Main body | Job list, editable draft, input browser, preset selection, history, unresolved records, scrollable evidence or exact prepared batch. |
| Context and action strip | Selected path and submission/history evidence, draft selection, outcome or warning, relevant keyboard actions. |

Target the normal SSH terminal first (80x24 or larger); retain a compact layout down to 60x18 and a resize message below it. Native terminal support, accessibility, long/wide Unicode paths, interaction efficiency and final visual grammar require real user evaluation. The initial curses view is a candidate, not a usability certification.

### Workflows and protected boundaries

| Flow | Entry and progression | Invariants |
|---|---|---|
| Monitor | Jobs -> filter/select -> details -> back; R reloads local/imported evidence; O changes snapshot source | Display snapshot timestamp and mode; an unobserved job is unknown, not finished. Never silently present a failed refresh as current data. |
| Prepare | N/2 -> Files (choose existing .com files, toggle, add path or browse another directory) -> preset or individual resource fields -> Review | Draft and selection stay in memory. No input changes, support-file writes or scheduler contact until review/confirm. Preserve the existing Gaussian/PBS validation rules. |
| Review and submit | V or Review field -> inspect exact input diff and generated PBS scripts -> S -> type SUBMIT | Bind the exact immutable prepared batch to execution. Recheck inputs before apply; no second independent preparation. Use existing receipt, guard and staging mechanisms. Do not automatically retry. Cancel/back invalidates reviewed batch; an actual attempt consumes it. |
| Presets | 3 -> select an existing preset -> return to draft | Applying is read-only. In-session editing of the preset library remains a follow-up requirement; preserve legacy -p set outside the dashboard. |
| History | 4 -> .wlog/.wulog -> filter/scroll | Do not merge historical rows into authenticated execution observations or rewrite history. |
| Recovery | 5 -> unresolved attempts -> inspect exact guard/receipt; I issues | Never infer rejection from a missing response, never clear guards automatically. Show acceptance and incomplete history independently. |

The first implemented terminal version does not query the live scheduler. Its explicit status source is a supplied PBS JSON snapshot plus local receipts. Native read-only refresh is a central future requirement, not an optional cosmetic feature. It needs the N1–N5 site evidence and authority in the I08-R02 receipt. No polling, cancellation, resubmission, native queue mutations or production installation are authorized here. The submission capability is present in software and requires an explicit user action when operated on the intended host; all development execution uses synthetic jobs and a fake scheduler.

## Architecture

```
Keyboard / terminal renderer (workstation.py)
        -> session controller and draft
        -> existing PresetManager, AttemptJournal, imported PBS status
        -> GaussianJobManager.prepare_batch -> PreparedBatch
        -> explicit review -> GaussianJobManager.execute_batch
        -> existing guarded scheduler / input apply / history engine
        -> refresh projection and display outcome
```

Keep the controller independent of curses so navigation/state can be tested without a terminal. Reuse the same validated engine for direct CLI and workstation. The UI is not a new implementation of qsub, input correction or PBS resource parsing. Curses loads only for the interactive entry point; no third-party runtime dependency. Package the fourth runtime module in the existing deterministic zip application. Keep `gf-python --dashboard` explicit initially; no-argument help and script flags retain their existing behavior. `--dashboard-demo` uses only temporary synthetic paths, snapshot and fake submission adapter; it must refuse external input paths. Native host curses availability is unverified.

## Delivery roadmap and acceptance

| Increment | Required deliverable and acceptance |
|---|---|
| W00 — product reframe | Supersede parity-only closure; specify persistent context and integrated journeys; preserve offline engine qualification. |
| W01 — vertical slice | Persistent job/compose/preset/history/recovery screens; editable resource draft, exact preview, explicit confirmation, outcome return. Fake scheduler and temporary data only. Test draft retention, non-write navigation, error paths, one-use review, terminal rendering, package and inherited regression. |
| W02 — job dashboard semantics | Obtain authorized native snapshots and site contract; qualify read-only status refresh, stable job identities, snapshot age, queue/resource/time fields where provided, active/finished/unknown views, and scalable selection/search. Keep imported mode available. No fabricated data. |
| W03 — complete interactive management | Add safe preset editing, more efficient file selection, clear actionable recovery and human-readable job detail. Review at narrow and wide terminals, with representative job counts and real user tasks. Compare task completion, keystrokes, errors and visibility, not test count alone. |
| W04 — native qualification | Verify host Python/curses, PBS/Gaussian, filesystem, accounting and authorized submission workflow. Preserve reversible side-by-side installation and direct CLI. Verify task-level usability before replacing default entry behavior. |

Prioritize the user journey over additional disconnected backend features. W01 is the current candidate. Native execution, real user usability, live refresh and in-session preset editing are not complete. Do not claim full product convergence based on passing offline tests.

## W02-R01 qualified offline projection (2026-12-04)

The current candidate supersedes the W01 display details above without changing the objective or the submission boundary. Jobs provides F-cycle All, Active, Finished, Unresolved and Review views. Review overlaps execution groups; global counts do not depend on the selected filter. Keep search and selected attempt identity when returning to Jobs/Recovery or refreshing if the row still exists. Return to All after submission so its newest result is visible. Selected context shows requested CPU/memory, queue and used walltime, wide rows add resource columns, detail retains requested/used fields and as-reported times separately. Only project supported optional fields from already correlated imported records. Never expose arbitrary environment fields or claim utilization of the entire cluster. Missing values stay unavailable; malformed values are omitted with evidence issues. Age is relative to render clock and future clocks are flagged; idle repaint is not scheduler polling. Failed reload discards previous execution observations and updates the open detail or reports unavailable evidence. Contextual controls remain visible at the supported compact width. No live status, production install, user acceptance, arbitrary-size scalability or wide-character terminal qualification claimed. See [W02-R01 receipt](receipts/2026-12-04-workstation-w02-r01.md) for all evidence and remaining gates.

## W03-R01 in-session management (2026-12-04)

Presets now opens an integrated six-field editor. A adds from the draft; E edits a selected entry; W requires SAVE; D requires DELETE with explicit index-shift warning; Enter applies the existing selected entry separately. Preserve the exact legacy file structure, all unrelated rows and supported metadata, and refuse stale or unsafe publication. Saving changes the library, not the current job draft values. No external editor required for this workflow.

Files now caches displayed rows, supports / filter, B add visible, M selected-only browsing across directories, U parent, D directory, A add path and C clear. Validate the whole bulk selection before adding, deduplicate file identities, retain separate search filters and preserve the shared reviewed-batch execution boundary. Keep job context visible. No automatic recursive enumeration or live access. This offline slice passed 152 tests, including actual packaged terminal workflows. User task efficiency, native read-only refresh/accounting, actionable recovery and intended host qualification remain open. See [W03-R01 receipt](receipts/2026-12-04-workstation-w03-r01.md).

## W03-R02 actionable recovery (2026-12-04)

Recovery lists review reasons, not inferred scheduler state. Enter shows the selected attempt's action brief and evidence. Distinguish potentially active, uncertain, conflicting and accepted-but-incomplete cases. Preserve the read-only warning in the context strip while scrolling. Recheck selected local evidence before showing guidance. Exact job-ID legacy rows are candidates, not verified unique identity; report both logs independently, duplicates, malformed rows and unavailable files. Bound reads; do not infer nonacceptance from absent rows or reconcile/clear a guard. Raw history remains available. The next operational constraint is the native read-only status/accounting and intended-host contract. See [W03-R02 receipt](receipts/2026-12-04-workstation-w03-r02.md). Complete offline candidate passed 165 tests. Human usability, actual reconciliation and native qualification remain held.

## W02-R02 explicit manual status adapter (2026-12-05)

Preserve all W03 management and recovery functions. An explicit --dashboard-pbs entry enables manually requested PBS evidence; startup remains local-only. R in Jobs requests at most 32 recent eligible unique accepted server-qualified local IDs (fresh local records for unfiltered All; visible subset for filtered views); P requests one selected eligible ID. Exclude ambiguous and unconfirmed IDs, bare IDs and routed suffixes. No whole-cluster queries or auto polling. O switches to imported evidence; clearing import returns to manual mode only when opted in. The transport uses exact arguments, no shell, 15-second timeout and bounded output. Reject nonzero/stderr/partial failed responses; project only requested IDs through the existing snapshot parser. Missing job is unknown. Keep observation provenance, original timestamp, coverage and age. Local-only refresh may retain unchanged unambiguous observed rows; invalidate changed/duplicate identities, and clear old observations on query failure. These caps and policies are candidate choices; actual site compatibility, response completeness, identity, clock, history, performance and usability require native qualification. No changes to submission or recovery authority. Final 189 distinct passing methods across split offline executions; see [receipt](receipts/2026-12-05-workstation-w02-r02.md). N1–N5 and W04 remain held.

## W04-R01 qualification evidence boundary (2026-12-05)

The runtime remains the W02-R02 candidate. W04 now includes a separate [operator preflight](../NATIVE_PREFLIGHT.md) for Python/terminal, executable identity and local syntax, explicitly selected disposable storage checks and supplied PBS snapshot shape. No scheduler process is invoked. Reports retain all native gates as HOLD; they do not authorize installation or real jobs. No runtime functionality changes. The next dependency is actual intended-site evidence and human task validation. See [W04-R01 receipt](receipts/2026-12-05-workstation-w04-r01.md).

## W04-R02 complete offline replay (2026-12-05)

No runtime change. All 28 exact source/test files were recovered and the matching standalone executable rebuilt. Uninterrupted 201-test discovery and six target contracts passed; no failures or skips. The previous complete-replay hold is closed for this offline source. Use the [operator demo acceptance guide](../DEMO_ACCEPTANCE.md) for five integrated user tasks. Keep actual human usability and native N1–N5 separate from functional evidence. See [receipt](receipts/2026-12-05-workstation-w04-r02.md).

## W03-R03 History observation contract (2026-12-05)

W03-R03 makes History a bounded read-only observation, caches filtered/wrapped rows, and shares protected file reading with Recovery. Press 4 for History, H to switch logs, R to explicitly reload, / to search. Observation time and counts distinguish missing, empty, no matches and unavailable; redraw does not re-read. Limits: 16 MiB and 100,000 rows, no live authority or mutation. Current scoped replay 157/157 (141 inherited + 16 new), 66 inherited not run; prior 207/207 belongs to W04-R02 only. Local matched 10,000-row benchmark: median 1.446675 to 0.046564 s across 20 renders; 20 to one file open/wrap. Native and user acceptance remain held. Keep History and Recovery read-only, preserve log formats, show explicit reload and provenance; never infer scheduler identity, acceptance or completion from legacy logs. See [receipt](receipts/2026-12-05-workstation-w03-r03.md).
