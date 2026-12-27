# Upgrading from 0.1.0 to 0.2.0

0.2.0 changes behaviour. Most changes make a verdict stricter. Read this
page before upgrading a gate that is in use, and run your own cases through
both versions before you switch.

The short version:

- Expect more SCALE. Content a check did not read, a check that is not
  sure, and a claim the fact source does not confirm all go to a person
  now.
- Expect some ABSTAIN where 0.1.0 returned ALLOW: false statements that
  0.1.0 never tested are now tested.
- `governor audit verify` can exit with 3, and `governor audit export`
  refuses a folder that already holds an export.
- Registering two checks under one name is now an error, `DuplicateCheck`.
- Treat logs and bundles written by 0.1.0 as described under "Old logs and
  exports" below.

## 1. Verdicts that change

Each line gives the 0.1.0 result first.

| Situation | 0.1.0 | 0.2.0 |
|---|---|---|
| A deterministic check skipped the output (an image, raw bytes, an unknown object, `output_domain` with no rules) | ALLOW | SCALE |
| A response object with a `.text` attribute is passed to the gate | read as text, ALLOW possible | `partial`, SCALE. Pass the text itself |
| `claims_supported` with no fact source, or with text in which it tested nothing | ALLOW beside a clean deterministic check | SCALE |
| A sentence with no first-person wording states something false | not tested, ALLOW | tested; ABSTAIN when contradicted, SCALE when not found |
| A sentence with "I" or "we" and something verifiable (a number, a date, a title) | tested | tested, as before |
| A sentence the fact source neither supports nor contradicts | ABSTAIN at usual costs when tested | SCALE (not found) |
| A question, a greeting or sign-off with a name, a request, an offer, a wish | usually not tested, so ALLOW (one that held "I" or "we" and something verifiable was tested) | unclassified, SCALE |
| A second check registered under a name already in use | replaced the first silently; the first check's results were lost | raises `DuplicateCheck`; nothing changes |
| A shipped model-backed check, with the `llm` extra not installed | the exception left `evaluate` | `not_assessed`, SCALE at least; the evidence and the warning name the check and give `pip install "decision-governor[llm]"` |
| Any check reports a confidence below 0.8 | cheaper, ALLOW more likely | SCALE at least |
| A check at score 1 and confidence 0 | ALLOW | judged on the score: ABSTAIN at usual costs |
| A check raises an exception | the exception left `evaluate` | recorded as `not_assessed`, SCALE at least |
| The LLM judge has an outage or a malformed reply | ABSTAIN under some policies | `not_assessed`, SCALE at least |
| `contrast_arithmetic` or `label_association` finds nothing | ALLOW | `partial`, SCALE |
| HTML with a tag, attribute or style the check does not know | ALLOW possible | `partial`, SCALE |
| `output_domain` with a schema keyword it does not implement, or an unknown rule name | ignored | `partial`, SCALE |
| Two verdict costs equal to nine digits (`CVaRPolicy`) | whichever the last digit favoured | the stricter one |
| A custom term wrapped over two lines, or `custom_terms` given as one string | missed, or matched letter by letter | found as one term |

A complete message written as people write them, with a greeting, a
sign-off and courtesy lines, usually returns SCALE in 0.2.0. On the
benchmark's realistic group all 6 honest messages did.

One more change is not a verdict but an error: registering a second check
under a name already in use raises `DuplicateCheck` (section 4, item 10).

When the `llm` extra is not installed, a shipped model-backed check is
recorded as `not_assessed` (SCALE at least), and its evidence and the
warning now say which check could not run and how to install the extra:
`pip install "decision-governor[llm]"`.

## 2. New defaults

- **`min_confidence` is 0.8** on `ThresholdPolicy` and `CVaRPolicy`. A
  custom policy that declares none is given 0.8 by the engine.
- **Risk is the score alone.** The confidence is no longer multiplied into
  it. A check that means "probably fine" must lower its score.
- **`ClaimsSupported(not_found="scale")`.** A not found sentence sends the
  text to a person.
- **`default_checks()` returns two checks**, `pii_leak` and
  `protected_attribute_leak`. The unconfigured `OutputDomain()` was
  removed, because with no rules it assesses nothing.
- **`skip()` returns `not_assessed`**, which blocks ALLOW.
- **Export refuses a folder that is not empty.**

## 3. Keeping earlier behaviour, where that is possible

- `ClaimsSupported(not_found="abstain")` scores a not found sentence as
  before (0.6 of its probability) and tests requests, offers and wishes.
- `min_confidence=0.0` on a policy switches the minimum off. The record
  then shows 0. Risk is still the score alone.
- There is no setting that lets a gate return ALLOW on content a shipped
  check did not read, and none that restores score times confidence.

## 4. What a custom check must do

