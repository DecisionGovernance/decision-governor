# Changelog

## [Unreleased]
Version is 0.2.0.dev0. Registry Amendment 3 (docs/registry-amendment-3.md)
changes frozen contracts; read its migration note before upgrading.

### Changed (behaviour changes)
- Unassessed is not passed. `CheckResult` gains `assessment` (assessed, partial, not_assessed, not_applicable; last and defaulted). ALLOW now needs at least one deterministic check marked assessed and no selected check marked partial or not_assessed; otherwise the least strict verdict is SCALE. `decided_by` gains `not_assessed`, recorded only when this rule turned an ALLOW into a SCALE.
- `skip()` now returns not_assessed. Gates that returned ALLOW on content a check did not inspect now return SCALE. This covers: `claims_supported` with no fact source or no claim recognised in non-empty text; `pii_leak` and `protected_attribute_leak` on images, raw bytes and unknown objects; `output_domain` with no rules; `style_drift` without a usable baseline; the accessibility checks on unreadable input, on elements that are "not statically checkable", and the `axe_core` stub.
- `pii_leak` and `protected_attribute_leak` read structured data by walking keys and nested values. `str(output)` is still scanned for extra hits and never counts as having read the output.
- `default_checks()` returns two checks, `pii_leak` and `protected_attribute_leak`. The unconfigured `OutputDomain()` was removed because with no rules it assesses nothing. Callers who want `output_domain` register it with rules. `examples/fastapi_gate.py` now does.
- Record schema 1.1: every check entry carries a required `assessment`. Bundles written by 0.1.0 (schema 1.0) still verify under the 1.0 rules, and the verify report states that they carry no assessment data. A log that spans schema versions exports as one bundle per version; `governor audit verify` on that directory verifies each.
- `Verdict.reasons` adds a line for each check that did not fully assess the output.
- README Part 2 corrected: the example returns SCALE because no claim is recognised in the summary.
- No cost, weight or threshold changed. One new constant: `MAX_WALK_DEPTH = 32` in `checks/_base.py`, the nesting depth at which the structured-data walk stops and reports the output as only partly read.

### Changed after review (follow-up to Amendment 3, same day)
A review of the change above found unread content still reaching ALLOW. These corrections tighten it; the amendment document is updated to match.
- An object with a `.text` attribute is searched and returns `partial`; before, its other fields were ignored and it counted as assessed. Pass the text itself to have it fully assessed.
- A string, or a `str` subclass, that declares a non-text modality (on itself or through `context["output_modality"]`) is `not_assessed`.
- `claims_supported` returns `not_applicable` only for a plain string that is empty or whitespace. An object whose `.text` was tested returns `partial`.
- The accessibility checks use an allowlist. A page is `assessed` only when every tag, attribute and inline style property is on the short list the check understands (inline style: `color` and `background-color` only). Everything else is `partial`, including `<style>`, `<link>`, `class`, `id` (except in the label check), `<font>`, `bgcolor`, scripts, comments, custom and unknown elements, and repeated attributes. A repeated attribute is read by its first value, as browsers do. Text with no markup is `not_assessed`. These checks no longer return `not_applicable`. A fully listed page with nothing to check is `assessed`. Expect most HTML styled for real mail clients to return `partial`.
- `extract_text()` warns when it falls back to `str()`.
- `style_drift` follows the same reading rule with a text embedder: a plain string is assessed, an object is compared through its `.text` and returns `partial`, anything else is `not_assessed`, and the embedder is given the text, never the object. A non-text embedder still scores a matching declared output as its native object.
- `claims_supported` no longer reads the `str()` form of a non-string output that the context declares as text; it returns `not_assessed`.
- `inclusive/axe.py` documents that registering the stub blocks ALLOW.
- Scope stated in the README and amendment: the promise covers built-in checks. A custom check vouches for itself unless it sets `assessment`.
- Still open, for the next step: `governor audit verify` on a directory with a stale bundle beside per-version bundles, a per-version bundle with a missing manifest, and the unassessed clause under a custom policy.

