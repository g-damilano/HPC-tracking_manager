# HPC-WS-W02-R02 — Explicit bounded PBS monitoring

Date: 2026-12-05. Parent: 09546f9d858bc04499e300d8bf14cdf964e6d810. Development branch only.

## Recovery, objective and method authority

The author supplied the unchanged Adaptive Role-Gated v0.3 directive (SHA-256 8e0522f9b5df3687e38c91e98cf664eae46203f2e3ab8d42b6d6277495628dd7). Preserve the persistent interactive workstation objective and the direct CLI. The branch advanced in another context to W03-R02; recover that exact source, specification and receipt before making changes. W03 preset editing, multi-file selection and read-only actionable recovery already exist; do not implement them again. The W03-R02 receipt authorizes an opt-in adapter tested only with fake transport as independent work. Native host, scheduler identity/accounting, reconciliation, actual user-task acceptance and deployment gates remain held.

Method custody as in I01 and W03-R02: original recovered RVR_CALR/CALR_ROUTE, scoped KICE candidate, incomplete current standalone CALR/INTERPRET/AKSA/DoE/INCREMENTAL authority. Perform objective recovery, NO_CHANGE comparison, bounded alternative selection, discriminating tests, implementation, actual terminal replay, regression and exact persistence as ordinary engineering operations under v0.3. Do not claim full native method execution, independent-agent evaluation or ten clean rounds. No private method source, raw conversation or user HPC data published. No new canonical thread ID asserted.

Direct checkout remains unavailable (DNS). The W03-R02 recovery capsule was not recovered in this execution context. Recover the existing exact I08 replay bundle and W02 runtime; apply the W03 source deltas and recover the later tests from the authorized connector. Verify all 24 inherited source/test Git blobs and SHA-256 against the current parent manifest. Preserve every inherited test and the legacy Bash command. Supply a new verified recovery bundle to avoid repeated reconstruction.

## Design alternatives and implementation

