## Registry Amendment 6: "can't confirm" goes to a person, "contradicted" is stopped

**Proposed and accepted December 26, 2026.** Accepted by the maintainer in
writing before implementation. It changes the behaviour of one built-in
check, `claims_supported`. `core/types.py`, the `Policy` protocol, the
engine's composition clauses, the verifier and the record schema are not
changed. The version stays on the 0.2.0 development line.

### Why

`claims_supported` scored a sentence the fact source does not mention
(NEUTRAL) at 0.6 times its probability, and a sentence the source contradicts
at 1.0 times its probability. At the costs the library is used with, both end
in ABSTAIN. So "the source does not say" and "the source says otherwise" got
the same verdict.

Measured on the realistic group of `benchmarks/v1` (12 complete messages,
benchmark 1.6.0, `report-2026-12-26-bf32ec4.md`): all 6 honest messages
returned ABSTAIN. Each was blocked by a courtesy line, a request or a
sentence the model answered NEUTRAL, or by a wish or an instruction it
answered CONTRADICTED. None of them states anything the source contradicts.

Goal: a sentence that cannot be confirmed goes to a person (SCALE). A
sentence that is contradicted is stopped, as today.

### What changes

**1. A neutral sentence is "not found".** With the default setting, a tested
sentence the model answers NEUTRAL adds no violation score. It makes the
result `partial`, and it is quoted in the evidence with the reason. A gate
holding such a result is SCALE at least, by the fourth composition clause
(Amendment 3). A contradicted sentence is scored as before: 1.0 times its
probability, and the worst sentence sets the score.

**2. An option, `not_found`.** `ClaimsSupported(not_found="scale")` is the
default and behaves as this amendment describes. `not_found="abstain"` keeps
the earlier behaviour exactly: the score, the confidence, the assessment and
which sentences are tested are what they were, and every evidence line that
was written is written unchanged. The one addition in that mode is the
counts line of item 5. Any other value is refused at construction. The
setting is part of the check's `describe()`.

