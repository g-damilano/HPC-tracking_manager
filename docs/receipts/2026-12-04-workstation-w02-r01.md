# HPC-WS-W02-R01 — dashboard projection, context and observation freshness

Date: 2026-12-04. Parent: edad2957e36cab8f1dd93fea8cc6354e86cafd39. Development branch only.

## Objective and authority

Continue the author's explicit objective: a persistent interactive HPC terminal workstation integrating monitoring and submission. Preserve the shared prepare/execute engine, legacy CLI and W01 navigation and submission boundaries. The current attached Adaptive Role-Gated v0.3 directive has SHA-256 8e0522f9b5df3687e38c91e98cf664eae46203f2e3ab8d42b6d6277495628dd7, unchanged. Existing source-custody records for RVR_CALR/CALR_ROUTE and scoped KICE candidate remain partial; this increment applies explicit objective recovery, NO_CHANGE comparison, discriminating controls, implementation, terminal inspection, full regression and persistence as bounded engineering operations. No full named-method execution or independent-agent certification. No new project memory identifier assigned. No private transcript or method source published.

The W01 screen displays execution state but not useful resources; its selected attempt and filter are lost on tab changes. The native site contract remains unavailable. Select the independent offline part of W02 first: project relevant fields of already correlated imported PBS records and improve continuity and visibility. Do not add a second execution-tracking engine, guess missing attributes, or query a live scheduler. Compare the unchanged W01 against new tests before repair. The layout and F-cycle filter are engineering decisions, not author-approved final UX. No new runtime dependency or separate storage.

## Implemented

- Project queue, requested and used CPU count, memory, walltime, used CPU time and reported queue/start times from correlated records. Keep requested and used resources distinct. Preserve supplied units and textual times; do not interpret unspecified timezone, extrapolate scientific progress or calculate cluster utilization. Optional malformed values are omitted and reported, without replacing valid execution state. No projection across disproved job identity or unrelated scheduler jobs; no environment fields exposed.
- Jobs filters: All, Active, Finished, Unresolved, Review. Active covers recognized active states; Unresolved also covers moved and unobserved attempts. Review is a separate overlapping local-recovery filter. Keep counts global to tracked local attempts, not all site jobs. Search includes resource fields. Keep selected attempt ID and search context across tab changes, refresh and detail return where that row remains visible. Following a submission, return to All and select the newest visible row so the result is not hidden by an old filter.
- Display selected resource summary in compact view and extra table columns in wide view. Details distinguish submission/history from execution, resource request from use, and retain exact observation/evidence. Refresh updates open details or reports that the selected attempt is unavailable. Failed snapshot reload drops prior execution observations rather than representing them as current. Keep imported mode explicit.
- Show snapshot age and flag a future snapshot clock. Idle terminal repaint updates only displayed age; no automatic scheduler or file polling. Case-insensitive displayed shortcuts and contextual action strips preserve quit and relevant controls at compact width. Demo resource data are synthetic. Direct CLI, existing reviewed submission contract, receipts, original Bash and deterministic builder preserved.

Public format references: https://github.com/openpbs/openpbs/blob/master/doc/man1/qstat.1B and https://github.com/openpbs/openpbs/issues/2541. The documented full-status fields and reported JSON example support format projection, not the intended site's contract. No native scheduler evidence obtained. Site compatibility, live read-only status, accounting/identity/retention semantics, large job-set performance, wide-character rendering and actual user-task acceptance remain open.

## Validation and evidence

Recovered all 21 inherited source/test files from the W01 local workspace and checked both Git blob and SHA-256 against the parent manifest. Current candidate has 22 source/test files. Environment Python 3.13.5, GNU Bash 5.2.37 and GNU sed 4.9. No real scheduler or Gaussian process, actual user files, or native cluster operation.

- Initial ten new tests against unchanged W01: two test methods passed and eight had a failure or error; unittest reported eight failures (including subtest records) and three errors. Missing resource projection, views, selection persistence, freshness and detail refresh established the need. This is not eleven distinct failing methods.
- First candidate ten focused tests passed; complete discovery plus target replay passed 138. Inspecting compact output exposed a clipped quit action and uppercase F rejection; two strengthened tests reproduced these, then passed after repair.
- Extended existing packaged terminal test at 80x24 and 120x32 to verify idle-age repaint, Active filtering, requested/used detail, and return navigation before the unchanged submission/recovery journey. Initial capture assertions failed at both sizes because curses emitted only the changed age digit, not the whole string. Retained failure evidence and qualified the capture oracle to check the age cursor update. Terminal replay then passed. Additional review keeps detail timestamp fixed, age in header, and avoids a busy loop on immediate broken-terminal errors.
- Final compile: PASS. Discovery 132/132 (17.337 s); separate target contracts 6/6 (1.131 s); total 138/138 (128 inherited, 10 new). Extended terminal test is an inherited test, not an extra counted test. No final failures/skips. Built standalone executable, SHA-256 ded4538507c8d7c03ed739d281061a5747c703223d8dfde8010252f5a57d4ef5. Full raw logs contain intermediate failures, final logs, actual 60x18/80x24/120x32 renderer text with synthetic inputs and exact candidate manifest.

[Exact source/test manifest](../evidence/w02-source-manifest.json) (blob e243763b2a14846162c23697065250856ff3ecb3; SHA-256 4850a114d8a0bf3077cb503f91211b22611e5fc265935646825c0088ef51ea3c).
[Raw evidence archive](../evidence/w02-raw-logs.tar.gz) (blob 8f815a2794e5ece64cfbabc7fd64eb2b25b74725; SHA-256 e865864b90102f44f18a47162dbad012b931c7d411ce663bd10079d55ffa8353).

Reproduce on an offline checkout:
```sh
python3 -m py_compile hpc_job_submitter.py pbs_job.py submission.py workstation.py build_gf.py
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s tests -p target_contract.py -v
python3 build_gf.py build --directory dist
./dist/gf-python --dashboard-demo
```
Use a fresh output directory if an executable already exists. No production installation or actual submission. The full regression is an exact-candidate acceptance result, not evidence of full product convergence or ten clean independent rounds.

## Gates and next frontier

G00 source/directive identities checked; native method authority partial. G01–G03 scoped intent, coverage and preservation. G06/G08/G09/G13 PASS_SCOPED on the 138 offline tests; G07/G14 exercised renderer and actual terminal journeys, not subjective user acceptance. G10/G11 failure oracles and changes retained. G16 contingent on exact commit/readback and default discovery pointer. G17 passes scoped offline source recoverability and replay; intended-site evidence and full methodology authority held. Preserve I08-R02 N1–N5. W02 imported-evidence projection is implemented and offline qualified; W02 native status refresh remains held. Next independent W03: in-session preset editing and practical file-selection UX, while retaining reviewed-batch and guard boundaries. Qualify native live status, operator reconciliation and deployment only with site evidence and separate authority. No native access, polling, cancellation, guard release, install, merge or live jobs authorized.
