# Python migration — specification, development frontier and acceptance

## Governing product objective update — 2026-12-04

The author explicitly requests a persistent interactive terminal workstation: job dashboard, integrated submission and continuous contextual navigation. The preceding migration is its engine, not the complete product. [Workstation specification W00–W04](WORKSTATION_SPEC.md) is now the controlling interaction and delivery roadmap. Historical R01–R11 and native N1–N5 remain protected constraints; the former parity-only closure decision no longer establishes product readiness. W01 is implemented and passed 128 offline tests. Native read-only status and user-task qualification remain open. No live operations authorized.

## Scope and source authority

Objective: finish the refactoring of the existing Bash helper into a Python tool that preserves the intended Gaussian/PBS submission and history workflow, can be tested offline, and is straightforward to maintain and install. Existing Python enhancements are part of the preservation scope. Current authorization is for offline development and OpenCode handoff, not HPC deployment or new live operations.

Baseline: [02d53daf1049a52b73b99b6505a7c93487286f17](https://github.com/g-damilano/HPC-tracking_manager/commit/02d53daf1049a52b73b99b6505a7c93487286f17); previous [PR #1](https://github.com/g-damilano/HPC-tracking_manager/pull/1) merged 2025-10-05. Source identities:
- `gf`: a6d24800b0478aab3a0b88c5b9768326699f7bbd
- `hpc_job_submitter.py`: 345bf369c3a7763a1369241387e74db58177edae
- `README.md`: 12078e1417bb2626c41ff17dfbe43c814528f20a

Authority: executable source establishes observed behavior; README and help establish documented behavior; neither establishes the intended resolution of every conflict. Use existing working behavior as the NO_CHANGE comparator. The following new target behaviors are proposed engineering requirements, not historical user acceptance.

## Functional coverage ledger

Status in this snapshot: implemented means present in source; no test execution is claimed. Use these IDs in future receipts.

| ID | Capability | Existing source owner | State / next discriminating test |
|---|---|---|---|
| R01 | Defaults, short and long flags, options before/after files | SubmitSettings, GaussianJobCLI | Source present. Freeze defaults; compare actual Bash and README. Test ordered preset overrides, grouped short flags, missing/invalid values, -- and help. |
| R02 | Memory/disk units and resources | UnitParser, SubmitSettings | Decimal GB=1000 MB; default 47988 MB; Gaussian memory floor(75%). Reject invalid/nonpositive values; decide walltime validation and upper bounds using evidence. |
| R03 | Six-field presets, show/set/load | Preset, PresetManager | Preserve file compatibility and stable 1-based selection; test malformed rows, comments, editor invocation and invalid index. |
| R04 | Gaussian input preparation | GaussianInputCorrector | Preserve scientific content outside targeted directives, line endings where possible, and input bytes on no-correction. Test missing/case-varied/exact keys, whitespace, duplicate keys, route, Link1 and checkpoint cases. Do not silently change multi-step semantics. |
| R05 | PBS configuration and PUBLIC queue | PBSScriptManager, DEFAULT_SCRIPT_TEMPLATE | Preserve resource requests, queue omission and module behavior; render per invocation/job without shared mutable script state. Validate directives before first executable line and preserve custom site templates. |
| R06 | Submit one or more valid .com jobs | GaussianJobManager, PBSScheduler | Test exact argv, 15-character name, explicit priority only, paths incl. nested filenames, missing input, success/failure/ambiguous outcome and multi-job policy. |
| R07 | Dry-run, quiet, prompt, refusal | GaussianJobCLI, GaussianJobManager | Proposed: dry-run/help read-only; refusal leaves original input unchanged. No live calls during dry-run. Preview proposed changes, not already mutated inputs. Keep quiet submission available. |
| R08 | Submission history and log lookup | JobLogger | Preserve existing .wlog/.wulog format and location (source: ~/bin); test exact successful receipt, failure, empty output, both logs, legacy ID lookup and write error. Never resubmit automatically after uncertain scheduler acceptance. |
| R09 | Batch execution and file staging | DEFAULT_SCRIPT_TEMPLATE | Prove input variable-to-file contract in a fake work directory. Test module invocation, checkpoint restore, .chk/.wfx copy-back, paths and failure propagation. Keep shell where PBS requires a shell job script; do not migrate the cluster runtime blindly. |
| R10 | Job execution tracking | README description; JobLogger | Submission history exists; no scheduler status query found. Recover original intended tracking scope before implementing qstat/status, cancellation, or accounting. Any new live access is held. |
| R11 | Python installation and entry point | README, build_app, entry_point | Document simple POSIX Python launch/installation alongside legacy gf; preserve backwards compatibility; decide Python version from host evidence. No real installation during development. |

## Source observations and conflict register

| ID | Observed behavior | Interpretation / action |
|---|---|---|
| C01 | Python process_jobs calls prepare_environment and correct before checking dry_run or confirmation. build_app initializes real support files even for help. | Separate plan from apply; characterize then eliminate unexpected writes. Do not rely on --dry-run as safe on the baseline. |
| C02 | Both Python and Bash pass extensionless in=; the default batch script invokes g09 with the raw variable. Python Path.stem also removes parent components. | Verify the actual input, scheduler argument, batch-side file path and copy-back convention together. No assumption about Gaussian filename fallback. |
| C03 | Python matches directives by startswith; appends maxdisk as a standalone line when absent. Bash replaces existing maxdisk=...B text and inserts missing mem/nprocshared, but not missing chk. | A route/directive-aware corrector must preserve scientific payload and characterize policy for absent chk, maxdisk, duplicate keys and Link1. Refuse unsupported structures clearly rather than guess. |
| C04 | Shared ~/bin/.rng is edited in place; if queue or module lines are absent the insertion logic can append or insert by fixed offset. Gaussian version None retains prior template value. | Prove deterministic per-job render from a captured template, retain site-specific settings, avoid persistent cross-invocation resource bleed. |
| C05 | Bash tests [[ $FRC=1 ]] (one nonempty word), so priority branch is not a valid specification of intent. Python honors explicit force_priority. | Preserve intended flag-controlled priority, not the Bash defect; verify with stub. |
| C06 | Bash getopts stops at positional arguments while README demonstrates options after filename; Bash extension fallback resets all remaining args. Python accepts interspersed flags but ignores remainder of grouped boolean short flags. | Preserve the Python improvement; test short clusters and multiple files. Distinguish Bash quirks from desired CLI. |
| C07 | Bash help says eight cores but actual default is 12; default preset is 48000MB while default settings are 47988MB. README says logs in ~/ but source uses ~/bin. Bash numeric preset indexing and GB memory assignment disagree with displayed preset semantics. | Treat source defaults and existing files as baseline; correct docs and distinguish default from preset. Do not renumber user presets silently. |
| C08 | Python qsub success currently means exit code 0; output may be empty or stderr. process_jobs continues on failure and entry point does not propagate aggregate failure status. Two separate append calls can diverge. | Define accepted/failed/uncertain states, exact history behavior and exit status; no blind retry on unknown acceptance. |
| C09 | Existing module provides an ABC scheduler seam, immutable settings and focused services in a single file. | Reuse these. No framework, database, GUI, Slurm adapter or generic orchestration platform until required. |

## Intended architecture and seams (proposal, refine from tests)

```text
CLI/options + presets -> validated settings + resolved files
                                   |
                            pure JobPlan
             (input transformation, PBS content, argv, preview)
                                   |
                   dry-run / review / explicit apply
                                   |
          isolated staging + scheduler adapter -> submission receipt
                                   |
                        compatibility history/logging
                                   |
                  optional later status query adapter
```

Separate read-only discovery/rendering from side effects. Retain the current dataclasses, CLI flags and service boundaries initially. Prefer immutable job plans and explicit dependency injection for paths, clock and scheduler. A scheduler submission needs a validated actual filename and deterministic workdir; script lifetime and cleanup must account for site PBS behavior. Keep custom local template/presets/history unchanged unless a user-authorized operation edits them. If atomic input replacement or per-job scripts change file permissions, symlink handling, encoding or site conventions, test and document it before promotion.

## Ordered work and parallel lanes

| Increment | Priority / dependencies | Implementation and evidence |
|---|---|---|
| I00 Handoff | Now | Read baseline, run characterization tests (including safe Bash stub), run target probes and record actual output; recover source authority and host constraints. Resolve any incorrect test assumptions before editing production. |
| I01 Safety boundary | Highest; I00 | Make CLI help and dry-run read-only. Validate all inputs before side effects, render preview and check refusal before applying; use temporary fixtures; prove no scheduler or file writes in non-apply flows. |
| I02 Gaussian correction | After I00; can develop pure functions independently of I03 | Characterize Link 0 and route syntax, exact key matching, memory/cores/checkpoint, maxdisk, line endings, missing/duplicate/Link1 inputs, no-correction. Use synthetic representative files; retain exact input outside intended changes. |
| I03 PBS/job plan | After I00; independent pure render tests vs I02 | Resolve actual input path/stem protocol, resource directives, queue PUBLIC, Gaussian version, site template and per-job script isolation. Fake PBS execution and fixture-based copy-back tests. Integrate with I01. |
| I04 CLI & settings | After I00; independent parser lane | Defaults, ordered flags/presets, grouped flags, validation, editor/read-only help/log operations; align documentation. Keep stable flags. |
| I05 Scheduler/receipts | After I01/I03; logger unit tests independent | Explicit submit outcome, exit code, no duplicate submission on uncertain outcome, log consistency, multi-job policy, command capture. Keep legacy logs readable. |
| I06 Integration/installation | I01-I05 | End-to-end fake scheduler through CLI and batch staging. Test clean temporary HOME, existing user templates and presets, path quoting, failure paths. Document supported Python and installation/rollback. |
| I07 HPC qualification | Held; requires user-provided site and authorization | Check actual PBS dialect/modules, environment, Gaussian executable/input convention, account policies and minimal authorized job. No real submission until explicit authorization. |
| I08 Tracking expansion | Later; recover intent | Determine whether status tracking, qstat/history reconciliation or additional schedulers are actually required. No speculative features. |

Parallel work should use separate worktrees or branches and disjoint ownership: input transform, PBS render, CLI and logging. Coordinate through a small JobPlan/interface contract before integrating. Do not spend tokens on repeated whole-repo audits. Re-run impacted tests plus the regression suite at each integration. If parallel workers unavailable, execute those lanes sequentially and label the limitation.

## Validation and convergence

Baseline suite: `python -m unittest discover -s tests -v`. Target probes: `python -m unittest discover -s tests -p 'target_contract.py' -v`. Run on Python 3 and record exact version. Bash differential tests run only in isolated POSIX temp directories with fake qsub. Record skipped tests as such, not pass. Use candidate tests before changing production; preserve failed evidence. Add controls that distinguish old behavior from new behavior and failure from success. Require explicit tests for each supported R01-R09/R11 claim; R10 scope unresolved. No test-count percentage alone demonstrates compatibility.

At each iteration: recover source/authority; choose the limiting requirement; compare NO_CHANGE vs minimal repair; implement; test; challenge against original intent; record failure origin and learning; commit and exact-readback; rank remaining work. Apply the source-defined method when available; use ordinary engineering reasoning and explicitly mark substitution otherwise. Do not claim independent reviewers or native method certification without evidence. Apply the attached v0.3 gates G00-G17 proportionately; do not manufacture ten clean rounds. Close only the declared increment, never the entire migration by passing offline tests.

Required before offline migration readiness: no unexpected non-apply writes, preserved scientific inputs, correct batch filename/resources and fake scheduler/receipt behavior, legacy CLI/preset/log compatibility, failure reporting, verified replay and documentation. Live acceptance is separate and held. Optional later: other schedulers, GUI, packaging improvements beyond the simple install, status tracking beyond recovered scope.

## Persistence
Keep the source on the owner branch, tests and fixtures in the repo, and append scoped evidence to docs/receipts/. Include commit/path, exact source and method authority, changed requirements, test commands/environment and actual results, failed experiments, blocker, next action. Verify exact remote readback. No private source or live data in the public repo.

## Latest implementation checkpoint — 2026-12-03

See [HPC-PY-I01-R01](receipts/2026-12-03-preparation-boundary.md). I00 Python baseline executed (12/12 characterization; 1/6 target); I01 and scoped I02/I04 implemented and tested (12/12 characterization, 6/6 target, 13/13 new adversarial probes). I03 and I05 are the next critical path, with complete Bash and intended-host replay held. This is a scoped Python qualification, not full migration acceptance. The original plan above records the original handoff state.

## I03 checkpoint
See [HPC-PY-I03-R01](receipts/2026-12-03-pbs-isolation.md). Per-job PBS planning and isolated staging are implemented, with 8 component and 3 exact-class bridge tests passing. Full integrated suite and native host remain HOLD. The next required frontier is complete candidate replay and I05 scheduler outcome/history, followed by I06. Retain the single launcher plus companion pbs_job.py. The stock runtime and custom-template limitations are in the receipt.

## I05 checkpoint
See [HPC-PY-I05-R01](receipts/2026-12-03-submission-outcomes.md). Scheduler outcomes, durable per-attempt receipts and unresolved-path guards are implemented; 19 focused controls passed (13 component, 6 extracted manager bridge). Full candidate replay and intended-host qualification remain held. Next: full regression and Bash replay, remaining input/site/reconciliation decisions, I06 installation and rollback. Keep the launcher with pbs_job.py and submission.py. Legacy logs are projections; accepted does not mean the calculation completed. No live submissions or automatic retry of uncertain outcomes.

## I06 checkpoint
See [HPC-PY-I06-R01](receipts/2026-12-03-integrated-packaging.md) and [full replay evidence](evidence/2026-12-03-i06-replay.txt). The full inherited source/test set was exactly recovered, including Bash, and passed all 62 tests. Three artifact-copy faults were reproduced and repaired. A standalone side-by-side gf-python build and SHA-256-checked rollback are implemented. The final complete candidate passed 76 tests (70 discovery, 6 target). This supersedes earlier fragment-only evidence for this exact offline candidate. Live site qualification remains HOLD; the additional hashing/copy I/O is unmeasured, the input-apply write is non-atomic and reconciliation remains manual. Next recover native site contracts and qualify the intended operational scope without assuming full method convergence. Execution-status tracking beyond submission acceptance remains R10/I08 scope-dependent.

## I09 operational-safety checkpoint
See [HPC-PY-I09-R01](receipts/2026-12-03-input-recovery.md). Full exact offline candidate passes 97 tests (76 inherited, 12 new atomic-input, 9 local inspection). Staged replacement, stable identity, metadata checks and duplicate-batch rejection address observed failures; the new --attempts/--pending/--attempt commands support read-only evidence recovery without inferring live job state. I09 is separate from I08 actual tracking. Full native qualification, operator-confirmed reconciliation and site accounting remain HOLD. Review the documented limits before expanding scope.

## I08 execution-status checkpoint
See [HPC-PY-I08-R01](receipts/2026-12-04-execution-status.md). R10 now has an offline imported PBS snapshot correlation interface (--status FILE), explicitly distinct from live observation or authenticated identity. 16 new and 28 inherited focused tests passed; full inherited suite remains HOLD on this candidate. No new dependency or storage change; legacy history import, native site and operator-confirmed reconciliation remain open. Preserve prior evidence as historical rather than current acceptance.

## I08-R02 complete offline qualification
See [HPC-PY-I08-R02](receipts/2026-12-04-i08-integrated-qualification.md). All 17 inherited runtime/test files recovered exactly; 113/113 complete parent tests passed and three new public-format controls passed separately on unchanged runtime. This closes the prior complete offline replay hold. Public sources corroborate selected format/state behavior only, not identity or actual site semantics. Exact manifest and raw evidence retained. Next required: intended native host/site evidence and operator-confirmed accounting/guard reconciliation according to N1–N5. Do not expand the runtime without evidence of a material need.

## W02-R01 dashboard projection checkpoint
See [HPC-WS-W02-R01](receipts/2026-12-04-workstation-w02-r01.md). The product objective remains the integrated terminal workstation in WORKSTATION_SPEC.md. Imported-evidence resource projection, five status views, persistent selection, refresh-safe detail and snapshot-age display are implemented. Full offline candidate regression: 138/138; retain intermediate failed tests. W02 native site/identity/accounting and live read-only refresh remain held. Next independent increment W03: safe in-session preset editing and task-level file-selection refinement. Preserve I08-R02 N1–N5 and all previous protected functionality.

## W03-R01 interactive management checkpoint
See [HPC-WS-W03-R01](receipts/2026-12-04-workstation-w03-r01.md). In-session confirmed preset create/edit/delete/apply, preserved legacy format, stale-library checks, filtered batch input selection and cross-directory selected-only view are implemented. Complete exact-candidate replay 152/152, including real packaged terminal replay. W03 actionable recovery/detail and task-level usability remain open; the limiting operational requirement is authorized native read-only status/accounting and N1–N5. No live operation authorized. Preserve prior engine and guard constraints.

## W03-R02 recovery workflow checkpoint
See [HPC-WS-W03-R02](receipts/2026-12-04-workstation-w03-r02.md). Preserve W03-R01 management. Read-only review reason, actionable detail and exact-ID legacy-log candidate comparison implemented, with stale-evidence refusal and persistent recovery warning. Complete candidate replay 165/165, including extended actual packaged terminal session. Native live status, accounting/identity, actual guard/history reconciliation and human task acceptance remain open. Next prioritize authorized native evidence or a fake-transport opt-in adapter, then W04; no live operation authorized.

## W02-R02 checkpoint
See [HPC-WS-W02-R02](receipts/2026-12-05-workstation-w02-r02.md). W03 was already implemented in the current parent; preserve it. Manual bounded PBS status adapter and dashboard integration implemented, tested only with fake transports. 189 distinct final methods passed across interrupted discovery and separate terminal/target replays. Next qualify intended site and user tasks under N1–N5/W04; no live action authorized.

## W04-R01 preflight checkpoint
See [HPC-WS-W04-R01](receipts/2026-12-05-workstation-w04-r01.md) and [operator guide](../NATIVE_PREFLIGHT.md). W02-R02 runtime and inherited tests unchanged; independent no-scheduler native preflight implemented and 18 focused controls passed. Prior 189 distinct split-run controls are not new execution evidence. N1–N5 and actual user/host acceptance remain held. Obtain intended site evidence rather than expanding disconnected features.

## W04-R02 exact replay checkpoint
See [HPC-WS-W04-R02](receipts/2026-12-05-workstation-w04-r02.md). Complete current local materialization, matching executable and uninterrupted integrated offline regression resolved: 207/207 including preflight and actual packaged terminal tests. No runtime change. The current source and evidence manifest support recovery; the operator demo acceptance guide supports human evaluation. Intended host, N1–N5 and actual human task acceptance remain held. Do not create new features or repeat qualification without new evidence.

## W03-R03 history checkpoint
W03-R03 makes History a bounded read-only observation, caches filtered/wrapped rows, and shares protected file reading with Recovery. Press 4 for History, H to switch logs, R to explicitly reload, / to search. Observation time and counts distinguish missing, empty, no matches and unavailable; redraw does not re-read. Limits: 16 MiB and 100,000 rows, no live authority or mutation. Current scoped replay 157/157 (141 inherited + 16 new), 66 inherited not run; prior 207/207 belongs to W04-R02 only. Local matched 10,000-row benchmark: median 1.446675 to 0.046564 s across 20 renders; 20 to one file open/wrap. Native and user acceptance remain held. See [receipt](receipts/2026-12-05-workstation-w03-r03.md). Next recover missing inherited files, run complete exact-candidate regression and obtain actual user/native evidence; no unrelated feature expansion.