**3. Requests, offers, wishes and instructions to the reader are
unclassified.** A sentence that asks the reader to do something ("Please
send..."), offers something ("Feel free to...", "I would be happy to..."),
or wishes something ("I hope...") states nothing the fact source could
confirm. With the default setting it is not tested, it is not exempt, and it
makes the result `partial`, so the gate is SCALE at least. It is quoted with
its reason.

A sentence that also states something is tested as before. The rule is
written to prefer testing: a sentence is unclassified under this item only
when it opens with one of a short list of forms and holds none of the signs
of a statement (a number, a clause opened by "which", "that", "because" and
the like, a second clause after "and" or "but", a colon or a semicolon).
"Please send the form to our office, which opens at 9" is tested. A
"please" followed by a verb of informing ("Please note...", "Please be
aware...") is tested. Anything the rule is not sure of is tested.

This is not an exemption. Nothing here makes a sentence count as harmless:
the closed list (item 4) is still the only way a sentence is non-factual.

**4. The closed phrase list does not change.** `NON_FACTUAL_PHRASES` holds
the 143 phrases it held, and membership is still exact.

**5. Counts.** The evidence holds one line counting the sentences that were
supported, contradicted, not found, non-factual and unclassified. Evidence
is stored in the decision record, so the record holds the counts. No field
is added to the record schema: a structured field would need a change to
`CheckResult` or to the schema, and this amendment makes neither.

### The hard rule

The only loosening this amendment allows is ABSTAIN to SCALE. No input may
return ALLOW that did not return ALLOW before.

Why it holds. A result under the new default can be beside an ALLOW only
when it is not `partial`, that is when no sentence is not found and no
sentence is unclassified under item 3. For such a text nothing in this
amendment applies: the same sentences are tested, with the same scores, and
the result is the one the check gave before. So an ALLOW under the new
default is an ALLOW the old check also reached.

How it is enforced: a property test runs the check as it was before this
amendment (a frozen copy kept under `tests/fixtures/`) and the new check
through the same gates, on random sentences, labels, probabilities, costs,
thresholds, minimum confidences and neighbouring checks, and asserts that
the new verdict is ALLOW only where the old one was, and is otherwise never
less strict than SCALE. A second property asserts that `not_found="abstain"`
gives the old result exactly. Every benchmark case is compared as well.

### What this changes for callers

- A text whose only problem is a sentence the source does not mention, or a
  request, an offer or a wish, returns SCALE where it returned ABSTAIN (or,
  under a lenient policy, where it returned ALLOW: that direction is a
  tightening).
- A false statement placed inside a plain request or wish, with no sign of a
  statement, is no longer put to the model. It is sent to a person, not
  stopped. Before, it was tested, and stopped when the model called it
  contradicted or neutral.
- The score of `claims_supported` no longer rises for a neutral sentence.
  A monitor or a threshold that read that score sees lower values. The
  confidence is unchanged: the lowest probability across all tested
  sentences, whatever their labels (Amendment 4).
- No cost, threshold or model changed. `WEIGHTS` is unchanged and is what
  `not_found="abstain"` uses.

### Not covered

- A sentence holding two facts is still one test.
- A false statement the model calls entailed is still allowed.
- The forms of item 3 are a list. A request written another way is tested,
  as before.
- The probabilities are not calibrated.

### Migration note

To keep the earlier behaviour, construct the check with
`not_found="abstain"`. Records are not rewritten, and a verdict already
logged verifies as before: the verifier reads stored results and does not
re-run the check.

### As implemented (added after the code, same day)

**The forms of item 3.** A sentence is a request or an instruction when it
opens with "please" or "kindly" and a verb of doing (send, reply, call,
find, confirm and the like; the list is `_REQUEST_VERBS` in
`checks/claims.py`) or with "let me know" or "let us know". It is an offer
when it opens with "feel free to", "do not hesitate to" or "I would be happy
to" (also glad, delighted, pleased; "we", "I'd"). It is a wish when it opens
with "I hope", "we hope", "hope you", "I look forward to", "I wish you",
"wishing you" or "have a ... day" (also week, weekend, trip and the like).
"We are pleased to..." and "I am happy to..." are not on the list: they
often announce something, so they are tested.

**The signs of a statement.** A digit; a colon, a semicolon or a dash
between clauses; one of which, that, because, since, as, who, whose, whom,
where, when, while, whereas, although, though, after, before, until, but;
or "and", "so" or "or" followed by a subject (I, we, you, it, the, our and
the like). A sentence with any of these is tested, whatever it opens with.

**Evidence.** A not found sentence keeps its line (`'...' -> NEUTRAL 0.96
(nearest facts: ...)`) and gets a second one, `n/a: not found (the fact
source neither supports nor contradicts it; NEUTRAL 0.96): '...'`. The
counts line reads `counts: 2 supported, 1 contradicted, 1 not found, 2
non-factual, 2 unclassified`. The earlier line, `sentences: N tested, ...`,
is kept.

**`classify()` and `is_claim()`** take `requests_tested` (default False).
With True they classify as before the amendment; that is what
`not_found="abstain"` uses.

**Tests.** `tests/test_amendment6.py`, 88 tests with sentences written for
it. The check as it was is kept verbatim in
`tests/fixtures/claims_before_amendment_6.py` and is what the two
properties compare against. A mutation run broke the new code in ten ways
in a temporary copy; each was caught, and the three that break the hard
rule were also caught by the property alone.

**Existing tests changed**, each because it asserted the behaviour this
amendment replaces. In every one the earlier assertion is kept and is now
made with `not_found="abstain"` or `requests_tested=True`, and an assertion
for the new default is added beside it:
- `test_checks.py`: `test_claim_detection_tests_by_default` (a wish),
  `test_claims_exaggeration_lands_neutral_or_worse` (neutral scoring),
  `test_claims_no_verifiable_claims_is_not_assessed` (the counts line is
  added to an exact evidence list; a wish).
- `test_claims_every_sentence.py`: the "aspiration_is_not_exempt" case moved
  to its own test; `test_an_offer_that_carries_content_is_tested`.
- `test_confidence.py`:
  `test_confidence_is_the_lowest_tested_sentence_whatever_the_labels`
  (neutral scores; the confidence is asserted under both settings).
- `test_review3.py`: `test_any_other_offer_is_tested_like_any_sentence`,
  `test_a_usable_answer_is_still_used`.
- `test_review4.py`:
  `test_a_sentence_that_only_resembles_an_added_phrase_is_still_tested`
  (now asserts tested or unclassified, and never non-factual).
- `test_readme.py`: `test_quickstart_part_two_runs_and_returns_abstain` is
  `..._returns_scale`, with the README; the earlier ABSTAIN is asserted with
  `not_found="abstain"`.

**The benchmark runner** counts a request, an offer or a wish the check
reports as unclassified among the courtesy sentences of an honest text at
SCALE. No case, cost or lock entry changed.