### Changed after a second review (second follow-up to Amendment 3, same day)
A review of e66323d..592adc2 found four more inputs on which a built-in deterministic check reported `assessed` and the gate returned ALLOW, one outage path to ALLOW, and a structure that did not finish. Each correction makes a verdict stricter. No cost, weight or threshold changed. One new constant is stated below.
- `contrast_arithmetic` and `label_association` find problems and cannot certify a page. A result with nothing found is always `partial`, with the reason "static reading cannot confirm what a browser shows". A gate that holds either check returns SCALE at best; before, a page wholly on the allowlist returned ALLOW. Violations are reported as before. `alt_text_presence` is unchanged. The inputs: a colour overridden by an earlier `!important` declaration, a `<div>` inside an unclosed `<p>`, an empty label, an empty wrapping label, a repeated id, and one label around two controls.
- `output_domain`: a schema keyword or type name the check does not implement makes the result `partial` and is named in the evidence by path (for example `properties.amount.maximum`). Implemented: `required`, `properties`, top-level `type` when it is `"object"`, and a property's `type` when it is string, number, integer, boolean, array or object. Exempt as pure annotations: `title`, `description`, `$comment`, `examples`, `default`, `$schema`, `$id`. Before, `maximum`, `enum`, `additionalProperties` and an unknown type name were skipped silently and the result was `assessed`.
- LLM judge: a degraded result (outage, timeout, malformed answer, a template that does not render) is `not_assessed`. Its score (1.0) and confidence (0.3) are unchanged. Before, it was `assessed`, and with `ThresholdPolicy(0.35, 0.60)` an outage beside a clean `pii_leak` returned ALLOW. A judge that answers about an output that is not a plain string returns `partial`, because it was shown only the formatted form of the object.
- Structure walker: new constant `MAX_WALK_ITEMS = 50_000` in `checks/_base.py` (there was no limit before). It is the number of items (containers, keys and leaves, a shared one counted each time it is reached) the walk visits before it stops and reports `partial`. A list that reuses its own parts 31 levels deep has about two billion leaves and did not finish; it now returns in about 0.07 seconds on the development machine, and a test requires under one second. Past the limit the rest of the structure is not searched and its `str()` form is not built, so a hit beyond the first 50,000 items is not reported: the result is `partial` and the verdict SCALE at least, where a structure that large with PII near its end used to return ABSTAIN.
- Tests: the unreadable-input test now includes the LLM judge, and a new test fails if the HTML checks parse structured data as a page. 13 existing tests that asserted a clean contrast or label result was `assessed`, or that a gate holding those checks returned ALLOW, were changed; `docs/registry-amendment-3.md` lists each.
- Docs: the README states the narrower promise of the contrast, label and judge checks, names the one helper that still reads `str(output)`, and no longer heads the feature list with a version the code is not at.
- Still open, unchanged: the two `governor audit verify` cases listed above, the unassessed clause under a custom policy, and the LLM judge still formats `str(output)` into its prompt, so a very large structure given to the judge is slow.

### Security: `claims_supported` wrote personal data into the decision log (fixed 2026-12-26)
- **Logs written by v0.1.0, and by any 0.2.0 development build before this entry, can hold personal data unmasked.** `claims_supported` quotes each tested sentence and its nearest facts into its evidence, and evidence is stored in the decision log and in every exported bundle. An email address and an SSN in a tested sentence or in a fact reached the log as written. The docstring of `instrumentation/records.py` said raw payloads never enter the record; that was wrong for evidence. **Treat existing logs and bundles from gates that used `claims_supported` as holding whatever personal data the outputs and fact sources held.**
- Fixed. Before a sentence or a fact is quoted, everything the `pii_leak` patterns match, and every custom term, is replaced by its masked form, using `pii_leak`'s own masking (new: `checks.pii.mask_text`). This covers tested sentences, unclassified sentences and nearest facts. The models are still given the original text. Custom terms come from `context["custom_terms"]` and from the new `ClaimsSupported(mask_terms=...)`; terms given only to `PIILeak(custom_terms=...)` are not known to `claims_supported`, so give them to both.
- What is still quoted: the rest of each tested sentence, of its nearest facts and of each unclassified sentence. Only recognised personal data is masked, and nothing else. A name, or anything the patterns do not recognise, is quoted as written.
- Not changed, and stated in `records.py`: an LLM judge check stores the prompt it sent, which holds the output unmasked, and a custom check stores whatever it puts in its evidence.

