# HPC-PY-I09-R01 — atomic input replacement and read-only submission recovery

Date: 2026-12-03. Parent: a24237d1ad368c006fb11aeced1e1dc94e5dfff8. Scope R04/R06/R07/R08/R11; offline operational-safety refinement after I06. I09 identifies this new safety increment, separate from I08 execution tracking. No production installation, merge, live scheduler contact, or human acceptance.

## Authority and recovery

Author attachment SHA-256 verified from the mounted file: 8e0522f9b5df3687e38c91e98cf664eae46203f2e3ab8d42b6d6277495628dd7. No directive delta. Recovered the current branch tree, I06 receipt and entry point; reused local I06 workspace and verified all 14 inherited source/test blob identities against the exact remote tree before copying into an isolated development workspace. Did not repeat failed direct checkout or workflow requests. Method custody remains as recorded in I01: recovered RVR_CALR and CALR_ROUTE original source locators, incomplete native standalone authority. Applied baseline/negative controls, bounded alternatives, correction, integrated replay and exact persistence as ordinary engineering operations under the author directive; no claim of full source-defined method execution, independent reviewers or ten-round convergence. No private method source or transcript published. Prior project ledger retrieval found no matching HPC thread ID; no new ID inferred.

## Observations and decisions

The inherited PreparedInput.apply used direct write_bytes. A write interruption could damage the only copy, and a same-content inode substitution could bypass the bytes-only check. A repeated input argument could submit twice in the same batch after a successful guard release. The initial eleven new test methods were run against NO_CHANGE. Two passed; nine failed (unittest reports eleven failure records due to subtests and subsequent assertions). Preserve the original output, not merely the count. A rename-failure injection demonstrated absence of a publication boundary; a same-file duplicate batch reached the fake scheduler twice. Select same-directory staged replacement over direct write or a persistent backup protocol: staged publication avoids truncating the original, preserves no-op behavior, and requires no additional runtime dependencies. Metadata and hashing/read I/O overhead unmeasured.

- Read a stable file snapshot, recording device, inode, size, mtime/ctime, mode, uid/gid and link count. Compare file identity before/after reads and before publication. Use the existing proposed bytes. Do not replace if bytes are unchanged.
- For changed inputs, reject symlink targets, multiply hard-linked files, read-only files and special permission bits rather than silently changing their semantics. Use --no-correction or a separate writable copy for linked inputs. Before submission, reject duplicate file identities in one batch, including repeated names and aliases. Separate deliberate later submissions remain possible.
- Stage in the input directory, flush, preserve and verify mode, ownership/group and exposed extended attributes where supported, fsync, recheck original snapshot, then os.replace. Attempt directory fsync on POSIX. Remove temporary stage during normal exception handling. A pre-publication failure preserves the original. If directory fsync fails after publication, report that bytes were replaced but durability is unconfirmed; do not invoke qsub. No automatic restoration or global concurrency/host-crash guarantee. Final recheck and rename are not an atomic compare-and-swap against arbitrary external editors; use a trusted directory and do not edit while submitting. In-place metadata not exposed by the platform is not qualified; native ACL and filesystem semantics need site tests.
- Uncertain submission recovery: select read-only evidence discovery instead of automatic guard removal or retry. Existing journal is authoritative for local submission evidence, not live execution status. Add --attempts (all local records), --pending (records needing review) and --attempt ID (full evidence for one exact 32-character attempt ID). These are separate commands. Validate record names, identifiers, paths, hash formats, outcome and guard/receipt identity. Flag corrupt, linked, malformed, conflicting or missing unresolved guards; do not silently discard them or infer nonacceptance from a pending guard. Output JSON with explicit scope, entries and issues. No new live query, release, history rewrite, or retry. Read view is not transactional and scans local history; a pending record may represent an active call. Exit 0 means inspection completed without reported structural issue, not that every job is resolved; 1 means invalid/missing requested attempt; 2 means report contains structural issues.
- Actual guard clearance, legacy-history repair and cluster-state reconciliation remain an authorized operator task until native site accounting and safe exclusion of active attempts are qualified. No automatic reconciliation command was added. User data remains local.
- Single executable rebuild continues to include the same three source modules. No change to PBS runner, legacy Bash, scheduler acceptance grammar, existing log format, or build/remove semantics. No new third-party dependencies.

