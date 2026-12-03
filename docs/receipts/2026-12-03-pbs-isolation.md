# HPC-PY-I03-R01 — isolated PBS planning and scoped bridge replay

Date: 2026-12-03. Parent: 860652332ad2e5004e610a14885bed90105b2e11. Scope R05/R06/R09, with preparation safety from R07. Development branch only; no production merge, live scheduler contact, deployment or user acceptance.

## Authority and choice

Attachment SHA-256 verified locally: 8e0522f9b5df3687e38c91e98cf664eae46203f2e3ab8d42b6d6277495628dd7. Same v0.3 author directive; retain previous method-custody limitations. Used the prior receipt, exact current GitHub source, scoped alternative comparison, failure-driven tests, correction, and persistence. Native CALR/RVR-CALR full execution, other standalone authorities, independent agents and ten-round convergence are not established. Roles sequential in one assistant. No matching project memory ID assigned. No new method or private history published.

NO_CHANGE: shared .rng mutation and extensionless input; preserves current code but leaves filename ambiguity and cross-job state. Alternative: lock and edit .rng; still shares mutable persistent configuration and needs locking discipline. Selected per-job immutable script with synchronous temporary staging, reusing the existing PBS service interface. Additional module is justified by separate render/staging testability; no third-party dependencies. No measured cost or performance claim.

## Implemented

- pbs_job.py owns resource rendering, stock/custom template classification, per-job plan and temporary script lifecycle. Preserve non-targeted header options and other single-chunk resources; fail clearly on ambiguous/conflicting directives. Insert missing directives before executable body. PUBLIC omits queue.
- Recognised stock template: bind the exact absolute input path, input-parent work directory and stem with shell quoting. Restore same-stem .chk into TMPDIR; invoke g09 with the actual file; copy existing .chk/.wfx back; preserve Gaussian failure status and copy failure. Stock command no longer passes extensionless in=; job name normalized to ASCII PBS-friendly characters and 15-character limit.
- Custom executable body: do not rewrite it; preserve old in=stem contract for simple .com files directly in submission directory. Hold ambiguous nested/custom path combinations before any apply. Preserve the site template on disk. Inferred compatibility policy, not evidence of site-specific acceptance.
- Existing job manager snapshots one template, preflights the entire batch, stages only after confirmation, invokes fake/real scheduler adapter through an isolated temporary script and cleans up after synchronous return. Dry-run prints proposed PBS content without staging. Legacy explicit PBSScriptManager.update remains available but is no longer called by the job manager. First-use support-file creation uses exclusive create to avoid truncation; full concurrent-bootstrap behavior not qualified.
- Standard launcher now needs pbs_job.py alongside hpc_job_submitter.py. No install or deployment executed.

## Evidence

Environment: isolated Linux, Python 3.13.5, POSIX shell. Exact component Git blob 542d1b4893836d155484585e8a1b873309ffdef7; component tests 65360d185f7a5aa80539ed9ee64398da99c90eb6; bridge tests c07843e239db188cdbace33cc7b892506b6a0344. Direct public raw checkout/download unavailable; connector retrieved the complete candidate source. Exact extracted PBSScriptManager, GaussianJobManager and DEFAULT_SCRIPT_TEMPLATE fragment (joined with two newlines, final newline) blob 018e48cee907897f52059bb2b45d75c87634e658 was transferred and verified locally before scoped replay. Non-PBS collaborators mocked. No full-file checkout or full inherited suite rerun in this increment; no Bash differential. Prior 31-test result belongs to predecessor, not this candidate.

Initial component experiment: 7/8 passed, 1 failed subcase, `test_unsupported_or_conflicting_resources_are_not_silently_replaced`, with compact #PBS -lnodes=1:ppn=12; AssertionError: ValueError not raised. Candidate blob 26fa5cc6865715b09d5a509d70bd25f49167c482 (local, superseded). Cause: word boundary missed compact -l syntax. Corrected regex to detect compact and combined target-resource variants; retained the negative case. Also guarded stock shebang identity and missing scratch directory. Re-run: 8/8 PASS (0.051 s), py_compile pbs_job.py PASS. Simulated Gaussian and module, no actual HPC executable. Bridge: 3/3 PASS (0.014 s) on the exact extracted classes with mock collaborators. See [test output](../evidence/2026-12-03-pbs-replay.txt).

Full-checkout replay commands:
```sh
python -m py_compile hpc_job_submitter.py pbs_job.py
python -m unittest discover -s tests -v
python -m unittest discover -s tests -p target_contract.py -v
```
To reproduce scoped bridge replay: extract the exact three definitions from the candidate hpc_job_submitter.py (start at class PBSScriptManager: and end before Scheduler abstraction section; start at class GaussianJobManager: and end before Default file templates section; start at DEFAULT_SCRIPT_TEMPLATE = textwrap.dedent( and end before DEFAULT_PRESET_TEMPLATE). Join with two newlines plus one final newline; verify the fragment Git blob above. Execute with deferred annotations, normal stdlib imports (difflib, textwrap, sys, Path, datetime/timezone) and pbs_job imports (PBSJobPlan, prepare_job as prepare_pbs_job, render_resources), mock terminal color strings, and load tests/test_pbs_integration.py against that fragment. Normal full-checkout test is preferred. No claimed native scheduler acceptance.

## Gates and frontier

G06/G08/G09 PASS_SCOPED for 8 component tests and 3 exact-class bridge probes; full integrated behavior and inherited regressions HOLD. G16 depends on exact commit/readback and current main discovery index. G17 HOLD for full source replay, intended host, native methods, real PBS script spooling and cluster qualification. No clean-convergence credit.

Required next: replay complete candidate (including Bash if suitable), I05 explicit accepted/failed/uncertain scheduler receipt and exit status, durable history consistency and nested workdir logging, then I06 offline integration/installation. Keep actual host acceptance separate. Stock script retains historical same-stem scratch assumption; native module environment, TMPDIR uniqueness, Gaussian file/scratch semantics (including stale restored checkpoint versus newer workdir output), custom %chk / multi-step inputs, site-specific PBS resource grammar and temporary-script spooling remain unqualified. Do not use on live jobs before these checks; do not claim atomic checkpoint recovery or general concurrency safety. Optional additional schedulers/GUI remain outside scope.