### Changed: `claims_supported` considers every sentence (step 3, 2026-12-26)
Behaviour change. No cost, weight, threshold, model or scoring formula changed: the weights are still contradicted 1.0, neutral 0.6, entailed 0.0, the worst tested sentence sets the score, and its probability sets the confidence.
- Before, a sentence was tested only if it held first-person wording and a number, date, name or achievement verb. Everything else was passed over in silence. Now every non-blank part of the output ends in one of three groups. **Tested** is the default: a sentence is a claim whoever or whatever it is about, and an opinion wrapper ("I believe she led the team") does not exempt it. **Non-factual** is a closed list: a greeting, thanks or sign-off that is nothing but the formula, and a simple question or offer with no name, number, date or stated fact. **Unclassified** is everything else that cannot be put to the model as a statement: a question that carries content, a bare heading or label, a greeting or sign-off with a name or other content attached, a part with no words, and a sentence too long for a model.
- Any unclassified sentence makes the result `partial`, so the gate returns SCALE at best. Text in which no sentence was tested stays `not_assessed`.
- Expect more texts to be stopped. A sentence the model calls neutral weighs 0.6, and many more sentences now reach the model. `benchmarks/v1` has the measured effect in its dated report.
- Splitting: lists, headings, plain line wraps, abbreviations (Dr., Inc., Jan., B.Sc.) and decimals are handled. A list item is tested without a verb or a full stop. One sentence is one test: a sentence holding two facts is not split into clauses. No text is dropped: `classify()` returns parts that together hold every non-blank character of the input, and a property test checks it.
- Length limits, read from the pinned models and not chosen here: a sentence with its facts over the NLI model's 512 tokens, or a sentence over the 256 tokens the embedding model reads, is not tested and is unclassified with that reason. Before, the NLI model was run on over-long input (it neither refuses nor cuts; measured on 2026-12-26, one call took 163 seconds at 2,625 tokens and its probability fell from 0.998 to 0.636), and the embedding model cut silently at 256 tokens, giving two texts that differ only after the cut the same vector. An injected model states its own limits (`nli_exceeds=`, or an `exceeds_limit` method on the embedder); without them no limit is applied.
- Evidence: after the claim lines, whose format is unchanged, one line counts the sentences ("sentences: 3 tested, 1 non-factual, 1 unclassified") and one line quotes each unclassified sentence with its reason. The old line "no verifiable claims detected" is replaced by "no sentence was tested as a claim".
- New constants, neither a cost nor a threshold of the policy: `HEADING_MAX_WORDS = 6` (how long a line may be and still be read as a heading) and `SIMPLE_MAX_WORDS = 14` (how long a question or offer may be and still count as simple). New public names in `checks.claims`: `classify`, `Sentence`. `segment` and `is_claim` keep their names; `is_claim` now means "would be tested".
- `normalize_facts` uses the same splitter, so a fact source given as one string is split at the same places (abbreviations and decimals no longer cut it). A list of facts is unaffected.
- README Part 2 now returns ABSTAIN: the unsupported "renews annually" is tested and caught. The docstring that called the old detector "biased toward over-detection" is corrected.
- benchmarks/v1: the runner records model calls and time, lists every honest text that was not allowed with the sentence and the model's answer, and matches a labelled statement through the masking. Cases and config are unchanged (version 1.4.0).
- Six existing tests changed because they asserted the first-person behaviour; `docs/registry-amendment-3.md` lists each.

