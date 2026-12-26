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

**8. `skip()` returns `not_assessed`.** `not_applicable` has exactly one use
among the built-in checks, covered by a test: `claims_supported` on a plain
string that is empty or only whitespace. (As first written, this amendment
also used it in the accessibility checks. The follow-up below removed those
uses, because none of them was provable.)

Everything else is `not_assessed` or `partial`:

- `claims_supported`: no fact source, an empty fact source, a non-text output,
  no claim recognised in non-empty text (`not_assessed`); an object whose
  `.text` was tested (`partial`).
- `pii_leak` and `protected_attribute_leak`: images, raw bytes, objects of
  unknown type, and any output that declares a non-text modality
  (`not_assessed`); an object read through its `.text` (`partial`).
- `output_domain`: no rules configured, or rules that cannot be evaluated on
  the output it was given.
- `style_drift`: modality mismatch, or fewer than two style references.
- The three accessibility checks: see the follow-up below.
- `axe_core`: always, until the adapter is built.

**9. `str(output)` is never proof of reading.** Only two things can be
assessed by the deterministic text checks: a string, and structured data
(mappings, lists, tuples, sets) that the walker reads completely, keys and
nested values alike. A type the walk does not handle, a cycle or excess depth
(more than `MAX_WALK_DEPTH`, 32 levels) gives `partial`. An object with a
`.text` attribute is searched and returns `partial`, because its other fields
were not read. The old `str()` scan is kept as an extra source of hits, so
nothing caught before is missed, and it never counts as assessment.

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

### Follow-up, December 26, 2026

A review of the first implementation found paths to ALLOW for content that
was not read. The maintainer directed these corrections the same day. They
tighten the amendment and change no cost, weight or threshold.

**Objects.** An object with a `.text` attribute was treated as fully read
when only that attribute had been searched, so PII in another field reached
ALLOW. It now returns `partial`. A string, or a `str` subclass, that declares
a non-text modality (on itself or through `context["output_modality"]`) is no
longer read as text: it returns `not_assessed`. `claims_supported` returns
`not_applicable` only for a plain string that is empty or whitespace. Callers
holding a response object should pass its text to the gate, not the object.

**HTML checks: an allowlist replaces the search for exceptions.** The first
implementation listed the constructs it could not read and treated every
other page as understood. That is the wrong way round: `<image>`, `<amp-img>`,
a `<style>` rule, a `class`, a `<font color>`, a `bgcolor` and a duplicated
attribute each slipped through. Now each check returns `assessed` only when
every tag, every attribute and every inline style property in the document is
on a short list that check fully understands. Anything else gives `partial`:
`<style>` and `<link>`, `class`, `id` (outside the label check, which
understands it), `<font>`, `bgcolor`, scripts, custom elements, comments,
declarations other than `<!DOCTYPE html>`, unknown tags, markup the parser
could not parse, and duplicate attributes. For a duplicate attribute the
first value is read, as browsers do. A violation found is still reported
whatever the assessment.

- A page fully on the list with nothing for the check to inspect is
  `assessed`, with nothing found.
- Text with no markup is `not_assessed`.
- `not_applicable` is no longer used by any HTML check.
- `contrast_arithmetic` additionally returns `not_assessed` when no element
  has both colours statically known, and `partial` when some do not or when
  text sits outside every element.

The lists are deliberately short. Inline style understands `color` and
`background-color` only, so most styled HTML written for real mail clients
will return `partial` and be sent to a person. Widening a list is a separate
decision, made one construct at a time with a test.

**Scope of the promise.** "Unassessed is not passed" is a promise about the
built-in checks. `assessment` defaults to `assessed`, so a custom check
vouches for itself unless it sets the field: a custom deterministic check
that returns a clean result without looking still supports ALLOW.
`extract_text()` now warns when it falls back to `str()`, because that
fallback is not a reading of the object.

**`style_drift` and `claims_supported` (added the same day).** `style_drift`
now follows the same reading rule when its embedder is a text embedder: a
plain string is assessed, an object is compared through its `.text` and
returns `partial`, and anything else (including an output merely declared as
text) is `not_assessed`. The embedder is handed the text, never the object.
A declared non-text modality still returns `not_assessed`, as before. One
path is deliberately unchanged: a non-text embedder still receives a matching
declared output as its native object and scores it, because that is the
embedder seam and no text reading is involved. Listing every remaining read
of `.text` found one more case, now closed: `claims_supported` read the
`str()` form of bytes or a number when the context declared the output as
text. It returns `not_assessed`.

What each remaining reader returns:

- `read_output()` (used by `pii_leak`, `protected_attribute_leak`,
  `output_domain` and the three HTML checks): string, assessed; structure
  walked completely, assessed; `.text` object, partial; everything else,
  not_assessed.
- `claims_supported` and `style_drift` (text embedder): string, assessed;
  `.text` object, partial; everything else, not_assessed.
- `extract_text()`: a public helper, no longer used by any built-in check. It
  returns text and warns on its `str()` fallback; it sets no assessment.
- The adversarial example gate's keyword guard uses `extract_text()` and
  returns the default, assessed, for any input. It only receives corpus
  strings.
- `LLMJudgeCheck` formats `str(output)` into its prompt and returns the
  default, assessed. It is a learned check, so it cannot support ALLOW, but
  it does not flag an object it only saw as a string. Left for step 4.

**Tests changed by the follow-up**, each because it asserted behaviour the
follow-up removed:

- `test_alt_skips_on_non_html_and_on_no_images`: a page with no images is now
  assessed with nothing found, not a skip.
- `test_only_excluded_types_means_skip_not_pass`: a form with only hidden and
  submit inputs is now assessed with nothing found. Renamed to say so.
- `test_alt_clean_doc_passes` and
  `test_clean_html_is_allowed_through_the_same_gate`: their fixture used
  `id`, which only the label check understands. Each keeps its original
  assertion on a fixture that is fully on the lists.
- `test_extract_text_handles_objects_and_fallback`: now also requires the
  warning.
- In `tests/test_assessment.py`, the tests of the removed `not_applicable`
  uses and of `.text` objects being assessed were replaced, and the tests a
  mutation run showed to be too weak were rewritten
  (`tests/test_assessment_followup.py`).

**Still open from that review** (next step): `governor audit verify` on a
directory that holds a stale bundle beside per-version bundles verifies only
the stale one; a per-version bundle whose manifest is missing is skipped
silently; and the unassessed clause is not checked for records decided under
a custom policy.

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
