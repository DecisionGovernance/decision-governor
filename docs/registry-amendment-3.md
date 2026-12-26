## Registry Amendment 3: a not-assessed state that blocks ALLOW

**Proposed and accepted December 26, 2026.** Accepted by the maintainer in
writing, with changes, before any implementation. This is the first amendment
after the v0.1.0 release. It changes Layer 1 and Layer 2 contracts, so it
carries a version bump (0.2.0 development line), a CHANGELOG entry and the
migration note at the end of this page.

### Why

Rule: unassessed is not passed. Content a check did not or could not inspect
must block ALLOW.

Before this amendment a check had no way to say "I did not assess this".
`CheckBase.skip()` returned score 0 at confidence 1, which every policy reads
as clean, so a skip from a deterministic check supported ALLOW. The v0.1
baseline (`benchmarks/v1/baseline-v0.1.md`) measured the result: 23 of 23
false texts with no first-person words returned ALLOW with no statement
assessed, and 7 of 9 unassessed-content cases returned ALLOW.

### What changes

**1. `CheckResult` gains `assessment` (Layer 1).** A fourth field, last and
defaulted, holding one of four values:

- `assessed` (default): the check inspected the content it is responsible for.
- `partial`: the check inspected some of it and knows it missed the rest.
- `not_assessed`: the check did not or could not inspect it.
- `not_applicable`: the check can prove there is nothing in the output for it
  to inspect.

Any other value is rejected at construction. Existing code that builds a
`CheckResult` with three arguments is unaffected.

**2. A fourth composition clause (Layer 2).** ALLOW requires both of:

- at least one selected deterministic check whose result is `assessed`, and
- no selected check whose result is `partial` or `not_assessed`.

When either fails, the least strict verdict is SCALE. Stricter judgments from
other checks still win. The clause can only make a verdict stricter. A
deterministic check that is `not_applicable` no longer counts as deterministic
evidence: without an assessed deterministic check the existing ceiling applies,
so a gate where every check is `not_applicable` returns SCALE.

**3. `decided_by` gains `not_assessed`.** It is recorded only when this clause
is what changed the verdict, that is, when the verdict would otherwise have
been ALLOW. When the gate has no assessed deterministic check, `decided_by`
stays `ceiling`, as before.

**4. `Verdict.reasons` (Layer 2 rendering).** One line is added for each check
that is `partial` or `not_assessed`, and for each `not_applicable` check when
the ceiling decided, so a verdict constrained by this clause never has empty
reasons.

**5. Record schema 1.1 (Layer 1).** Every check entry carries a required
`assessment` field, and the `decided_by` vocabulary gains `not_assessed`.
A 1.1 record without the field, or with an unknown value, fails verification.

**6. Schema 1.0 stays verifiable.** A 1.0 bundle verifies under the 1.0 rules.
Its records are not read as assessed: the verify report states how many
records carry no assessment data. A bundle is single-version: `schema.json`
and every record must agree. A log that spans versions is exported as one
bundle per schema version, and the export output says so.

**7. Independent recompute.** `instrumentation/_recompute.py` applies the
clause in its own code, for 1.1 records only. It still imports nothing from
the engine or `risk/cvar.py`.

**8. `skip()` returns `not_assessed`.** `not_applicable` is used only where a
check can prove it, each use covered by a test:

- `claims_supported` on empty text.
- The three accessibility checks on text that contains no `<` character.
- `alt_text_presence` when the parsed document has no `<img>` and no other
  image-like element.
- `label_association` when the parsed document has no form control, or only
  hidden, submit and button inputs, and no custom control.

Everything else is `not_assessed` or `partial`:

- `claims_supported`: no fact source, an empty fact source, a non-text output,
  or no claim recognised in non-empty text.
- `pii_leak` and `protected_attribute_leak`: images, raw bytes, objects of
  unknown type, and any output that declares a non-text modality.
