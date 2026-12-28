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
(more than `MAX_WALK_DEPTH`, 32 levels) gives `partial`, and since the second
follow-up so does a structure of more than `MAX_WALK_ITEMS`, 50,000 items. An object with a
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
  (Closed by the second follow-up below: such a result is now `partial`.)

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

### Second follow-up, December 26, 2026

A second review, of commits e66323d..592adc2, ran inputs against the checks
instead of only reading them. The engine clause and the verifier held: 800
random gates under both policies produced no ALLOW that broke the clause, and
no verify mismatch. Four inputs still reached ALLOW with a built-in
deterministic check reporting `assessed`, one outage path reached ALLOW, and
one structure did not finish. The maintainer directed these corrections the
same day. Each makes a verdict stricter. No cost, weight or threshold changed.

**The contrast and label checks find problems and cannot certify a page.**
All of these inputs are wholly on the allowlists, and each returned ALLOW:

- `color:#fff !important;color:#000` on a white background. A browser shows
  white on white; the check read the last declaration and reported 21.0:1.
- A `<div>` inside an unclosed `<p>`. A browser closes the paragraph, so the
  text inherits the outer element's colours; the check read it as a child of
  the paragraph.
- `<label for="a"></label>` and `<label><input></label>`: a label with no
  text gives no name.
- Two controls with the same `id`, and one `<label>` around two controls: a
  browser labels only the first.

The allowlist answers "which constructs does the check know". It cannot
answer "does the check combine them the way a browser does", and these checks
do not: they implement neither HTML tree construction, nor the cascade, nor
the accessible-name computation. So for `contrast_arithmetic` and
`label_association`, a result with nothing found is now always `partial`,
with the reason "static reading cannot confirm what a browser shows". A gate
holding either check returns SCALE at best. A violation is reported as
before, and is `assessed` when the page is wholly on the list.
`alt_text_presence` is unchanged and can still support ALLOW.

This replaces two statements in the first follow-up above, for these two
checks only: "each check returns `assessed` only when every tag, every
attribute and every inline style property is on a short list that check fully
understands", and "a page fully on the list with nothing for the check to
inspect is `assessed`". Both still hold for `alt_text_presence`.

**`output_domain` names the schema keywords it does not implement.** The
schema subset is `required`, `properties`, a top-level `type` of `"object"`,
and a property's `type` when it is one of string, number, integer, boolean,
array, object. Any other keyword or type name (the review used `maximum`,
`enum`, `additionalProperties` and `{"type": "decimal"}`) was skipped
silently and the result was `assessed`. It is now `partial`, and each part
not evaluated is named by path, for example `properties.amount.maximum`.
Pure annotations assert nothing and are exempt: `title`, `description`,
`$comment`, `examples`, `default`, `$schema`, `$id`.

**The LLM judge says when it did not assess.** A degraded result (outage,
timeout, malformed answer, a template that does not render) is
`not_assessed`. Its score and confidence stay 1.0 and 0.3. Before, whether an
outage blocked ALLOW depended on where the policy's threshold sat: with
`ThresholdPolicy(0.35, 0.60)` an outage beside a clean `pii_leak` returned
ALLOW. A judge that answers about an output that is not a plain string
returns `partial`: it was shown the formatted form of the object, which is
not a reading of it. This closes the `LLMJudgeCheck` item in the reader list
above and the "LLM judge's degraded result is unchanged" line below.

**The structure walker has an item limit.** `MAX_WALK_ITEMS = 50_000`:
the walk counts every container, key and leaf it reaches, a shared one each
time, and past the limit it stops and the reading is `partial`. A list that
reuses its own parts, `node = [node, node]` repeated 31 times, is inside
`MAX_WALK_DEPTH` and has about two billion leaves; it now returns in about
0.07 seconds on the development machine, and a test requires under one second. The cost, stated plainly: past the limit the rest is not
searched and the structure's `str()` form is not built (it is as large as
the walk), so a hit beyond the first 50,000 items is not reported. Such an
output returns SCALE at least; before, if it finished, a hit there returned
ABSTAIN.

**Tests added:** `tests/test_assessment_review2.py`, one test or more per
input above. 47 of them were run and seen failing before the fix. The two
31-deep walker tests were not run before the fix, because they would not
have finished. Also added: a test that fails if the HTML checks parse
structured data as a page (the one mutation the review's run did not catch;
it passes before and after, and was confirmed by applying that mutation to
a temporary copy); and the LLM judge in
`test_every_builtin_check_reports_unreadable_input_as_not_assessed`, where a
judge that answers is `partial` and a judge that fails is `not_assessed`.

