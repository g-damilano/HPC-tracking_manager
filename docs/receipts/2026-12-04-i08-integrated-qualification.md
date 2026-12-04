# HPC-PY-I08-R02 — Complete offline replay and public PBS format checks

Date: 2026-12-04. Parent: 852df1899e96bd43e8a087cdbe07f24671099561. Scope: I08/R10 offline qualification; preserve all runtime behavior. No deployment, live scheduler query, production merge, guard release, or automatic retry.

## Authority, recovery, and selection

Author-supplied Adaptive Role-Gated v0.3 attachment SHA-256: 8e0522f9b5df3687e38c91e98cf664eae46203f2e3ab8d42b6d6277495628dd7, unchanged. Current project entry point and I08-R01 receipt recovered. Method authority remains partial at the previously recovered original RVR_CALR/CALR_ROUTE locators and KICE candidate; full standalone CALR, INTERPRET, AKSA, DoE and INCREMENTAL authority has not been established. Apply exact source recovery, the previously held complete regression, source-grounded format projections, and scoped acceptance. These are bounded engineering operations, not a certification of native method execution or independent-agent validation. No full convergence claim. No new project memory ID assigned.

The prior full-suite hold was caused by missing local test files, not a demonstrated runtime failure. Reused the verified I08 workspace and recovered the other nine files through the authorized GitHub connector, including the unchanged Bash reference. All 17 inherited source and test Git blobs matched parent before execution. No repeated failed direct checkout. All runtime source, Bash, builder and inherited tests remain byte-identical to parent. Select NO_CHANGE for runtime because full replay passes and there is no new site-specific evidence warranting a code change. A reusable exact-source ZIP recovery capsule avoids repeating this manual transfer when it is available in the next environment; it does not replace the repository as authority.

## Executed evidence

Environment: Linux, Python 3.13.5, GNU Bash 5.2.37, GNU sed 4.9. Standard-library Python only. Isolated temporary HOME; fake or mocked HPC commands. No real PBS server or Gaussian execution.

- Compile all four Python modules: PASS.
- Full inherited discovery on exact parent: 107/107 passed, 10.617 s.
- Separate target-contract suite: 6/6 passed, 0.842 s.
- Total complete parent replay: 113/113, no failures or skips (97 previously established tests plus 16 execution-snapshot tests).
- New test-only coverage: 3/3 passed, 0.022 s, on the unchanged runtime. No assertion or runtime modification after the full run. The combined evidence therefore covers 116 distinct tests; 113 were in the full parent replay and three in a separate targeted run. Do not represent this as a single 116-test invocation or ten-round convergence.

Public-source controls in tests/test_public_pbs_format.py: (1) documented qstat(1B) JSON envelope and queued state, (2) projected relevant fields from a public OpenPBS 19.1.1 finished-job report, including textual ctime, substate and zero exit, (3) synthetic moved-job scenario derived from documented server-move semantics. All use synthetic local receipts and renamed identifiers; no claim of real job identity or native target-site capture. The third scenario is synthetic, not an observed scheduler row. The public report's textual creation time does not establish a timezone or unique identity. Preserve exact-job-ID-only correlation and explicit limits.

Source references:
- https://github.com/openpbs/openpbs/blob/master/doc/man1/qstat.1B — public command reference; consulted 2026-12-04; mutable master. Only the relevant envelope, state and moved-job behavior are used.
- https://github.com/openpbs/openpbs/issues/2541 — public issue reporting qstat JSON on 2022-07-01; only relevant fields projected, no user identity or environment values retained. This is a report, not an authoritative specification or proof of site compatibility.

