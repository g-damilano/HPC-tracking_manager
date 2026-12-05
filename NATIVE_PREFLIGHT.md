# W04 — native host qualification: operator preflight

This is a **read-only by default, offline evidence collector**, not an installer, a scheduler query, or permission to submit a calculation. It is separate from the four-module workstation executable. Run it with the Python interpreter you intend to use on the target login node. Use an ordinary SSH terminal for the terminal check. The tool needs no workstation installation.

## 1. Collect baseline evidence

From the repository checkout:

```sh
python3 tools/site_preflight.py
```

No subprocess or scheduler command is executed. The report contains Python version, POSIX/terminal observations and executable presence on the current PATH, but not resolved executable paths. A redirected stdout is supported when stdin and stderr are a terminal. The native shell module environment and compute-node Gaussian setup are not inferred from the login node. Missing commands may mean a module is not loaded or the wrong node was selected; investigate rather than install or execute automatically.

## 2. Optional, explicitly selected evidence

Add the applicable options to the same command:

| Option | Effect |
|---|---|
| `--probe-directory PATH` | Creates a private disposable .gf-preflight-* directory in an existing, explicitly selected storage location. Tests mode, exclusive hard-link publication, replacement, file and directory fsync, and available user extended attributes. Deletes the synthetic directory on normal completion; a cleanup failure is reported. Does not modify existing files. |
| `--package PATH --expected-sha256 DIGEST` | Checks an existing gf-python against a trusted full SHA-256 pin, its embedded source manifest, and local syntax compilation. Does not execute or extract the package. |
| `--snapshot PATH` | Audits an existing, authorized PBS JSON snapshot, limited to 32 MiB. Does not call qstat. Reports aggregate field types and supported state counts; no raw values, job IDs, server names, paths, environments or timestamps are printed. |

For example, if you already have the exact W02-R02 executable (expected SHA-256 from its committed manifest), and have selected a suitable temporary test location:

```sh
python3 tools/site_preflight.py \
  --package ./gf-python \
  --expected-sha256 70d13e014217fe146e5794b096ea551beb027529dd2aa849719b07eeea9d21b4 \
  --probe-directory "$PWD"
```

The pin belongs to commit 5720d2265070c862fec1652ec2beaf8f1304b9ce. Check the manifest of your actual version before using another digest. Do not use a hash calculated from an unknown file as a trusted identity. A supplied snapshot can be audited independently. Keep native raw captures private. Review the aggregate report before sharing it, because counts and version information can still reveal workload or site characteristics. Do not publish native reports or captures in the public repository.

## 3. Interpret the report

- PASS_SCOPED: the named observation passed, not the entire gate.
- HOLD: absent evidence, unqualified context, or inconclusive observation.
- FAIL: the named check found a definite problem. Exit 2 reports a detected failure; exit 0 means no detected failure, **not** that the site is ready. Invalid arguments are rejected.

Every native gate N1–N5 stays HOLD, even when the requested local probes pass. Snapshot shape is not validation of the actual parser, job identity, retention, completeness, exit-status meaning, or scientific success. File-operation success does not establish crash durability, arbitrary concurrent-writer behavior or compute-node storage semantics.

## 4. Next native acceptance decision

Retain the gate requirements in [I08-R02](receipts/2026-12-04-i08-integrated-qualification.md) and [W02-R02](receipts/2026-12-05-workstation-w02-r02.md). Confirm login and compute-node Python, POSIX utilities and curses; actual PBS/Gaussian module, template and accounting conventions; site-supported targeted qstat response/clock/retention behavior; identity of known jobs; operator-confirmed reconciliation; storage and batch spooling. A real scheduler operation or minimal test job requires separate authority and a site-specific plan. Do not treat the collector or any passing offline suite as permission to proceed. No automatic polling, cancellation, guard release, installation or production merge is authorized.
