# Schema 1.0 audit bundle (test fixture)

A genuine bundle written by the released v0.1.0 code, kept so later versions
can be tested against it. Do not edit any file here: the manifest seals them.

- Written by: tag `v0.1.0`, commit `5d426eb9e66409449bcdd072a30e1dd6c87da3b2`.
- How: `Governor.evaluate` four times, then `instrumentation.export`, with the
  v0.1.0 tree alone on the import path.
- Contents: four records under one CVaRPolicy (one ALLOW, one SCALE decided by
  the aggregate, one SCALE decided by the ceiling, one ABSTAIN from
  `pii_leak`).
- Synthetic data only. The one email address in the gated text is invented,
  uses the reserved `example.com` domain, and appears in the bundle only in
  masked form.
