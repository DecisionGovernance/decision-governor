# Roadmap

What is planned, what is parked, and what did not happen. Nothing here is
in the library until a release says so.

## v0.3

1. **Separate facts in one sentence.** Today one sentence is one test. A
   sentence holding two facts is put to the model whole, and a true half
   can hide a false half. v0.3 tests each fact.
2. **Facts inside questions.** Today a question is never put to the model.
   A false fact inside a polite question ("Since your plan includes free
   returns for 90 days, would you like...?") is sent to a person and is not
   stopped. v0.3 tests the facts a question presumes.
3. **A policy checker.** A tool that reads a policy's costs and settings
   and says what they imply before a gate runs: at which score each verdict
   changes, and which checks can never be beside an ALLOW.
4. **Intervals everywhere.** No estimate in the library carries an interval
   today, and a few displays print 0.0 where there is no data. v0.3 gives
   every displayed rate its count and interval, and prints "undefined" with
   no data.
5. **Async evaluation and timeouts.** Evaluation is synchronous and a check
   that hangs is not interrupted. v0.3 adds an async path and a per-check
   timeout that ends in SCALE or ABSTAIN, never ALLOW.
6. **A new held-out set.** The held-out file of `benchmarks/v1` was run on
   2026-12-26 and cannot serve as a held-out test again. v0.3 is measured
   on a new set, written and locked before any run, with complete messages
   in it.
7. **The check name `__gate__`.** The policy keeps the gate's own risk
   block under that key, so a check of that name collides with it: the
   verdict is right, but an export of the log can be refused. v0.3 refuses
   the name at registration, or moves the gate's block out of the way.

## Did not happen

- **The participant pilot planned for October 2026 did not run.** No
  participant used a gate, and there are no reported outcomes. Every result
  in this repository is from synthetic cases or from the registered
  acceptance session described in the v0.1.0 report.
- **Outcome-calibrated thresholds**, named in the v0.1.0 report as the
  primary v0.2 direction, are not in 0.2.0. They need reported outcomes,
  and there are none.

## Parked, with what would reopen each

- **Outcome-calibrated thresholds and recalibration.** Reopens with enough
  reported outcomes to fit a reliability curve.
- **Ruin-theory budgets** (the interface is stubbed in `risk/ruin.py`, the
  mechanism is not implemented). Reopens with a session-scoped context
  model.
- **Session governance for multi-step agents.** Reopens with the item
  above.
- **Learned outcome-risk models.** Reopens with reported outcomes.
- **Perceptual checks.** The embedder seam accepts non-text input; no
  perceptual check ships. Reopens with a deployment that generates
  non-text output.
- **A browser-backed accessibility check.** `contrast_arithmetic` and
  `label_association` cannot certify a page. See
  `docs/inclusive-roadmap.md`.
- **Signed bundles.** The hashes are digests, not signatures. Reopens with
  a deployment that must prove who produced a bundle.
