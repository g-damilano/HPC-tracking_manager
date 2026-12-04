# HPC-PY-I08-R01 — Offline execution-status correlation

Date: 2026-12-04. Parent: 49bf0b09712d61625c031d60bd2de2c36a013dc9. Scope R10/I08, read-only offline observation. No deployment, live scheduler queries, guard release, retry, history rewrite, or production merge.

## Authority and decision

The repeated author directive v0.3 is unchanged (SHA-256 8e0522f9b5df3687e38c91e98cf664eae46203f2e3ab8d42b6d6277495628dd7). Recover the previous I09 receipt and preserve its submission and recovery contracts. The original README explicitly includes tracking execution; the Bash baseline does not supply authenticated execution accounting. Select imported PBS JSON evidence as the smallest safe extension, rather than leaving R10 entirely absent or adding a live scheduler dependency before site qualification. This is an inferred implementation decision, not confirmation of the user's site requirements. Public technical references: https://github.com/openpbs/openpbs/blob/master/doc/man1/qstat.1B and https://github.com/openpbs/openpbs/blob/master/src/include/job.h (consulted for JSON format and state semantics; master is mutable). Real site fixtures and dialect remain unknown.

Recovered original RVR_CALR authority at the I01 locator (blob 4eeaff49c79389fc15cccc3f100e63b0e550631e); method custody index at the same documentation checkpoint 77ef8f1e0573bff5c442692518de0171d0cca980 (blob dcc9f0f6ca602f9d99673d026b812085a97a3119); CALR_ROUTE original as previously recovered. Consulted KICE integrated candidate at FigureInfrastructure commit 887b304b5fe7a22bb1a746a8ffd43bc335fcb6be (blob b63c507405a38c73a68d2b983bd4d70590bd9040), not deployed authority. Applied source-informed bounded selection, NO_CHANGE, discriminating controls and scoped regression under v0.3. Standalone CALR/INTERPRET/AKSA/DoE/INCREMENTAL authority remains unresolved; ordinary engineering substitutes, no native certification. Same assistant performed roles sequentially. No private method source or conversation published. Project memory ledger checked; no matching project ID recovered.

## Implemented contract

- Separate --status PBS_JSON_FILE command. Read local attempt journal and a supplied, regular JSON snapshot (32 MiB cap); do not execute any scheduler or Gaussian command. Preserve snapshot timestamp, server, version and raw SHA-256. Validate envelope, reject duplicate JSON keys and nonstandard constants. Do not expose unrelated job data.
- Correlate unique accepted local receipts by exact server-qualified job ID. Bare IDs, duplicate local IDs, missing jobs, pre-attempt snapshots and contradictory numeric creation times do not acquire a positive execution state. Exact-ID-only correlation is not verified job identity; imported evidence may be old or unauthenticated.
- Separate PBS queued/running/held/waiting/suspended/exiting/transit/moved/array states from submission acceptance. F with valid exit status yields finished_zero_exit or finished_nonzero_exit, not scientific success. Missing status, array parent outcome and contradictory zero exit/terminal substate stay unresolved. X remains finished_or_deleted, not proof of success.
- Preserve history/guard state and propagate inspection issues. Exit 0 means structurally successful report, not completed jobs; exit 1 invalid request/input; exit 2 report issues. No automatic reconciliation or retry. Legacy text logs lack sufficient identity/timestamp evidence for this correlation and are not imported. Existing CLI, builder, PBS runner and journal storage format remain unchanged.

## Recovery and evidence

Direct checkout remains blocked by hostname resolution. Recovered three exact inherited runtime files from I09 standalone executable SHA-256 70ce09e3a081261b0ea10653ea98f687748956dd95df4e5637715935b54a94a3, verified against the parent tree. Recovered builder and three implicated test files from connector and verified their hashes. The remaining test source was not materialized as a complete checkout in this round; no claim of all 97 inherited tests replayed. No live cluster data used.

NO_CHANGE packaged predecessor returns 1 with Unknown option --status; new candidate reads the synthetic snapshot and returns 0. Neither invokes sentinel scheduler executables nor creates local HOME state. Initial 14 new controls passed; expanded to 16 including size/file type and packaged invocation; final focused discovery 44/44 passed, consisting of 16 new and 28 inherited (13 submission, 9 inspection, 6 integration). The other 69 predecessor tests are not rerun. Python 3.13.5, Linux, no live scheduler. Compile and standalone build succeeded. Final test log 44 tests in 5.583s (not a benchmark); SHA-256 153fe147caa6fbac2d241a24ec2f26199f8682214e8d110d4f1b5b24f439fd1f. Retain raw logs in [archive](../evidence/i08-raw-logs.tar.gz), Git blob 74460b7c98d9f369d4e0da180120a927699056e9, SHA-256 0d3190094ca3ccb8674262a69bc9bc5b0897c344317b05e53cbd221f1bd52c19.

Exact tested file blobs:
- hpc_job_submitter.py f528a6374af9160f7a7984b7faafaff232d43c68
- submission.py 13123f3375081344a1385a4a22b0e50d9fa1b942
- tests/test_execution_snapshot.py 60fcfa329b73cba1476e42d9d4ef6579acc95261
- pbs_job.py 3d1ef91c0b94f9a198451c6b85273ed7345e235a
- build_gf.py 315a4aba5b4844f6bbfe7422519913db32052f57
- tests/test_submission.py 20ab3e8d6b88f189709612ab6fa0d90851806366
- tests/test_attempt_inspection.py e269ed77bec7a94a7f8dbbb0c16f5ceca5a5f873
- tests/test_submission_integration.py 61de1fd8162b216f7bfd08dd58234a96b28f3c40

Standalone build SHA-256 dad0b89bc5b575200e063649edf07b2654d2bc780abafce74fd2127c05b9cc23 (78941 bytes), derived using unchanged build_gf.py. Reproduce from clean checkout: python -m py_compile hpc_job_submitter.py submission.py pbs_job.py build_gf.py; python -m unittest discover -s tests -v; python -m unittest discover -s tests -p target_contract.py -v; python build_gf.py build --directory dist. Focused suite can be reproduced by selecting the four named test files in a temporary isolated source directory. Extract evidence archive into a fresh directory. Do not infer full regression success from focused replay.

## Gate and frontier

G00 source identities scoped verified, method authority partial. G06/G08/G09/G13 scoped PASS on 44 controls, full regression HOLD. G10/G11 retain exact test outputs, comparator observation and limits. G14 local package exercised, intended-host access unverified. G16 requires committed source/tests/logs and current default discovery pointer with exact readback. G17 focused exact-source replay scoped PASS, full regression/native site and method custody HOLD. No convergence streak or production acceptance. Next required: full regression on current candidate; obtain authorized anonymized native PBS status/accounting fixtures and actual identity/retention/clock semantics; qualify the intended host, then determine operator-confirmed reconciliation and any separately authorized live queries. Do not equate missing snapshots or scheduler zero exit with completion of scientific work. No additional scheduler, GUI, automatic polling, or guard release required by this increment.
