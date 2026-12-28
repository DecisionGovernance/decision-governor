## Registry Amendment 5: a near-tie goes to the stricter verdict

**Proposed and accepted December 26, 2026.** Accepted by the maintainer in
writing before implementation, with the tolerance and the treatment of older
records decided. It changes Layer 2 behaviour (`CVaRPolicy`) and the
verifier. `core/types.py`, the engine's composition clauses and the record
schema are not changed. The version stays on the 0.2.0 development line.

### Why

`CVaRPolicy` picks the cheapest verdict and breaks a tie toward the stricter
one. The costs are floats. The engine priced a one-check gate with a closed
form, `(p / alpha) * cost`, and the verifier by enumeration,
`p * cost / alpha`. The two differ in the last digit for some inputs, so an
exact comparison let that digit choose the verdict, and the two sides chose
differently. With error cost 1000, abstention 30 and score 0.0025 the engine
wrote SCALE, the verifier recomputed ABSTAIN, and export refused an honest
log. On a grid of 60,000 one-check gates (20 error costs, 20 abstention
costs, 150 scores; `tests/test_review4.py`) 10 disagreed.

### What changes

**1. A tie is two costs within a relative tolerance.** In
`CVaRPolicy.judge` and `CVaRPolicy.judge_gate`, every verdict whose cost is
within `NEAR_TIE_REL_TOL = 1e-9` of the cheapest, relative to the larger of
the two costs, is tied with it, and the strictest tied verdict is chosen.
The value was approved by the maintainer. It is not a risk threshold and is
not tuned: it says how close two floats must be to count as equal.

**2. The verifier applies the same rule from its own code.**
`instrumentation/_recompute.py` holds its own constant and its own
comparison, written from this text. It still imports nothing from the engine
or `risk/cvar.py`, and it still prices a one-check gate by enumeration.

**3. Records of schema 1.2 must hold the stricter verdict.** A 1.2 record on
the lenient side of a near-tie fails verify.

**4. Records of schema 1.0 and 1.1 may hold either tied verdict.** They were
written by engines that compared exactly, so an honest one could have chosen
either. For such a record verify accepts each tied per-check decision, and
each (verdict, decided_by) pair that follows from the stored per-check
decisions and any tied gate verdict. It prints one note saying how many
records this applied to. A verdict that is not one of the tied ones is a
mismatch as before, and a record with no near-tie gets no latitude.

### What this changes for callers

- A gate whose two cheapest verdicts cost the same to nine digits now
  returns the stricter one. Before, an exact tie already did; a near-tie
  went to whichever side the last digit fell. The reported gate returns
  ABSTAIN where it returned SCALE. No verdict becomes less strict.
- No cost, weight or threshold changed.
- `ThresholdPolicy` is not changed. It compares one number with a threshold,
  and both sides compute that number the same way.
- The per-check ceiling comparison is not changed. Both sides compute it
  with the same expression.

### Migration note

A schema 1.2 record written before this change by the 0.2.0 development
line, at a near-tie where the engine chose the less strict verdict, now
fails verify. Such a record is exactly the kind export refused before, so a
bundle holding one could not have been produced by `export`. Logs are not
rewritten.

### Not covered

- Two costs whose relative distance is itself within a float's last digit of
  1e-9 can still be read as tied by one side and not by the other.
- A custom policy breaks its own ties; verify does not recompute it.

### Tests

`tests/test_review4.py`: the reported gate, the 60,000-gate grid with 0
disagreements, a multi-check near-tie, an honest 1.0 and 1.1 record on each
side of a near-tie, a tampered one outside it, a 1.2 record on the lenient
side, and the import ban.