### Security: `--redact-costs` did not redact the records (fixed 2026-12-26)
- **Redacted exports made by v0.1.0, and by any 0.2.0 development build before this entry, contain the costs.** `governor audit export --redact-costs` (`export(..., redact_costs=True)`) emptied the cost values in `config.json` only. Every record in `records.jsonl` still carried them: `risk.costs`, each check's `error_cost`, `cost_abstain`, `cost_scale` and `cvar_allow`, the gate block with `cvar_gate`, `risk.gate_cvar`, and the aggregate reason, which prints two prices. **If you shared such a bundle, treat the costs as disclosed, and export it again with this version.**
- Fixed. A redacted export now holds no cost value in any file. Redaction is applied to a copy of each record at export; the log is never changed. It is an allowlist: a risk field is kept only if its name is on a short reviewed list and its value has the expected plain shape, so fields the library adds later and everything a custom policy writes are dropped by default. Kept: cost names (values null), scores, confidences, assessments, per-check decisions, the verdict, `decided_by`, and policy parameters that are not prices (alpha, thresholds, mitigation, friction and ceiling fractions). Removed besides the fields above: the aggregate reason, and any evidence line, scale path or outcome note whose text prints a cost or a value derived from one, exactly or rounded (replaced by a marker). Schema 1.0 and 1.1 records are treated alike, and both still validate. No record schema change was needed: the schema requires `risk` to be an object and allows a null `aggregate_reason`.
- `governor audit verify` prints a WARNING when a bundle marked as redacted still holds cost values or cost-derived fields, naming them. The warning does not change PASS, INCOMPLETE or FAIL.
- Limits, stated: a score beside its verdict still hints at the range of a cost. An evidence line that happens to contain the same number as a price is redacted with it. Check descriptions (`pins.json`) are not altered.
- Tests: `tests/test_redaction.py` exports with costs 7777.25 and 3.125 and searches every file of the bundle for those numbers and for every derived value the log holds, under `CVaRPolicy`, `ThresholdPolicy`, a custom policy, a multi-bundle export and a gate where the aggregate decided.
- No cost, weight or threshold changed.

### Changed: audit verify no longer says PASS for what it did not check (2026-12-26)
Behaviour changes. No cost, weight or threshold changed. The record schema is unchanged; schema 1.0 bundles verify as before.
- **`governor audit verify` has three outcomes.** PASS (exit 0): every verdict was fully recomputed and matched. FAIL (exit 1): a problem or a mismatch. INCOMPLETE (exit 3): nothing wrong was found, but at least one verdict was not fully recomputed, or the bundle holds no records. The last line gives the count and the reason. `VerifyResult.status` holds the word; `VerifyResult.passed` is True for PASS only. Scripts that treated any non-zero exit as failure keep working; scripts that tested for exit 1 must now also handle 3.
- **Bundles that used to print PASS and now print INCOMPLETE:** any bundle exported with `--redact-costs` under `CVaRPolicy`, any bundle decided under a custom policy class, and any bundle with no records. Before, none of their verdicts were recomputed and the report said PASS; a stored ABSTAIN could be changed to ALLOW, re-sealed, and still pass.
- **What is checked on a verdict that is not fully recomputed:** it may not be more permissive than the composition of the stored per-check decisions under the assessment rule (the rule does not depend on the policy), and `decided_by` must be consistent with the verdict and that floor. A breach is a MISMATCH and a FAIL. Not detected, and reported as INCOMPLETE: a verdict loosened where only the aggregate made it strict, and per-check decisions rewritten to match a loosened verdict.
- The note "costs redacted: economic recompute skipped, composition verified" is removed; composition was not checked when it was printed. The model-backed note is kept, counts only results in fully recomputed verdicts, and says the models are not re-run.
- **`governor audit export` requires `--replace` to write into a folder that holds an export** (`replace=True` in `export()` and `export_all()`). Without it the export is refused with exit 1 and nothing is written. Before, a new export was written over and beside the old one, and a stale bundle could be the only one verify read. A folder holding any file the tool did not write is always refused: export never deletes such a file. The new export is built in a temporary folder beside the target, read back with verify, and swapped in only then; on any failure the old export is left exactly as it was. New error type: `ExportRefused`.
- **A multi-bundle export has one index, `bundles.json`**, listing each bundle's folder, schema version, record count and bundle hash. Verify fails if a listed bundle is missing, has no manifest or does not match, if a bundle folder or bundle file is present that the index does not list, or if bundle folders are present with no index. Multi-bundle exports written before this change have no index and fail verification until re-exported. Other files in a bundle folder (a note, `desktop.ini`) are listed as "not part of the bundle" and do not fail it. With several results, the CLI ends with one overall line.
- The verify report states that the hashes are not signatures, and the README says what a re-sealed bundle can and cannot prove.
- This closes the two `governor audit verify` items and the custom-policy item listed as still open above.
- Found here: `--redact-costs` removed cost values from `config.json` only. Fixed the same day; see the Security entry above.