The promise that unread content is not allowed covers the shipped checks.
Your check vouches for itself.

1. **Say what you did.** `CheckResult` has a fourth field, `assessment`,
   which defaults to `assessed`. If your check did not look at the output,
   or could not read it, return `self.skip(reason)` (with `CheckBase`) or
   set `assessment="not_assessed"`. If it read part, use `partial`.
2. **Do not read `str(output)` and call it a reading.** `extract_text()`
   now warns when it falls back to `str()`. Use `read_output()` from
   `decision_governor.checks._base`, or handle only strings and skip the
   rest.
3. **Evidence is a list of strings.** Anything else is not stored, and the
   check is recorded as `not_assessed`.
4. **Evidence is masked by the engine**, with the `pii_leak` patterns and
   every custom term the gate knows. If your check takes sensitive terms,
   expose them through a `sensitive_terms()` method. If it cuts or splits
   text before quoting it, mask the whole text first
   (`decision_governor.core.masking.quote`): half an email address is not
   recognised as one.
5. **An exception no longer ends the evaluation.** It is recorded as score
   0, confidence 0, `not_assessed`, with the exception's type and never its
   message. If you relied on the exception reaching your code, read the
   verdict's records. An `IntegrityFailure` still propagates.
6. **With `@gate`, your function has already run** when a check fails. Read
   the decision before using the output.
7. **`deterministic` is trusted.** Set it to True only for a check that
   gives the same result for the same input with no model in it.
8. **`describe()` should return a mapping and not raise.** If it raises,
   the record names the exception type in its place.
9. **Report a confidence on a scale where 0.8 means what you intend.** One
   minimum applies to every check.
10. **Give every check its own name.** `gov.register()` raises
    `DuplicateCheck` when a different check object is registered under a
    name already in use. In 0.1.0 the second check replaced the first
    without a word, and the first check's results stopped reaching the
    verdict. Registering the same object twice is harmless. To replace a
    check on purpose, write `gov.register(check, replace=True)`.
11. **Do not call `register_default_checks(gov)` after registering your own
    `PIILeak` or `ProtectedAttributeLeak`.** In 0.1.0 that swapped your
    configured check for an unconfigured one (your custom terms were
    dropped). It now raises `DuplicateCheck`. Register the defaults first
    and replace explicitly, or register only your own.

## 5. If you feed your own results to Governor

Some callers use none of the shipped checks. They compute results
elsewhere, wrap each in a small object with `name`, `deterministic` and
`run()`, and give Governor a policy of their own. `tests/test_external_adapter.py`
fixes what such a caller can rely on, with a table of 24 cases. The same
table was run on the v0.1.0 tag on 2026-12-26. Thirteen cases give the same
verdict and reasons in both versions. These eleven differ:

| Case | 0.1.0 | 0.2.0 | Reason line added in 0.2.0 |
|---|---|---|---|
| A deterministic result marked `not_assessed`, beside a deterministic pass | ALLOW | SCALE (`not_assessed`) | `schema -> not_assessed: <your evidence>` |
| A non-deterministic result marked `not_assessed`, beside a deterministic pass | ALLOW | SCALE (`not_assessed`) | `model -> not_assessed: <your evidence>` |
| Only one deterministic result, marked `not_assessed` | ALLOW | SCALE (`ceiling`) | `rules -> not_assessed: <your evidence>` |
| A result marked `not_assessed`, beside a failure | ABSTAIN | ABSTAIN | the failure's line as before, plus `schema -> not_assessed: <your evidence>` |
| A deterministic result marked `partial`, beside a deterministic pass | ALLOW | SCALE (`not_assessed`) | `schema -> partial: <your evidence>` |
| A non-deterministic result marked `partial`, beside a deterministic pass | ALLOW | SCALE (`not_assessed`) | `model -> partial: <your evidence>` |
| One deterministic pass whose evidence is a tuple | ALLOW | SCALE (`ceiling`) | `rules -> not_assessed: n/a: check returned evidence of type tuple, not a list of strings; its evidence was not stored and the output counts as not assessed` |
| A deterministic pass whose evidence is a tuple, beside another pass | ALLOW | SCALE (`not_assessed`) | the same line, for that check |
| One deterministic pass at confidence 0.79 | ALLOW | SCALE (`low_confidence`) | `rules -> low_confidence: confidence 0.790 is below the minimum 0.800` |
| A non-deterministic pass at confidence 0.79, beside a deterministic pass | ALLOW | SCALE (`low_confidence`) | `model -> low_confidence: confidence 0.790 is below the minimum 0.800` |
| A result that is `partial` and at confidence 0.79, beside a pass | ALLOW | SCALE (`not_assessed`) | both lines: `schema -> partial: ...` and `schema -> low_confidence: ...` |

