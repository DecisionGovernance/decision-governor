# Concepts

One page on the words this library uses. Each is defined once here.

## Verdict

What a gate returns for one output or proposed action.

- **ALLOW**: execute as proposed.
- **SCALE**: execute in a constrained form. Usually that means a person
  looks at it first. The gate names the route in `scale_path`; your code
  carries it out.
- **ABSTAIN**: decline, with reasons.

They are ordered: ALLOW is the least strict and ABSTAIN the strictest.

## Gate and check

A **gate** is a set of checks applied to one output. A **check** looks at
the output and returns a result with four parts:

- **score**, from 0 to 1: how likely a violation is.
- **confidence**, from 0 to 1: how sure the check is of its own result.
- **evidence**: lines of text saying what it found.
- **assessment**: what the check did with the output.

## Assessment

- `assessed`: the check read the output completely.
- `partial`: it read part, or could not judge part.
- `not_assessed`: it did not read the output, or could not.
- `not_applicable`: the check can prove there was nothing for it to read.

A gate returns ALLOW only when at least one deterministic check assessed
the output and no check in the gate is `partial` or `not_assessed`.
Unread is not passed.

## Deterministic and learned

A **deterministic** check gives the same result for the same input and has
no model in it: patterns, schemas, allowlists. A **learned** check uses a
model: entailment, embeddings, an LLM judge.

Only deterministic evidence can support ALLOW. A learned check can make a
verdict stricter and cannot make it less strict. A gate with no
deterministic check that assessed the output returns SCALE at best.

## Policy and costs

A **policy** turns one check result into a verdict. `ThresholdPolicy`
compares the score with two fixed thresholds. `CVaRPolicy` compares the
cost of each verdict under a **cost structure**: the cost of each kind of
error and the cost of abstaining, in units you choose. It prices the worst
part of the outcomes (the tail), for each check and for the gate as a
whole.

Risk is the score alone. The confidence is not multiplied into it.

## Minimum confidence

The policy declares a minimum confidence, 0.8 by default. If any check in
the gate reports less, ALLOW becomes SCALE. The value is a policy choice.
The probabilities the checks report are not calibrated. Setting
`min_confidence=0.0` on a policy switches this rule off; it is the one
setting that relaxes a composition rule, and the record then shows 0.

## How a gate's verdict is composed

1. The base is the strictest verdict among the deterministic checks.
2. A learned check can only raise it.
3. With no deterministic check that assessed the output, the ceiling is
   SCALE.
4. Any `partial` or `not_assessed` result turns ALLOW into SCALE.
5. Any check below the minimum confidence turns ALLOW into SCALE (unless
   the policy sets the minimum to 0).

When the policy prices the whole gate, the verdict is the strictest of the
composition above and the gate-level price. `decided_by` in the record
says which of these decided: `per_check`, `aggregate`, `ceiling`,
`not_assessed` or `low_confidence`.

## Claims: supported, contradicted, not found

`claims_supported` compares each sentence of the output with the fact
source you supply.

- **Supported**: the source says so. Counts for nothing.
- **Contradicted**: the source says otherwise. A violation, scored at the
  model's probability. At usual costs the gate returns ABSTAIN.
- **Not found**: the source neither supports nor contradicts it. No score,
  and the result is `partial`, so the text goes to a person: SCALE.
- **Non-factual**: the whole sentence is one of a closed list of phrases
  ("Hello,", "Thank you."). Exempt.
- **Unclassified**: a question, a heading, a greeting with a name, a
  request, an offer, a wish. Not tested and not exempt: the result is
  `partial`, so the text goes to a person.

## Record, bundle, verify

Every decision can be written to a **decision log** as a **record**: the
verdict, each check's result, the policy's parameters and a digest of the
context. An **audit bundle** is an export of records with the schema, the
check descriptions and a hash manifest. **Verify** reads a bundle and
recomputes the verdicts with code that shares nothing with the engine. It
answers PASS, INCOMPLETE or FAIL. See `docs/audit-guide.md`.

## Masking

Before any evidence is stored, whatever the `pii_leak` patterns recognise
(email addresses, phone numbers, SSN-shaped numbers, street addresses) and
every custom term you gave the gate is replaced by a masked form. Anything
else is stored as written.