Full logs: [i08-r02-raw-logs.tar.gz](../evidence/i08-r02-raw-logs.tar.gz), Git blob 3a9976cfdc9c5ac7e60fec01bd3306ab1bb3872f, SHA-256 b6e706f8c31843416ef05c0ec5b7695687e3fd08acaebdfeaf8ba41e21fc4497.
- full-replay.txt SHA-256 2aa0db01c61b5cbc7c6ece493f2d51ed9354b3f63c78bc4b661a795929d5b230
- public-format-replay.txt SHA-256 7f6bc1d9e7c90250675f582c831cbc672304dee4d93665bee0244a4a6b505aaa
- [Source/test manifest](../evidence/i08-r02-source-manifest.json), all 18 exact files, Git blob 857ebbb804d2d8841e6954f74b5e09b158532f0e, SHA-256 2de2f72a2373948653dc3a45ab1e62f3d6111e4c66801a48b71d4c6c6262e928.
- New test Git blob 20262ff0ec33af1eb855d9a39d936dc40e859d8d.

Supplementary recovery ZIP: hpc-i08-r02-offline-replay.zip, 63198 bytes, SHA-256 465bbe9e0efb4a97d61296d00875551b168e10b3efc866e0e567b6b53e8f41ea; 18 source/test files plus REPLAY.md, manifest and two logs; all 22 members verified by exact ZIP readback. It is delivered as a convenience artifact, not a claimed durable external store or sole proof. Runtime/source and tests remain directly reconstructible from this repository and manifest.

## Reproduction

In an isolated offline checkout, verify the source manifest against exact bytes; use the documented fake scheduler and temporary test environment.
```sh
python -m py_compile hpc_job_submitter.py pbs_job.py submission.py build_gf.py
python -m unittest discover -s tests -v
python -m unittest discover -s tests -p target_contract.py -v
```
With the new test file discovery includes 110 tests; target contracts add six. The observed complete run was 107+6 followed by the three new format tests. Do not run real scheduler commands. Reproduce the standalone builder in an empty output directory if needed; its runtime inputs are unchanged.

## Native qualification hold and minimum evidence

This is the next limiting decision, not an invitation to broaden the implementation speculatively. Obtain evidence from the intended cluster only with separate authorization, or use existing operator-supplied anonymized captures. Never ask for credentials or publish real job contents, paths, environment variables, raw logs, or personal data in this public repository.

| Gate | Required evidence | Decision / failure handling |
|---|---|---|
| N1 Runtime | Intended host Python version and available POSIX tools, site PBS/Gaussian versions and actual module/template conventions | Verify supported environment, including Python minimum; hold install if not compatible. |
| N2 Snapshot schema | Existing representative qstat JSON capture(s), command/exit status, PBS version, server namespace, snapshot timestamp and timezone/clock semantics | Preserve original privately, project only required fields for fixtures. Qualify actual schema; do not interpret malformed or empty results as completion. |
| N3 Identity and history | Matched known jobs and authoritative accounting observations, including a finished job, a missing job, and any applicable moved/reused IDs | Confirm server qualification, timestamps, retention, and identity rules. Do not infer completion or nonacceptance from absence. |
| N4 Reconciliation | Operator-confirmed acceptance/nonacceptance evidence and the site's active-attempt exclusion semantics | Leave guard intact when ambiguous. Any guard clearance requires a separately qualified procedure; not implemented or authorized here. |
| N5 Filesystem and batch | Authorized isolated-directory checks on intended storage, native spooling, Gaussian input/scratch/checkpoint behavior | Separate local capability from actual HPC execution. Native minimal-job acceptance only after explicit permission. |

The existing offline --status command can replay a sanitized, explicitly supplied snapshot. It does not query a server. No real site fixtures supplied or accessed in this increment. Public examples do not satisfy N1–N5.

## Gates and frontier

G00 source/attachment identity scoped verified. G06/G08/G09/G13 full inherited offline replay PASS_SCOPED plus new format evidence. G10/G11 evidence and recovered limitations recorded; the observed uncertainty in textual ctime and actual site rules remains. G14 recovery capsule constructed and locally read back; intended user/host access not established. G16 conditional on commit, exact readback and current default index. G17 passes exact-source offline recovery/replay scope; native host, site evidence and complete methodological authority remain HOLD. No full convergence or production acceptance. Required next: obtain native evidence and qualify the gates above. Defer additional runtime expansion, legacy identity inference, new schedulers, GUI, automation and guard release until a verified need and authority exist.