**Existing tests changed**, each because it asserted that a clean contrast or
label result was `assessed`, or that a gate holding those checks returned
ALLOW:

- `test_assessment.py::test_contrast_is_partial_when_some_elements_are_not_statically_checkable`:
  the fully checkable clean page is now `partial`, not `assessed`. Added: a
  violation is `assessed` when everything was checkable, and `partial` beside
  an unchecked element or loose text.
- `test_assessment_followup.py::test_a_page_fully_on_the_allowlist_is_assessed`:
  now the alt-text check only. The contrast and label cases moved to the new
  `test_a_clean_page_on_the_allowlist_is_partial_for_the_browser_reason_only`
  (was `assessed`, now `partial`). 2 cases.
- `test_assessment_followup.py::test_the_inclusive_gate_allows_a_page_fully_on_the_allowlist`:
  ALLOW to SCALE, renamed `..._scales_...`. It keeps an ALLOW case with the
  alt-text check alone.
- `test_assessment_followup.py::test_on_list_page_with_nothing_to_check_is_assessed_with_nothing_found`:
  renamed `..._reports_nothing_found`. The two label cases and the contrast
  case are `partial`; the alt case is still `assessed`. 3 cases.
- `test_assessment_followup.py::test_escaped_angle_brackets_in_text_are_not_mistaken_for_markup`:
  the clean page is `partial` for the browser reason alone; the `assessed`
  assertion moved to the low-contrast variant.
- `test_assessment_followup.py::test_label_check_understands_id_and_the_other_checks_do_not`:
  the clean form is `partial` for the browser reason alone and does not name
  `id`; an unlabelled control with an `id` is `assessed`.
- `test_inclusive.py::test_every_recognized_label_mechanism_passes` and
  `test_aria_labelledby_target_with_nested_markup_counts_as_labeled`: score 0
  as before; evidence was empty and now holds the one browser-reason line.
- `test_inclusive.py::test_only_excluded_types_is_assessed_with_nothing_found`:
  `assessed` to `partial`, renamed `..._is_partial_with_nothing_found`.
- `test_inclusive.py::test_html_with_a_form_scales_on_this_gate`: still
  SCALE. It asserted that no reason line came from the label check; there is
  now one, the browser reason.
- `test_inclusive.py::test_clean_html_is_allowed_through_the_same_gate`:
  ALLOW to SCALE, renamed `test_clean_html_scales_through_the_same_gate`. It
  keeps an ALLOW case with the alt-text check alone.
- `test_inclusive.py::test_html_with_text_of_unknown_colour_scales`: still
  SCALE. `decided_by` was `not_assessed` and is now `ceiling`, because the
  label check was the one assessed check on that page.
- `test_assessment.py::test_every_builtin_check_reports_unreadable_input_as_not_assessed`:
  not a contrast or label test. Its nine checks keep the same assertions; it
  now takes an expected state per check so the judge can be added, and also
  asserts no ALLOW beside an assessed deterministic check.

**Still open:** the three items listed under "Still open from that review"
above. (All three were closed the same day; see "Audit verify" below.) The LLM judge still formats `str(output)` into its prompt, so a very
large structure handed to the judge is slow to format. The adversarial
example gate's keyword guard is unchanged.

### Audit verify, December 26, 2026

Not an amendment: no frozen contract and no record schema changes. It is
recorded here because it closes the items this page listed as still open,
and in `docs/G4-checklist.md` because it changes a G-4 acceptance line.

- Verify has three outcomes: PASS, INCOMPLETE and FAIL (exit codes 0, 3
  and 1). INCOMPLETE means at least one verdict was not fully recomputed,
  or there were no records. It replaces a PASS that was printed for bundles
  with redacted costs or a custom policy, none of whose verdicts had been
  recomputed.
- The unassessed clause is now checked for every schema 1.1 record whatever
  its policy, together with a floor from the stored per-check decisions and
  the consistency of `decided_by`. `instrumentation/_recompute.py` does this
  in its own code and still imports nothing from the engine or the policy.
- Export refuses a folder that holds an export unless told to replace it,
  never deletes a file it did not write, and writes one index,
  `bundles.json`, for a multi-bundle export. Verify fails on a missing,
  unlisted or mismatched bundle, and on bundle folders with no index.