## Validation and exact evidence

All 14 inherited source/test files verified at the I06 baseline. Final candidate compile passed. Full discovery 91/91 and separate target contracts 6/6, total 97/97 (76 inherited, 12 new atomic-input and 9 new recovery-inspection tests); no inherited test removed or skipped in the run. All tests in isolated temporary HOME or directories with fake/mocked qsub and Gaussian. Linux, Python 3.13.5, GNU Bash 5.2.37, GNU sed 4.9. Full discovery 8.355 seconds and target contracts 0.652 seconds in this environment (not benchmark results). Rebuilt executable SHA-256 70ce09e3a081261b0ea10653ea98f687748956dd95df4e5637715935b54a94a3; help exit zero. All old packaging and end-to-end controls reran on this candidate.

Changed source/test blobs:
- hpc_job_submitter.py e9b9da275577a223a4357db421612ad4815367bb
- submission.py 7de4f9dc3c57ae19c8737a8b17e8c9a5737bb4c0
- tests/test_atomic_input.py 0c2190bd96fab76fb47c796a5dc43746265a78d0
- tests/test_attempt_inspection.py e269ed77bec7a94a7f8dbbb0c16f5ceca5a5f873

Full captured logs (four files) in [i09-raw-logs.tar.gz](../evidence/i09-raw-logs.tar.gz); exact archive blob f3a16e6e46775b991669c6c546de835a055a3101, SHA-256 bed9f433709a7af0b265df3eb37d8def81deaab43d8cc69b37b49b3f1628651c. Members and original SHA-256:
- atomic-baseline.txt: dc7780017bca07ae5bc109504d8a9618fa1fb7ac78e2a7160dd031f19daab30d
- atomic-candidate.txt: dc2f8fabaf77c960da5a1141395703fac88a98e8f83b4aed7d6c957569ea6cb7
- inspection-candidate.txt: 3de8e62aaa249a1dd88674a9847a55b46023b14925c79fc621c442f7b3213dbb
- 2026-12-03-i09-replay.txt: 9528dedab02472a5356eed0b87260ab8b5559be9f31a714506424834ca9f1fb0

Reproduce in offline clean checkout:
```sh
python -m py_compile hpc_job_submitter.py pbs_job.py submission.py build_gf.py
python -m unittest discover -s tests -v
python -m unittest discover -s tests -p target_contract.py -v
python build_gf.py build --directory dist
./dist/gf-python --help
```
Use a fresh output directory, since builder never overwrites. To read evidence: tar -xzf docs/evidence/i09-raw-logs.tar.gz -C <existing-empty-directory>. Negative controls can be replayed with the parent launcher and submission module in a separate temporary checkout plus the new atomic test file, without running production jobs. The final atomic file includes one additional post-publication directory-fsync control not present in the initial eleven-test baseline. The first candidate 11/11 and inspection 9/9 were followed by the final 97-test replay.

## Gate state and ranked frontier

G00 scoped identity verified; method authority partial. G06/G08/G09/G13 PASS_SCOPED on the 97-test complete offline candidate. G10/G11 actual failed controls, decisions and replay preserved. G14 locally built and exercised executable; no proof of intended-host access. G16 requires exact branch commit/readback plus current main discovery pointer. G17 exact-file offline replay PASS_SCOPED; full intended-host and method authority HOLD. No convergence streak or full operational acceptance.

Required next: recover actual PBS/Gaussian site contract and the intended scope of job-status tracking (R10/I08). Continue independent offline work only where warranted by the user's objective. Verify supported Python/runtime commands and native filesystem behavior; resolve operator-confirmed reconciliation of guards/history without confusing active and interrupted attempts. Do not infer that a pending guard is safe to clear or a submission receipt proves completion. Do not contact live qsub/qstat/qdel, install on an HPC host or merge production code without authorization. Additional scheduler support and GUI remain optional/outside this migration.