NO_CHANGE supports only local or imported evidence, so the integrated workstation cannot request a current observation. Automatic polling and broad qstat queries introduce unqualified site load, privacy and authority risks. Select explicitly enabled, manually initiated, bounded read-only status requests of known local jobs. The public OpenPBS qstat command reference (https://github.com/openpbs/openpbs/blob/master/doc/man1/qstat.1B) supports full JSON status for specified jobs; it is not proof of the intended site's behavior.

- Add the separate --dashboard-pbs entry mode. Do not query on startup, idle repaint, tab navigation, local reload, preset editing or submission. In Jobs, R requests a bounded selection of eligible locally accepted IDs and P requests the selected ID. Unfiltered All considers fresh local records; filtered views use the visible selection. Cap a request at 32 unique server-qualified confirmed IDs. Exclude ambiguous, bare, rejected, uncertain and routed-suffix IDs. Never issue an unscoped request. O imports a supplied snapshot; clearing the import resumes the explicit manual mode if enabled. Imported/default/demo modes remain non-querying.
- Use qstat -f -x -F json with exact eligible IDs, no shell. Bound stdout at 32 MiB, stderr at 64 KiB and elapsed time at 15 seconds; use POSIX subprocess transport, drain pipes and terminate the dedicated local subprocess group on timeout/interruption. Reject nonzero exit and nonblank stderr; do not present partial stdout on a failed call. Suppress raw transport diagnostics. No native qsub/qdel/Gaussian call or real scheduler contact during development.
- Reuse the existing correlation/parser, verify unique local identity before/after query, project only requested IDs. Ignore and flag extra observations. Missing jobs remain unknown; no inferred completion, scientific success or operator clearance. Distinguish accepted submission from scheduler execution; retain existing exact-job-ID-only identity ceiling.
- Present source, timestamp/age and request coverage. Local-only refreshes, including post-submit refresh, may keep observations at the original timestamp when the local evidence is unchanged and unambiguous; otherwise invalidate them. A manual query replaces the previous observation set; failed/cancelled queries clear it. Do not update the age to imply a new observation. No change to submission, recovery guard or history write authorization.
- Inferred choices: request cap, timeout, output caps, strict stderr policy, no routed-suffix IDs, synchronous progress/interrupt behavior and restriction to confirmed local receipts rather than legacy log-only or cluster-wide jobs. These are candidate engineering choices, not site requirements or author usability acceptance. A nonzero batch query may require narrowing the visible selection or P; no automatic retries.

## Executed validation

Python 3.13.5, POSIX Linux container; exact source and tests. NO_CHANGE predecessor rejects the new option (exit 1). Initial modified-runtime inherited discovery passed 159/159. Initial new focused tests passed 21/21. A subsequent retention candidate passed 23/24 with one failed terminal-capture assertion: curses emitted only a changed suffix, not the full text expected by the oracle. Correct the assertion to use the request-coverage status. Retain the failed log. The final source includes 24 new methods, including actual packaged pseudo-terminal replay with fake qstat and isolated HOME, opt-in/no-auto-query, exact request selection, bounds, error/timeout handling, correlation and retained/invalidated observation tests. The final inherited tests are unchanged.

Final compile and standalone build passed. The final discovery invocation was stopped by the execution-session 90-second limit after 182 completed passing methods; the 183rd (inherited packaged demo terminal workflow) had started. Replay that exact method separately: 1/1 passed. Six target contracts passed separately. Therefore 189 distinct methods passed on final source across these executions (165 inherited + 24 new); no completed final failures/skips. Do not describe this as one uninterrupted 189-test run or as native qualification. The initial broader regression is historical intermediate evidence. No real scheduler or user HPC data used. All transport commands in tests are disposable fakes.

Evidence:
- [Exact 25-file source/test manifest](../evidence/w02r02-source-manifest.json), Git blob d0c6ea15dd848f93eb69a16cc3fd5e2f2c918e46, SHA-256 26130bba75622e3795319f9256688d9ac9e90e91469c60740dbd6c18a14832fa.
- [Raw logs archive](../evidence/w02r02-raw-logs.tar.xz), Git blob a7bf42f5ae0a71190921150fca3c84d53335f5d0, SHA-256 d07a69495623f072562a79e553ca411c98c32ffa329274afe828e4fb640c7d04. Includes no-change, inherited, initial and failed intermediate tests, final interrupted discovery, separately replayed terminal/target results, compile/build, manifests and replay summary.
- Derived standalone SHA-256 70d13e014217fe146e5794b096ea551beb027529dd2aa849719b07eeea9d21b4. Supplementary local recovery ZIP hpc-w02-r02-offline-replay.zip, 122613 bytes, SHA-256 4c2301df4f7f6c2cbe414387e9ba55361d7130d6a46b5f9ce2070ddbf2569946; all 40 members checked by exact readback. Convenience artifact only; persistent authority is committed source and manifest, not the chat attachment.

Reproduce from an isolated offline checkout:
```sh
python -m py_compile hpc_job_submitter.py pbs_job.py submission.py workstation.py build_gf.py
python -m unittest discover -s tests -v
python -m unittest discover -s tests -p target_contract.py -v
python build_gf.py build --directory dist
python dist/gf-python --dashboard-demo
```
Allow sufficient runtime for terminal tests. No native operation authorized by these instructions. After separate native authorization and site qualification, the opt-in candidate command is gf-python --dashboard-pbs; ordinary demo remains disposable.

## Gates and frontier

G00 source and directive identities verified, native method authority partial. G01–G03 preserve integrated objective and inherited behavior. G06/G08/G09/G13 PASS_SCOPED on completed offline controls across final replays. G07/G14 packaged terminal exercised, subjective usability and intended host not established. G10/G11 preserve negative controls and corrected oracle. G16 contingent on exact commit/readback and default discovery update. G17 exact-source offline recovery and replay PASS_SCOPED; uninterrupted complete final invocation, native method authority, intended host and site evidence remain held. No convergence streak, full product acceptance or deployment claim.

Required next: preserve I08-R02 N1–N5; obtain authorized intended-site environment and anonymized status/accounting evidence, qualify actual qstat version, identity, timestamp/retention, limits and performance, confirm operator reconciliation and user task outcomes. Then perform separately authorized W04 native host and scheduler qualification. Do not add speculative features or authorize automatic polling, history repair, guard release, cancellation, real submission, production installation or merge.