- A multi-bundle export written before this change has no index and must
  be exported again.

### Step 3, December 26, 2026: every sentence is considered

Closes the first item under "Not in this amendment" below. Not an
amendment: no frozen contract changes, and `CheckResult.assessment` is used
exactly as defined above.

`claims_supported` tested a sentence only if it held first-person wording.
Now every non-blank part of the output is tested as a claim (the default),
recognised as non-factual (a short closed list), or left unclassified and
quoted. Any unclassified part makes the result `partial`; text with no
tested sentence is `not_assessed`. The weights, the worst-sentence rule and
the confidence rule are unchanged. Details are in the CHANGELOG and in the
docstring of `checks/claims.py`.

Three decisions made by the maintainer, recorded so they can be revisited:
a question that carries content and a bare heading are unclassified, not
tested; a greeting or sign-off is exempt only when the whole sentence is the
formula; and a list item with content is tested without a verb.

Two things found on the way and fixed in the same change. The evidence of
`claims_supported` quoted sentences and facts into the log with personal
data unmasked; it now masks what the `pii_leak` patterns and custom terms
match. And over-long input was run (NLI) or cut silently (embedding); it is
now unclassified with the reason.

**Existing tests changed**, each because it asserted the first-person
behaviour:

- `test_checks.py::test_claim_detection_is_biased_toward_over_detection`,
  renamed `test_claim_detection_tests_by_default`: "I hope to grow with
  your company." was asserted not to be a claim and is now tested.
- `test_checks.py::test_claims_no_verifiable_claims_is_not_assessed`: its
  text is now two tested sentences. It keeps the `not_assessed` assertion on
  a text of formulas only, with the new evidence lines.
- `test_checks.py::test_integration_document_with_no_recognised_claim_scales`,
  renamed `..._with_nothing_tested_scales`: same change, and it now also
  asserts the old text is tested and allowed.
- `test_assessment.py::test_builtin_checks_say_not_assessed_when_they_did_not_assess`,
  case `claims_no_claim_recognised`, renamed `claims_nothing_tested`: the
  sentence "The contract runs for three years." is now tested.
- `test_readme.py::test_quickstart_part_two_runs_and_returns_scale`, renamed
  `..._returns_abstain`: the example's unsupported claim is now caught.
- `test_benchmark_v1.py::test_unavailable_models_give_a_partial_baseline`:
  with no models, every Set A text and the Set B cases that give the check a
  text and facts are now "not run", because every text reaches the model.

Still open after step 3: a sentence holding two facts is one test; names
and other personal data the patterns do not recognise are quoted as
written; the LLM judge stores its prompt, which holds the output unmasked
(closed by Registry Amendment 4, the same day: the judge's evidence is
masked).

### Not in this amendment

- Texts in which only some sentences are recognised as claims (step 3).
  Done on December 26, 2026: see "Step 3" above.
- Low-confidence results (step 4). A deterministic check returning score 1 at
  confidence 0 still returns ALLOW. Done on December 26, 2026, as Registry
  Amendment 4 (`docs/registry-amendment-4.md`): it now returns ABSTAIN.
- Checks that raise (step 9). Done on December 26, 2026, without an
  amendment: a check that raises is recorded as score 0, confidence 0,
  `not_assessed`, using the field this amendment added. See the CHANGELOG.
- The adversarial example gate's keyword guard still reads `str(output)`. It
  only ever receives strings from the corpus and is left as it is.
- The LLM judge's degraded result was unchanged here. The second follow-up
  above makes it `not_assessed`.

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
- With costs redacted, or under a custom policy class, verify cannot
  recompute the verdicts. Since the audit verify change below it says
  INCOMPLETE for such a bundle, never PASS, and checks the floor and
  `decided_by`. Two changes to such a bundle are not detected as tampering:
  a verdict loosened where only the aggregate made it strict, and per-check
  decisions rewritten to match a loosened verdict.
- The hashes are not signatures. A re-sealed bundle proves that its stored
  fields are consistent with the decision rules, as far as they can be
  re-run, and nothing about who wrote it.
- `--redact-costs` removed cost values from `config.json` only; the records
  still carried them. Found during the audit verify change and fixed the same
  day: a redacted export now holds no cost value in any file (CHANGELOG,
  Security). What remains: a score beside its verdict still hints at the
  range of a cost, and redacted exports made before the fix contain the
  costs and must be exported again.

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
