# HPC-tracking_manager — development instructions

## Current governing product objective — W03-R03

The author requires a persistent interactive terminal workstation with job dashboard and submission. Read [specification](docs/WORKSTATION_SPEC.md), [W03-R03 receipt](docs/receipts/2026-12-05-workstation-w03-r03.md), [current manifest](docs/evidence/w03r03-source-manifest.json) and [native guide](NATIVE_PREFLIGHT.md). Preserve W03 management/recovery, W02 bounded manual PBS observation, and W04 preflight. W03-R03 makes History a bounded read-only observation, caches filtered/wrapped rows, and shares protected file reading with Recovery. Press 4 for History, H to switch logs, R to explicitly reload, / to search. Observation time and counts distinguish missing, empty, no matches and unavailable; redraw does not re-read. Limits: 16 MiB and 100,000 rows, no live authority or mutation. Current scoped replay 157/157 (141 inherited + 16 new), 66 inherited not run; prior 207/207 belongs to W04-R02 only. Local matched 10,000-row benchmark: median 1.446675 to 0.046564 s across 20 renders; 20 to one file open/wrap. Native and user acceptance remain held. Recover the six missing files and complete regression before further closure; follow intended-site N1–N5 and operator demo acceptance. Do not manufacture convergence or authorize native operations.

## Objective
Continue the existing Bash-to-Python migration. Deliver a qualified, maintainable Python replacement for the established Gaussian/PBS submission workflow. Keep the user-facing operation simple. Do not reimplement the existing Python port from scratch.

Start at [the refactoring plan](docs/REFRACTOR_PLAN.md) and [initial handoff receipt](docs/receipts/2026-12-03-handoff.md). The original baseline is commit 02d53daf1049a52b73b99b6505a7c93487286f17. Read both `gf` and `hpc_job_submitter.py` at that commit. Use the current branch, not an assumed fresh baseline.

## Execution
- Recover the exact author-supplied Adaptive Role-Gated Development Orchestration v0.3 from authorized local/private custody (SHA-256 8e0522f9b5df3687e38c91e98cf664eae46203f2e3ab8d42b6d6277495628dd7). Do not publish the private method library in this public repository. Use source-defined procedures where recovered; record missing authority and any substitute explicitly.
- First run the offline characterization suite. Record actual environment, commands, counts, failures, and limitations. Run the target contract probes separately; they are not baseline acceptance claims.
- Interpret the Bash source, README, and existing Python features together. Preserve useful behavior and existing interfaces; do not reproduce defects simply for textual equivalence. Label each changed behavior and its evidence.
- Select one small coherent increment from the dependency frontier. Implement it with focused tests, then run affected and regression tests. Use separate reviewer reasoning; do not claim independent agents unless they actually run.
- Use the same evidence to update the requirement, implementation, test and decision records. Avoid repeating already valid work.
- Commit small, recoverable changes on this branch. Check branch head before each write; never force-push or merge into main without explicit authorization. Verify the commit and changed paths by exact readback. Maintain the plan and append receipts under docs/receipts/.
- Use standard-library Python where practical; no new dependencies unless a demonstrated need warrants them. Keep a single simple entry point. Split modules when there is a clear ownership or testability benefit, not merely to reduce line count.
- All development tests must use temporary directories, synthetic input files and fake/mocked scheduler calls. Never run real qsub, qstat, qdel, Gaussian, or edit the real user's ~/bin, presets, job inputs or logs during development. No deployment, scheduler access, or real jobs authorized.
- Do not put private conversation content, HPC credentials, real job logs, or personal data into this public repo.

## First commands
From the repository root:
```sh
python -m py_compile hpc_job_submitter.py
python -m unittest discover -s tests -v
python -m unittest discover -s tests -p 'target_contract.py' -v
```
Run the Bash characterization only on a POSIX environment with Bash and GNU-compatible sed; skip with an explicit environment reason elsewhere. A failing target probe is work to resolve, not permission to weaken the contract. Product closure requires actual replay and a separately authorized cluster acceptance gate; do not treat offline tests as proof of cluster operation.

## Current implementation frontier
Read [the latest implementation receipt](docs/receipts/2026-12-03-preparation-boundary.md) before planning. The exact-file Python baseline and first repair were executed, with 31 distinct candidate Python tests passing. Start at I03/I05, preserve the new regression suite, and do not redo the previous handoff as if no implementation existed. Full Bash and intended-host replay remain held.

## PBS checkpoint
Read [HPC-PY-I03-R01](docs/receipts/2026-12-03-pbs-isolation.md). The new pbs_job.py module and exact extracted manager bridge have 8+3 scoped passing tests; the full candidate suite is not rerun. Replay the complete candidate and then address I05 scheduler outcome/receipts and I06. Keep both Python files together. Do not treat the earlier 31 passes as results on this new candidate.

## Submission outcome checkpoint
Read [HPC-PY-I05-R01](docs/receipts/2026-12-03-submission-outcomes.md). New submission.py handles guarded attempts, acceptance and legacy-history projection, with 13 component and 6 exact-extracted-manager checks passing. Full integrated suite remains HOLD; do not add predecessor pass counts to this result. Keep all three Python files together. Next recover and replay the full candidate, close remaining contract risks and I06 installation. No automatic retry or native HPC operation; see receipt for manual reconciliation and limits.

## Current frontier — I06
Read [HPC-PY-I06-R01](docs/receipts/2026-12-03-integrated-packaging.md) first. This supersedes the earlier historical replay holds for the exact offline candidate: 56 inherited discovery + 6 target passed before changes; 70 discovery + 6 target passed on the final candidate. Three artifact-copy failures were reproduced and corrected. The standard-library standalone gf-python builder and rollback passed seven additional controls. Use the raw evidence and exact file manifest. Do not re-run unchanged tests to manufacture convergence. Next: close material operational risks and recover site contracts, then separately authorized native qualification. Keep the legacy command and existing user state unchanged; R10 tracking scope remains open. No actual HPC installation/submission or native acceptance.

## Current frontier — I09
Read [HPC-PY-I09-R01](docs/receipts/2026-12-03-input-recovery.md) first. Current exact candidate: 91 discovery + 6 target tests passed. Atomic input publication and read-only submission evidence inspection are implemented; original negative controls and full logs are retained. No automatic guard clearance, live queries or retries. Recover intended site contracts and R10/I08 execution tracking scope before extending live functionality; qualify native filesystem/Python and operator-confirmed reconciliation. No production merge or installation.

## Current frontier — I08
Read [HPC-PY-I08-R01](docs/receipts/2026-12-04-execution-status.md). Offline imported PBS JSON status correlation implemented and 44 focused controls passed (16 new, 28 inherited). Recover the remaining inherited tests and run full regression on this exact candidate. Obtain authorized native site fixtures and qualify identity/retention/clock semantics before any live queries or reconciliation. No automatic guard clearance, live scheduler access, production installation or merge.

## Current frontier — I08-R02
Read [HPC-PY-I08-R02](docs/receipts/2026-12-04-i08-integrated-qualification.md) first. Full I08 parent replay 113/113 PASS plus 3/3 separate public-format controls; runtime unchanged. Use the [exact source/test manifest](docs/evidence/i08-r02-source-manifest.json) to avoid repeated file recovery. The full offline regression hold is resolved for this runtime. Next limiting work is intended-cluster qualification, N1–N5 in the receipt. Do not add speculative features or rerun unchanged tests to manufacture convergence. Native queries, submission, installation, guard release and production merge remain unauthorized.
