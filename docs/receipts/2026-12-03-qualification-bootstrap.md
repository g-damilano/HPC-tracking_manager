# HPC-PY-I00-R01 — offline replay route

Parent 062b176844d98f5b2ca572918ebd07a606a6b151. The author re-supplied Adaptive Role-Gated v0.3; attachment SHA-256 remains 8e0522f9b5df3687e38c91e98cf664eae46203f2e3ab8d42b6d6277495628dd7. No directive delta. No migration source modified.

Current execution limitation: direct container GitHub checkout again fails hostname resolution. GitHub connector can recover source and commit exact text, but cannot execute Python or Bash. Use a proportionate alternate: branch-local GitHub Actions replay on a hosted Linux runner, with no secrets or HPC contacts. Workflow checks out exact public commit without credentials; no third-party actions or external Python dependencies. It separates baseline characterization from target contracts and intentionally reports target failures rather than concealing them. Both suites use the previously supplied synthetic fixtures and mocked/stubbed scheduler. No release, deployment, or default-branch workflow changes.

This receipt establishes the proposed alternate execution route, not a successful run. The run must be read back and its actual status/logs retained before qualification or convergence credit. Intended local OpenCode host replay still required. If workflow permission or execution is unavailable, keep I00 HOLD and use the existing local commands. No repeated identical retries.

Scope: repository replay/validation capacity only. Method authority is unchanged from the initial handoff; no native method execution claim. G16 requires exact readback; G17 remains HOLD until actual replay and intended-host access. Target-contract failures are expected from source inspection and must be classified from observed tests, not assumed.