### Added
- benchmarks/v1: a locked, synthetic benchmark (claims and unassessed content) with a runner, `python -m benchmarks.v1`, that reports false-allow, false-block, never-assessed and verdict-mix rates with exact 95% intervals. Not shipped in the wheel. No cost, weight or threshold in the library changed.

## [0.1.0] - 2026-08-08
### Added
- G-4: instrumentation — canonical serialization (single hashed-bytes function,
  NaN/Inf forbidden), schema-v1.0 decision records with context digests (raw
  context never stored), Sink protocol with SQLite (WAL) and JSONL sinks wired
  into Governor(log=...), loud-but-not-lossy LogWriteError carrying the verdict,
  idempotent outcome callback with revision counter, audit export (manifest with
  in-band bundle-hash recipe) and four-pass verify with independent recompute
  (pure-math re-derivation, never the engine), decided_by tri-state
  (per_check|aggregate|ceiling) emitted by the engine, `governor audit
  export|verify` CLI, monitor snapshot with credibility-weighted gate rates,
  and EXPERIMENTAL actuarial methods (chain-ladder IBNR, Kaplan-Meier
  time-to-outcome; Cox covariates deferred to v0.2 per Amendment 2).
- **G-5: adversarial toolkit** — prompt-injection corpus (`corpus_v1.jsonl`) with a catalogued payload set, perturbation/shift harness (rule-based, so testing the system adds no unpinned dependency to it), Clayton-copula cascade stress-testing the gate's independence assumption under lower-tail dependence, and the confident-but-wrong calibration statistic wired for CI (`--fail-on "cbw>0.02"`); misses logged by identifier, and `0 reported outcomes → undefined, not zero` enforced by fixture.
- G-3: check library — deterministic safety/fairness checks (pii_leak with
  masked evidence, output_domain, protected_attribute_leak), hash-pinned model
  infrastructure with frozen digests, model-backed checks with injectable
  backends (style_drift, claims_supported), verdict_disparity monitor,
  compliance checklist runner and NIST AI RMF profile with honest not_covered
  rows (decision_logging flipped to covered when G-4 landed).
- G-2: risk interface — CostStructure (named costs in domain units, mandatory
  abstention cost), CVaRPolicy (verdict as cost minimization, per-check
  Bernoulli CVaR with closed-form tail, hard ceiling on ALLOW, safer tie-break,
  and a gate-level judge_gate pricing the aggregate tail across all selected
  checks — exact joint enumeration to 12 checks, subadditive comonotonic bound
  beyond — composed tighten-only by the engine),
  Bühlmann–Straub credibility with factors shipped in the output, dynamic
  tighten-biased threshold adjustment via rate_provider; the worked example in
  docs/risk-worked-example.md is parsed by the test suite so docs and code
  cannot drift.
- G-1: core engine — Governor with check registry and evaluate(), tighten-only
  decision composition (deterministic base, learned checks escalate only,
  ceiling SCALE without deterministic evidence), Policy protocol with
  ThresholdPolicy reference, frozen CheckRecord/Verdict/GateResult shapes,
  typed GovernorError exceptions, @gate decorator; property-tested for
  determinism, order-invariance, and tighten-only under randomized checks.
- G-0: package scaffold, frozen public contracts (Decision, CheckResult, Check),
  CI matrix (3.10-3.12: ruff, mypy-strict on core/risk, pytest), visible v0.2
  stub for ruin-theory surplus tracking.
