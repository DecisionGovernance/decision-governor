# Schema 1.1 audit bundle (test fixture)

A genuine bundle written before Registry Amendment 4 changed how risk is
computed, kept so later versions can be tested against it. Do not edit any
file here: the manifest seals them.

- Written by: commit `169b4ecd4b8a3cbbb6d97799f4fa7cad24089b7a` (branch
  `benchmarks-v1`, version 0.2.0.dev0), on 2026-12-26, with a clean working
  tree.
- How: `Governor.evaluate` five times into one SQLite log, then
  `instrumentation.export`.
- Contents: five records. Three are ALLOW only because risk was score times
  confidence when they were decided:
  - ThresholdPolicy, a learned check at score 0.5 and confidence 0.4 beside a
    clean deterministic check (0.20, under `scale_at` 0.25).
  - CVaRPolicy (error cost 100, abstention 3, alpha 0.05), a learned check at
    score 0.003 and confidence 0.3 beside a clean deterministic check.
  - ThresholdPolicy, one deterministic check at score 1.0 and confidence 0.0.
  The other two are a SCALE decided by `not_assessed` and an ABSTAIN from
  `pii_leak`.
- With the score alone these three verdicts would be SCALE, ABSTAIN and
  ABSTAIN. The bundle must keep verifying as written: a 1.1 record is
  recomputed under the rule it was decided with.
- Synthetic data only. The one email address in the gated text is invented,
  uses the reserved `example.com` domain, and appears in the bundle only in
  masked form.