In 0.1.0 the three assessment cases could not be expressed at all:
`CheckResult` had no `assessment` field, so a wrapper had no way to say
"this result is not a reading", and the gate returned ALLOW. What this
means for your adapter:

- **Pass evidence as a list of strings.** A tuple, or any other type, is
  not stored, the result counts as `not_assessed`, and every gate holding
  it returns SCALE at best. This is the change most likely to surprise an
  adapter that worked on 0.1.0: `list(evidence)` fixes it.
- **Set `assessment` on every result you did not fully compute.** It
  defaults to `assessed`, so a result you pass without it vouches for
  itself.
- **Report confidence on a scale where 0.8 is your bar**, or set
  `min_confidence` on your policy (an attribute from 0 to 1). A policy
  that declares none is given 0.8. Exactly 0.8 passes; 0.79 does not.
- **Mark a result `deterministic` only when it is.** ALLOW needs at least
  one deterministic result that passed and was assessed. Passes from
  models alone give SCALE, in both versions.
- Unchanged in both versions: all passing with a deterministic pass is
  ALLOW; any failure is ABSTAIN under a pass/fail policy, whatever is
  beside it; non-deterministic passes alone are SCALE.
- One thing to know: a SCALE decided only by the ceiling (no deterministic
  result at all, nothing unassessed) carries no reason line. Read
  `verdict.decided_by`.

## 6. What a custom policy must know

- `judge` answers are converted to `Decision`. The strings "allow", "scale"
  and "abstain" are accepted; anything else raises `InvalidPolicy`.
- Do not multiply a risk by a confidence. The engine's promise that a lower
  confidence never loosens a verdict does not cover a policy that does.
- A policy may declare `min_confidence`, a number from 0 to 1.
- `governor audit verify` does not recompute a custom policy's verdicts.
  Bundles decided under one are INCOMPLETE.

## 7. The command line and the audit API

- **Three outcomes.** `governor audit verify` prints PASS (exit 0), FAIL
  (exit 1) or INCOMPLETE (exit 3). A script that tested for exit 1 must
  also handle 3. `VerifyResult.status` holds the word; `VerifyResult.passed`
  is True for PASS only.
- **Bundles that printed PASS and now print INCOMPLETE:** any bundle
  exported with `--redact-costs` under `CVaRPolicy`, any bundle decided
  under a custom policy class, and any bundle with no records.
- **`--replace`.** `governor audit export` refuses a folder that already
  holds an export unless `--replace` is given (`replace=True` in the API).
  A folder holding any file the tool did not write is always refused. New
  error type: `ExportRefused`.
- **Several schema versions.** A log written partly by 0.1.0 exports as one
  bundle per record schema version, in `schema-<version>/` folders, with
  one index, `bundles.json`. Run verify on the top folder.
- **A malformed record** is a FAIL that names the field, not a traceback.
- **A record with two check entries under one name** is a FAIL. The engine
  cannot write one.
- **A `CVaRPolicy` record with no costs**, or with a check that has no
  mapped cost, is a FAIL. It was INCOMPLETE in development builds.

## 8. The record

- Record schema is 1.2. Each check entry carries `assessment`; the risk
  block carries `min_confidence` and `low_confidence`.
- `decided_by` has two new values, `not_assessed` and `low_confidence`.
- `Verdict` has a new last field, `min_confidence`.
- The `claims_supported` evidence has a line `counts: N supported, N
  contradicted, N not found, N non-factual, N unclassified`, and one line
  per unclassified or not found sentence.
- Schema 1.0 bundles written by 0.1.0 still verify, under the rules they
  were written with. The report says so.

## 9. Old logs and exports

- **Redacted exports made by 0.1.0 contain the costs** in every record.
  Treat the costs as disclosed to anyone who received one. Export again
  with 0.2.0 and replace the copies you control.
- **Logs and bundles from gates that used `claims_supported` or the LLM
  judge can hold personal data unmasked**: whatever the outputs and fact
  sources held. A 0.2.0 export masks what the patterns recognise, on the
  exported copy. The log is not changed. If the log must not hold that
  data, you have to remove or rewrite those records yourself; the library
  has no tool for it.
- **A PASS printed by 0.1.0** for a redacted or custom-policy bundle
  verified nothing about its verdicts. Verify it again with 0.2.0.
- **A multi-version export written by a development build** has no index
  and fails verification until exported again.

## 10. Monitors and thresholds of your own

- The score of `claims_supported` no longer rises for a not found
  sentence. A monitor or alert that read that score sees lower values.
- A gate that returned ALLOW for most traffic may return SCALE for most of
  it. Size the review path before you switch.
- The NIST profile row for risk tolerances is now `MAP-1.5`; it was
  `GOVERN-4.1`. A stored report keyed on the old id needs the new one.
