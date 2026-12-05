# W03-R03 — bounded history observations and responsive rendering

Date: 2026-12-05. Parent: f2e02233eb442a25c820ad6cc88a2da347ed93fd. Owner: refactor/python-parity-opencode. No production merge or native access authorized.

## Objective, recovery and method

Preserve the author's integrated terminal workstation, including current W03 management/recovery, W02 manual PBS observation and W04 preflight. The branch has advanced independently since W02-R01. Recover current HEAD and W04-R02 exact manifest and receipt first. W04-R02 passed 207 tests on its own unchanged runtime; this is historical evidence, not a new pass count. The author directive matches SHA-256 8e0522f9b5df3687e38c91e98cf664eae46203f2e3ab8d42b6d6277495628dd7. Canonical thread ledger checked; no matching project ID recovered. Method custody remains partial: recovered original CALR_ROUTE/RVR_CALR, scoped KICE candidate; other current standalone authorities unresolved. Use actual intent recovery, NO_CHANGE, bounded alternatives, discriminating tests, paired performance measurements and exact persistence. Do not claim native method certification, independent agents or convergence streak.

Recovered exact W04 runtime from the prior executable and verified connector source deltas; deterministic baseline rebuild matches SHA-256 70d13e014217fe146e5794b096ea551beb027529dd2aa849719b07eeea9d21b4. Current full replay capsule was not available locally. Verified 23 current source/test files, including the new test; six inherited source/support files are not materialized (66 inherited tests not run). Their exact remote expected identities remain in the manifest. No attempt to manufacture missing test coverage.

## Observed defect and design decision

History previously read the complete log and rebuilt every wrapped display line on every redraw. This includes idle observation-age repaint, scrolling and search. The raw History path also lacked the bounded regular-file checks already used for recovery evidence. Compare NO_CHANGE, an indexed/paginated persistent log store, and a bounded in-memory read-only observation with cached filtering/wrapping. Select the last: it removes repeated I/O and whole-list formatting without a new dependency, storage format or history mutation.

Share the read primitive between History and Recovery; use a 16 MiB byte cap and 100,000-row cap, regular-file and link checks, nonblocking open and O_NOFOLLOW where available, identity checks before/after reading. These limits are candidate engineering choices, not measured site requirements. Recovery remains strict UTF-8; display-only History may replace malformed characters with a visible warning. A failure clears the affected observation and explains unavailability; missing, empty and no matches are distinct. Open History or explicitly reload/switch log to acquire an observation. The UI shows loaded time, scope and counts. Cache filtered/wrapped lines by observation/filter/width. Redraw does not re-read the file; leaving the view releases the cache. Do not infer job execution or identity from a log; no scheduler calls or history/guard mutation added. Preserve the existing CLI and other workstation functions. File identity checks are not a lock or guarantee against all concurrent writers or stalled network filesystems.

## Executed evidence

Environment: Linux, Python 3.13.5, Bash 5.2.37, GNU sed 4.9. Tests use isolated synthetic data and fake/mock transports. Initial eleven discriminating methods: nine failures, two passes on exact predecessor; eleven passes after repair. Add five further controls. Final recovered-suite discovery 151/151 (16.098 s) and target 6/6 (0.649 s), no failures or skips: 157 distinct passing methods, 141 inherited and 16 new. Actual packaged History PTY at 60x18 and 80x24 and inherited demo terminal journeys passed; no real scheduler. Full expected candidate 223 methods; 66 inherited not run because files were not locally recovered. Do not sum historic W04 results with this replay.

Matched local benchmark: 10,000 synthetic rows, 758,890 bytes, 20 renders including first observation loading, three repetitions per candidate. Predecessor seconds 1.501361, 1.446675, 1.351225; candidate 0.047741, 0.046564, 0.045953. Median 1.446675 vs 0.046564 s (31.07x). Instrumented file opens and whole text wrap operations 20 to 1 in each run. This is a scoped local rendering benchmark, not intended filesystem latency or human task acceptance. Retain raw negative and positive evidence.

- [Manifest](../evidence/w03r03-source-manifest.json): 29 expected source/test paths, 23 locally verified, six remote-only in this execution; benchmark separately identified.
- [Raw evidence archive](../evidence/w03r03-raw-logs.tar.xz): Git blob 94489ef2503c3f3fcf5bad825d02994cc1d16bd2, SHA-256 1dcb0556d8fcc041e1e8815dccafaed5edc24b6605cada0aa213fd09f16ec097. Includes failed baseline, focused and final regression/target outputs, actual renderer, both benchmark measurements, help output and locally verified manifest.
- [Benchmark driver](../evidence/w03r03-history-render-benchmark.py): run against the exact parent and candidate workspaces; no real site operations.
- Derived executable SHA-256 b7588544c225db32e950067f9e840e748a7d60bc6349cb042f30a95b0fc91a88; locally built, manifest checked and help executed. The binary is not source authority.

Reproduce using a clean isolated checkout and all expected files from the manifest:

```sh
python -m unittest discover -s tests -v
python -m unittest discover -s tests -p target_contract.py -v
python build_gf.py build --directory fresh-dist
python fresh-dist/gf-python --dashboard-demo
```

Use a fresh build directory. Follow the benchmark driver's arguments. No native operations.

## Gates and frontier

G00 exact directive and available source identities checked; native method authority partial. G01–G05 preserve the integrated objective; targeted repair chosen against observed defect. G06/G08/G09/G13 PASS_SCOPED for executed tests only. G07/G14 real synthetic terminal journeys and local rendering benchmark, subjective user acceptance HOLD. G10/G11 actual failure and correction retained. G16 conditional on verified commit and current default discovery pointer. G17 exact runtime and recovered suite replay PASS_SCOPED; complete current replay, intended-host and full method authority HOLD. Complete the missing 66 inherited methods before declaring full current regression; then obtain actual user demo and intended-site N1–N5 evidence. No native query, real submission, installation, cancellation, guard clearance or production merge. No unrelated feature expansion.
