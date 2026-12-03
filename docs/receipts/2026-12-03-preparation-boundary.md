# HPC-PY-I01-R01 — preparation boundary and input/CLI qualification

Date: 2026-12-03. Parent: 5dd485b8d07929d33f26c08bd2de51cb5332e7f1. Scope: I00 Python replay, I01 preparation/confirmation, scoped I02 single-step Gaussian correction, scoped I04 settings and CLI. No production merge, HPC access, deployment, or user acceptance.

## Recovery, authority and selection

The prior checkout failure was resolved by transferring the connector-returned Python source and existing test files into an isolated local workspace, then checking the exact Git blob identities. Direct GitHub DNS remains unavailable; push-event workflow run list was empty. Source: hpc_job_submitter.py 345bf369c3a7763a1369241387e74db58177edae; tests/test_characterization.py 85b4297a737146f498898ea98de20f624370425f; tests/target_contract.py 84e5f79ac27b62cad458f60217dad4ca609d55fc. All matched locally. The Bash source remains remote and unmodified; its stub test was not executed in this round.

Current author attachment hash: 8e0522f9b5df3687e38c91e98cf664eae46203f2e3ab8d42b6d6277495628dd7. Recovered original RVR_CALR (blob 4eeaff49c79389fc15cccc3f100e63b0e550631e) and CALR_ROUTE (fb51e3418ac0eca7481a96264c7b7b1811264753) at the previously indexed documentation checkpoint 77ef8f1e0573bff5c442692518de0171d0cca980. Applied RVR baseline, requirement mapping, matched NO_CHANGE, discriminating tests, selection of minimal repair, execution, adversarial probes and repair/persistence subset. No complete CALR_ROUTE representation selection or 10-round convergence claimed. Standalone method authority remains partial. One assistant performed all roles, not independent agents.

Alternatives: A0 unchanged port; A1 isolate read-only preparation, retain service interfaces and tighten scoped transformations; A2 rewrite into new package now. A0 fails five target contracts; A2 adds migration and regression cost without a demonstrated need. A1 chosen. No numerical lifecycle-cost estimate. The refactoring retains existing CLI aliases, preset order and logs; extends grouped short flags and validation.

## Implementation and decisions

- PreparedInput snapshots the original and exact proposed bytes. Read-only preparation occurs for the requested set before applying any job. Dry-run prints the proposed diff and command; no prompt or persistent write. Refusal and EOF do not apply changes. Detect changed input before application.
- Help, preset listing and log lookup do not initialize support files. Missing presets are read from the default template; explicit preset editing alone may create the preset file.
- Correct exact Link 0 mem/nprocshared/chk directives, preserve all other bytes, and replace an existing supported MaxDisk assignment in the route only. Keep absent MaxDisk absent as in the documented Bash contract. The conservative single-step scope rejects Link1, duplicate target directives and unsupported MaxDisk assignments with a no-correction escape. These are inferred engineering policies, not historic author acceptance.
- Reject nonpositive resources, invalid queue/version tokens and malformed walltime before preparation. Group short flags and preserve interspersed flags, long aliases and ordered presets. Preset editing must be a separate command.
- Keep PBSScriptManager's legacy update interface and add read-only render. Actual approved submission still uses shared .rng and original stem command; per-job isolation and the actual batch filename contract remain unresolved. No claim of atomic input replacement or concurrency-safe submission. Failed qsub exit/empty output and dual-log consistency require I05.
- Exact candidate Python blob: 4d6b5fc5385c1f5bec292a47d8fb13b2190f3f1c. Exact new regression file blob: 71137164e8e2b2c4c6bf73ca9a624ac78b266bcd.

## Executed evidence

Environment: isolated Linux container, Python 3.13.5; standard library; no real qsub installed or used. Synthetic inputs/temp directories and fake scheduler. Exact source and test identities above. Test commands:
```sh
python -m py_compile hpc_job_submitter.py
PYTHONPATH=.:tests python -m unittest -v test_characterization.BaselineTests
python -m unittest discover -s tests -p target_contract.py -v
PYTHONPATH=.:tests python -m unittest -v test_safe_preparation
```
Baseline Python characterization: 12/12 PASS (0.028s). Baseline target: 1/6 PASS, five failures (0.817s): dry-run modifies input/template; grouped flags lose force; help creates bin; MaxDisk appended after scientific input; refusal modifies input/template. Dry-run-not-log passed. These are actual observed failures, not predicted results. Baseline emitted UTC deprecation warnings.

Candidate: compile PASS; unchanged Python characterization 12/12 PASS (0.023s); unchanged target contract 6/6 PASS (0.865s); new preparation regression tests 13/13 PASS (4.204s). Total 31 distinct Python tests PASS on this candidate. No independent review or ten clean rounds. See evidence extract in this receipt; full local logs were not uploaded. Test timings are local observations, not benchmarks.

Adversarial tests: ambiguous input/no-correction, CRLF and arbitrary scientific bytes, concurrent external edit during review, dry-run with interactive flag, EOF, fresh HOME, grouped flags, invalid settings, invalid editor combinations, later malformed/missing file, route MaxDisk absence, approved proposed-content application. New regression tests and unchanged negative baseline probes are retained.

## Gates and remaining frontier

G00 source identity PASS_SCOPED for replayed files; method authority partial. G01-G05 scoped interpretation/design. G06/G09 PASS_SCOPED for the 31 executed Python tests; G07/G08/G13-G15 HOLD outside this scope; G10/G11 evidence and learning recorded; no convergence claim. G16 conditional on exact commit/readback and current default index. G17 PASS_SCOPED for exact-file local Python replay; full checkout, Bash differential, native method authority, intended HPC/OpenCode host and CI replay remain HOLD. The previous NOT_RUN receipt remains historically correct.

Next required: I03 immutable per-job PBS render, filename/workdir and fake batch execution; I05 explicit accepted/failed/uncertain receipts and exit status; I02 remaining multi-step/recovery and atomic-write decisions; I04 preset malformed-row/index policy; I06 installation and end-to-end; I07 live site qualification held. R10 execution tracking still scope-dependent. Do not repeat the completed Python baseline unless source or contract changes. Use the retained negative controls.
