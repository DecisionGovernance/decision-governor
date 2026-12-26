# Card G-1 — execution record

Steps executed in order:
1. Severity ordering (ALLOW < SCALE < ABSTAIN) and the private worst-of
   helper with an explicit default — the asymmetric defaults in step 6
   are the tighten-only rule.
2. Policy protocol (judge one check result; the engine owns composition)
   plus ThresholdPolicy(scale_at=0.25, abstain_at=0.60) as the
   hand-checkable, zero-dependency reference; bounds validated with the
   actual values in the error.
3. Typed exceptions under GovernorError: NoChecksRegistered,
   UnknownCheck (lists the registered names), InvalidPolicy (names the
   missing protocol method). Every message says what to do.
4. Frozen result shapes: CheckRecord, Verdict (UUID record_id already,
   pre-G-4; derived reasons property renders non-ALLOW checks with
   evidence), GateResult (output + verdict with decision/reasons/
   scale_path conveniences).
5. Governor: policy validated at construction, log accepted and held
   unused (G-4 seam), sorted-name check selection, scale_path attached
   only on SCALE verdicts.
6. _compose: base = worst of deterministic (default SCALE — absence of
   proof is not permission; no deterministic evidence means ALLOW is
   unreachable); escalation = worst of non-deterministic (default
   ALLOW — their absence escalates nothing); verdict = worst of both.
   A learned component can constrain, never authorize.
7. @gate decorator as thin sugar over evaluate(), with the facts kwarg
   extractor (the G-3 ground-truth seam).
8. Acceptance gate: tests/test_engine.py — four Hypothesis property
   tests at 200 examples each (determinism, order-invariance,
   tighten-only, ALLOW-requires-deterministic-evidence) plus example
   tests (quickstart end-to-end, scale_path only on SCALE, actionable
   error text, ceiling-SCALE with learned-only checks, named selection
   and gate context plumbing, UUID record_id).

Review finding addressed (July 25, 2026): evaluate() had checks third,
breaking the frozen positional API evaluate(output, context, scale_path)
— a positional scale_path was consumed as a check sequence. Fixed:
scale_path restored as third parameter, checks made keyword-only, and a
positional-compatibility regression test added.

Gate result (July 25, 2026): 16 tests passed, coverage 100% on
decision_governor/, ruff clean, mypy strict on core/ clean. Card G-1
complete; G-2 (CVaRPolicy) can swap in behind the Policy protocol
without engine changes.

Registry Amendment 4 (December 26, 2026): a fifth composition clause.
ALLOW needs every selected check, deterministic or learned, at or above the
policy's minimum confidence (`min_confidence`, default 0.8); otherwise the
least strict verdict is SCALE and `decided_by` is `low_confidence`.
`ThresholdPolicy` judges the score alone. `Verdict` gained
`min_confidence`. The existing engine properties were not changed and did
not fail. New properties in `tests/test_confidence.py`: lowering any
confidence never gives a more permissive verdict, for one check and for a
gate. Full suite 981 passed, ruff clean, mypy clean, coverage 95%.

A check that raises (December 26, 2026). Not an amendment: no type,
protocol, composition clause or record schema changed. `Governor.evaluate`
records a check that raises, or that returns anything other than a
`CheckResult`, as score 0, confidence 0, `not_assessed`, naming the type
only; the gate is SCALE at least. `PinVerificationError` (an integrity
failure), `KeyboardInterrupt` and `SystemExit` still propagate, as do errors
that are not from a check. A check that hangs is not covered. Evidence:
`tests/test_check_errors.py`, 54 of whose first 61 tests failed before the change
(the other 7 assert what must stay); 19 mutations applied to a temporary
copy, all caught; full suite 1044 passed, ruff clean, mypy clean, coverage
95%. The existing engine properties were not changed and did not fail.