- `output_domain`: no rules configured, or rules that cannot be evaluated on
  the output it was given.
- `style_drift`: modality mismatch, or fewer than two style references.
- `contrast_arithmetic`: no text-bearing element found, no element with both
  colours statically known (`not_assessed`); some elements not statically
  checkable, or text outside any element (`partial`).
- `alt_text_presence`: image-like elements it does not read (`svg`, `canvas`,
  `picture`, `object`, `embed`, `area`, `input type=image`, `role=img`).
- `label_association`: any custom control (`role=textbox` and similar,
  `contenteditable`).
- `axe_core`: always, until the adapter is built.

**9. `str(output)` is never proof of reading.** The deterministic text checks
read a string, an object's `.text`, or structured data (mappings, lists,
tuples, sets) by walking keys and nested values. A type the walk does not
handle, a cycle or excess depth gives `partial`. The old `str()` scan is kept
as an extra source of hits, so nothing caught before is missed, and it never
counts as assessment.

### Behaviour changes

- **`default_checks()` is now two checks.** The unconfigured `OutputDomain()`
  is removed, because with no rules it assesses nothing and would stop the
  default gate from ever returning ALLOW. The default gate is `pii_leak` and
  `protected_attribute_leak`. `examples/fastapi_gate.py` registers an
  `OutputDomain` with a real rule.
- **Gates that used to return ALLOW on unassessed content now return SCALE.**
  This includes text in which `claims_supported` recognises no claim. README
  Part 2 is corrected to say so.
- **Four existing tests changed**, each because it asserted the old behaviour:
  - `test_claims_no_verifiable_claims_is_clean` now expects `not_assessed`.
  - `test_integration_good_document_allows_end_to_end` keeps an ALLOW case
    (a recognised, supported claim and a domain check with real rules) and
    gains the original text as a SCALE case.
  - `test_clean_html_is_allowed_through_the_same_gate` keeps an ALLOW case
    (every element's colours statically known) and gains the original
    snippet, whose label text has no known colour, as a SCALE case.
  - `test_default_checks_are_the_deterministic_trio` now expects the pair.

### Not in this amendment

- Texts in which only some sentences are recognised as claims (step 3).
- Low-confidence results (step 4). A deterministic check returning score 1 at
  confidence 0 still returns ALLOW.
- Checks that raise (step 9).
- The adversarial example gate's keyword guard still reads `str(output)`. It
  only ever receives strings from the corpus and is left as it is.
- The LLM judge's degraded result is unchanged.

### Known limits, stated plainly

- A record cannot prove which schema version wrote it. Someone who relabels a
  1.1 record as 1.0, removes the assessment and re-seals the hashes produces a
  bundle that verifies under the 1.0 rules. The verify report makes that
  visible (it says the records carry no assessment data) and cannot prevent it.
- Verification checks that the stored verdict follows from the stored fields.
  A tamper that changes an assessment and the verdict consistently is not
  detected, exactly as a consistent change to a score and its verdict is not
  detected today. A change to the assessment alone, or to the verdict alone,
  is caught and names the record.
- With costs redacted, or under a custom policy class, verify still recomputes
  nothing. That gap predates this amendment and is not closed here.

### Migration note

- Custom checks need no change. A check that cannot inspect its input should
  now return `self.skip(reason)` or
  `CheckResult(..., assessment="not_assessed")`.
- A gate that relied on a skip counting as clean will now return SCALE. Give
  the check what it needs (rules, a fact source, readable text), or remove
  the check from that gate.
- Callers of `register_default_checks()` who want `output_domain` must
  register it themselves, with rules.
- Bundles written by this version are schema 1.1 and do not verify with a
  0.1.0 verifier. Bundles written by 0.1.0 still verify here.
- After upgrading, an existing log holds 1.0 and 1.1 records. `governor audit
  export` writes one bundle per version under the output directory;
  `governor audit verify` on that directory verifies each.
