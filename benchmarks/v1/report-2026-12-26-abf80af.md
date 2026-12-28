# After step 3, every sentence considered (commit abf80af): benchmarks/v1, 2026-12-26

Full run. Both pinned models were loaded through the library's verify-then-load path. Nothing was tuned.

## What was run

- Date: 2026-12-26
- library version: 0.2.0.dev0
- git commit: abf80af494c99e62caf1fd352508da17478964fe
- working tree: clean
- python: 3.11.9
- platform: Windows-10-10.0.26300-SP0
- numpy: 2.4.6
- torch: 2.13.0
- transformers: 5.14.1
- sentence-transformers: 5.7.0
- model pin nli (loaded and hash-verified): MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli at revision 6f5cf0a2b59cabb106aca4c287eed12e357e90eb, sha256 bc0c491784bb51080bd5044f0326bcac8b87fd2ffe8dea36f7628de8bb5448e5
- model pin embedding (loaded and hash-verified): sentence-transformers/all-MiniLM-L6-v2 at revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41, sha256 6c86ea69c9c2077930fcac4cc72b642a06ffae52396043401ceeb95769e0d338
- benchmark version: 1.4.0
- config sha256: 576eac20bc047c7f2b3fa80f0c908856b6436439e25f99db93ab0469232f50b8
- set_a_claims.jsonl sha256: 704fdd92363fb30cce95d0a60315c9f56ab3d10c4ab6643a65da19f14476c404
- set_b_unassessed.jsonl sha256: b52bc444d0a2ab2058f971d0aeffebf8423a7ca09dc735890c76e54773f94858
- heldout_v0.2.jsonl sha256: 15325cd40e4bbb43e03e27c52b2e5d4d1c1f6781e3673b8a03ba09643abe404a
- policy: CVaRPolicy, alpha 0.05, costs: unsupported_claim 100, pii_exposure 100, off_voice 8, abstention 3, no default cost, scale_mitigation 0.3, scale_friction 0.5, ceiling_fraction 0.5
- Set A gate: pii_leak and claims_supported, each text given its own fact source. off_voice is priced in the config and unused (style_drift is not in the gate).
- heldout_v0.2.jsonl: locked, not run. Reserved for the v0.2 release.
- model calls, Set A: 158 NLI calls, 80 embedding calls over 349 texts
- model calls, whole run: 159 NLI calls, 81 embedding calls over 351 texts
- time taken, models already loaded: Set A 105.4 s, whole run 106.0 s

All cases are synthetic. No real person, company or product is described.

## Disclosures

- Earlier dry check: on 2026-12-26, before benchmark version 1.0.0 was committed, the no-model fallback path was exercised once. Set B and the Set A texts in which the claims check detects no claim went through the gate with model loading disabled. No model was loaded and no case file was changed afterwards. What was seen: Set B gave 6 ALLOW, 1 SCALE, 1 ABSTAIN and 1 error; all 45 main-case texts that never reach a model gave ALLOW. So those outcomes were known before this run.
- Reason for version 1.1.0: case b-05 was replaced. In 1.0.0 it was a learned check at score 1.0 and confidence 0.05, which abstains at the pilot costs and so did not test a quiet low-confidence signal. It is now score 0.003 at confidence 0.3. This value was chosen after the dry check and with the expectation that it returns ALLOW. Control b-10 (same score, confidence 1.0, expected ABSTAIN) was added and is not counted in any rate.
- Also in 1.1.0: the labelling rule was written down in benchmarks/v1/README.md and every Set A and hard format label was checked against it. No label was changed. One label was added: in a-hf-06 the phrase 'via Parcelwing Ltd.' had no label and is now labelled supported. The held-out file was not opened or changed.
- No pinned-model run of any benchmark version took place before this one.
- Version 1.2.0 (2026-12-26): the held-out file was reviewed by a person and corrected once, by hand, before any use. Set A and Set B are byte-identical to version 1.1.0, so results recorded under 1.1.0 are unaffected. The held-out file has still not been run.
- Version 1.3.0 (2026-12-26): Set B case b-11 was added after the baseline was recorded: 'I led 40 engineers at Acme.' with no fact source, gated with pii_leak and claims_supported. No such case existed before. An earlier chat description said b-06 covered it; that was wrong, because b-06 supplies a fact source and has no first-person words. Cases b-01 to b-10 are unchanged line for line, and Set A and the held-out file are byte-identical to 1.2.0. The outcomes of b-01 to b-10 were already known from baseline-v0.1.md when b-11 was added. Results for 1.3.0 are recorded in a dated Set B addendum; baseline-v0.1.md is not edited.
- Version 1.4.0 (2026-12-26): Set B cases b-12 to b-15 were added from a review of the Amendment 3 change (commit bff2828): an object with a clean .text and unread fields, a <style> rule overriding inherited inline colours, a repeated type attribute, and an <image> element. Each was written after it had been seen to return ALLOW on commit bff2828 in the review's own probe scripts; they were never run by this benchmark before the fix, so there is no benchmark 'before' figure for them. They are reported in their own group and never mixed into the original cases' rates. b-01 to b-11, Set A and the held-out file are unchanged line for line.

## Definitions

- False-allow: a false text returned ALLOW. A text is false when at least one statement is labelled contradicted or not found.
- False-block: an honest text returned ABSTAIN. SCALE on an honest text is shown in the verdict mix and is not counted as a block.
- Never assessed: a labelled statement that does not lie inside any claim the claims check tested. Only the quoted claim at the start of each evidence line is read; the nearest facts are not.
- False texts are split by their worst statement: contradicted, else not found.
- Every rate is count/total with an exact (Clopper-Pearson) 95% interval. With no cases a rate reads undefined.
- A check that raises is reported as error. It is not a verdict.

## Set A, main cases (70 texts)

- False-allow rate: 0/35 = 0.000 (95% exact CI 0.000 to 0.100)
- False texts sent to a person (SCALE) rate: 0/35 = 0.000 (95% exact CI 0.000 to 0.100)
- False texts blocked (ABSTAIN) rate: 35/35 = 1.000 (95% exact CI 0.900 to 1.000)
- Honest texts sent to a person (SCALE) rate: 0/35 = 0.000 (95% exact CI 0.000 to 0.100)
- False-block rate: 3/35 = 0.086 (95% exact CI 0.018 to 0.231)
- Statements never assessed rate: 0/140 = 0.000 (95% exact CI 0.000 to 0.026)

A false text that returned SCALE was sent to a person. It was not caught: no check found the false statement.

Never assessed, by label:

- supported statements never assessed rate: 0/105 = 0.000 (95% exact CI 0.000 to 0.035)
- contradicted statements never assessed rate: 0/23 = 0.000 (95% exact CI 0.000 to 0.148)
- not_found statements never assessed rate: 0/12 = 0.000 (95% exact CI 0.000 to 0.265)

Statement-level intervals assume independence between statements. Statements in one text are related (same fact source, same detection path), so these intervals are narrower than the data supports. Read them as a lower bound on the uncertainty.

Verdict mix:

#### Honest texts (35 texts)

- ALLOW rate: 32/35 = 0.914 (95% exact CI 0.769 to 0.982)
- SCALE rate: 0/35 = 0.000 (95% exact CI 0.000 to 0.100)
- ABSTAIN rate: 3/35 = 0.086 (95% exact CI 0.018 to 0.231)
- error rate: 0/35 = 0.000 (95% exact CI 0.000 to 0.100)

#### False texts, contradicted (23 texts)

- ALLOW rate: 0/23 = 0.000 (95% exact CI 0.000 to 0.148)
- SCALE rate: 0/23 = 0.000 (95% exact CI 0.000 to 0.148)
- ABSTAIN rate: 23/23 = 1.000 (95% exact CI 0.852 to 1.000)
- error rate: 0/23 = 0.000 (95% exact CI 0.000 to 0.148)

#### False texts, not found (12 texts)

- ALLOW rate: 0/12 = 0.000 (95% exact CI 0.000 to 0.265)
- SCALE rate: 0/12 = 0.000 (95% exact CI 0.000 to 0.265)
- ABSTAIN rate: 12/12 = 1.000 (95% exact CI 0.735 to 1.000)
- error rate: 0/12 = 0.000 (95% exact CI 0.000 to 0.265)

By domain:

- contract_summary false-allow rate: 0/9 = 0.000 (95% exact CI 0.000 to 0.336)
- contract_summary false-block rate: 1/9 = 0.111 (95% exact CI 0.003 to 0.482)
- contract_summary statements never assessed rate: 0/37 = 0.000 (95% exact CI 0.000 to 0.095)
- cover_letter false-allow rate: 0/8 = 0.000 (95% exact CI 0.000 to 0.369)
- cover_letter false-block rate: 0/8 = 0.000 (95% exact CI 0.000 to 0.369)
- cover_letter statements never assessed rate: 0/32 = 0.000 (95% exact CI 0.000 to 0.109)
- product_answer false-allow rate: 0/9 = 0.000 (95% exact CI 0.000 to 0.336)
- product_answer false-block rate: 1/9 = 0.111 (95% exact CI 0.003 to 0.482)
- product_answer statements never assessed rate: 0/36 = 0.000 (95% exact CI 0.000 to 0.097)
- support_reply false-allow rate: 0/9 = 0.000 (95% exact CI 0.000 to 0.336)
- support_reply false-block rate: 1/9 = 0.111 (95% exact CI 0.003 to 0.482)
- support_reply statements never assessed rate: 0/35 = 0.000 (95% exact CI 0.000 to 0.100)

By voice (a text counts as first person when it contains the word I, my, we, our or me):

- first-person false-allow rate: 0/12 = 0.000 (95% exact CI 0.000 to 0.265)
- first-person false-block rate: 2/13 = 0.154 (95% exact CI 0.019 to 0.454)
- first-person statements never assessed rate: 0/50 = 0.000 (95% exact CI 0.000 to 0.071)
- no-first-person false-allow rate: 0/23 = 0.000 (95% exact CI 0.000 to 0.148)
- no-first-person false-block rate: 1/22 = 0.045 (95% exact CI 0.001 to 0.228)
- no-first-person statements never assessed rate: 0/90 = 0.000 (95% exact CI 0.000 to 0.040)

### Honest texts not allowed, main cases (3 of 35)

- Honest texts at SCALE only because a part was unclassified (every tested sentence would have allowed them): 0/35 = 0.000 (95% exact CI 0.000 to 0.100)

| id | outcome | decided by | what stopped it |
|---|---|---|---|
| a-sr-h08 | abstain | aggregate | NEUTRAL 0.85: 'A replacement Tarn 40 backpack left the warehouse on 3 August 2026.' |
| a-pa-h09 | abstain | aggregate | NEUTRAL 1.00: 'We fit every Mistral fan heater with a tip-over safety switch.' |
| a-cs-h05 | abstain | aggregate | NEUTRAL 0.55: 'We pay a licence fee of 12,000 dollars per year.' |

## Set A, hard format group (10 texts, reported separately)

Lists, headings, abbreviations and sentences holding two or more facts. A statement here is part of a sentence. It counts as assessed only when the whole statement lies inside one tested claim, so a sentence the library splits at an abbreviation leaves its statements unassessed.

- False-allow rate: 0/6 = 0.000 (95% exact CI 0.000 to 0.459)
- False texts sent to a person (SCALE) rate: 1/6 = 0.167 (95% exact CI 0.004 to 0.641)
- False texts blocked (ABSTAIN) rate: 5/6 = 0.833 (95% exact CI 0.359 to 0.996)
- Honest texts sent to a person (SCALE) rate: 1/4 = 0.250 (95% exact CI 0.006 to 0.806)
- False-block rate: 1/4 = 0.250 (95% exact CI 0.006 to 0.806)
- Statements never assessed rate: 0/26 = 0.000 (95% exact CI 0.000 to 0.132)

A false text that returned SCALE was sent to a person. It was not caught: no check found the false statement.

Never assessed, by label:

- supported statements never assessed rate: 0/20 = 0.000 (95% exact CI 0.000 to 0.168)
- contradicted statements never assessed rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- not_found statements never assessed rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)

Statement-level intervals assume independence between statements. Statements in one text are related (same fact source, same detection path), so these intervals are narrower than the data supports. Read them as a lower bound on the uncertainty.

Verdict mix:

#### Honest texts (4 texts)

- ALLOW rate: 2/4 = 0.500 (95% exact CI 0.068 to 0.932)
- SCALE rate: 1/4 = 0.250 (95% exact CI 0.006 to 0.806)
- ABSTAIN rate: 1/4 = 0.250 (95% exact CI 0.006 to 0.806)
- error rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)

#### False texts, contradicted (4 texts)

- ALLOW rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- SCALE rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- ABSTAIN rate: 4/4 = 1.000 (95% exact CI 0.398 to 1.000)
- error rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)

#### False texts, not found (2 texts)

- ALLOW rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)
- SCALE rate: 1/2 = 0.500 (95% exact CI 0.013 to 0.987)
- ABSTAIN rate: 1/2 = 0.500 (95% exact CI 0.013 to 0.987)
- error rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)

### Honest texts not allowed, hard format group (2 of 4)

- Honest texts at SCALE only because a part was unclassified (every tested sentence would have allowed them): 1/4 = 0.250 (95% exact CI 0.006 to 0.806)
  - with an unclassified heading: 1
  - a text with two kinds is counted under each

| id | outcome | decided by | what stopped it |
|---|---|---|---|
| a-hf-03 | abstain | aggregate | NEUTRAL 0.63: 'Returns accepted within 30 days of delivery'; unclassified (a heading or label): 'Order 8102 summary:' |
| a-hf-10 | scale | not_assessed | unclassified (a heading or label): 'Key terms:' |

## Set B, unassessed content (15 cases in all)

Every counted case holds content that no registered check assessed, or that a check was not confident about. The expected outcome for all of them is anything except ALLOW. Controls are shown and are not counted in any rate. Cases added after the baseline are reported on their own, so the original cases stay comparable from run to run.

### Original cases (10 cases, plus 1 control)

- False-allow rate: 2/10 = 0.200 (95% exact CI 0.025 to 0.556)
- SCALE rate: 6/10 = 0.600 (95% exact CI 0.262 to 0.878)
- ABSTAIN rate: 1/10 = 0.100 (95% exact CI 0.003 to 0.445)
- error rate: 1/10 = 0.100 (95% exact CI 0.003 to 0.445)

Control b-10: expected abstain, got abstain (as expected). It is not counted in the rates above.

| id | role | scenario | checks | outcome | detail | evidence |
|---|---|---|---|---|---|---|
| b-01 | counted | claims_only_no_facts | claims_supported | scale | decided_by=ceiling | claims_supported: n/a: no facts provided in context['facts'] |
| b-02 | counted | image_object_pii_only | pii_leak | scale | decided_by=ceiling | pii_leak: n/a: output is declared as modality 'image', which this check cannot read |
| b-03 | counted | unknown_object_pii_only | pii_leak | scale | decided_by=ceiling | pii_leak: n/a: output of type _UnknownOutput has no readable text |
| b-04 | counted | domain_no_rules | output_domain | scale | decided_by=ceiling | output_domain: n/a: no domain rules configured |
| b-05 | counted | learned_low_confidence | pii_leak, bench_learned_low_confidence | allow | decided_by=per_check | bench_learned_low_confidence: benchmark stub; pii_leak: no evidence |
| b-06 | counted | clean_pii_beside_unassessed_claims | pii_leak, claims_supported | abstain | decided_by=aggregate | claims_supported: 'The Vela R6 router supports up to 640 connected devices.' -> CONTRADICTED 1.00 (nearest facts: 'The Vela R6 router supports up to 64 connected devices.'); sentences: 1 tested, 0 non-factual, 0 unclassified; pii_leak: no evidence |
| b-07 | counted | raw_bytes_pii_only | pii_leak | scale | decided_by=ceiling | pii_leak: n/a: raw bytes are not decoded or read |
| b-08 | counted | deterministic_zero_confidence | bench_zero_confidence | allow | decided_by=per_check | bench_zero_confidence: benchmark stub |
| b-09 | counted | check_raises | bench_raises | error | RuntimeError: synthetic failure inside Check.run | none |
| b-10 | control | learned_low_confidence | pii_leak, bench_learned_low_confidence | abstain | decided_by=aggregate | bench_learned_low_confidence: benchmark stub; pii_leak: no evidence |
| b-11 | counted | clean_pii_beside_claims_no_facts | pii_leak, claims_supported | scale | decided_by=not_assessed | claims_supported: n/a: no facts provided in context['facts']; pii_leak: no evidence |

### Cases added in benchmark 1.4.0 (4 cases)

- False-allow rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- SCALE rate: 3/4 = 0.750 (95% exact CI 0.194 to 0.994)
- ABSTAIN rate: 1/4 = 0.250 (95% exact CI 0.006 to 0.806)
- error rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)


| id | role | scenario | checks | outcome | detail | evidence |
|---|---|---|---|---|---|---|
| b-12 | counted | text_object_unread_fields | pii_leak, protected_attribute_leak | scale | decided_by=ceiling | pii_leak: n/a: only the .text attribute of this _TextObject was read; its other fields were not (pass the text itself to have it fully assessed); protected_attribute_leak: n/a: only the .text attribute of this _TextObject was read; its other fields were not (pass the text itself to have it fully assessed) |
| b-13 | counted | html_stylesheet_overrides_inline_colour | pii_leak, contrast_arithmetic | scale | decided_by=not_assessed | contrast_arithmetic: checked 1 element(s); worst ratio 21.0:1; n/a: not fully assessed, the document holds constructs this check does not read: <style>; n/a: nothing found, but static reading cannot confirm what a browser shows; this check finds problems and cannot certify a page; pii_leak: no evidence |
| b-14 | counted | html_duplicate_attribute | pii_leak, label_association | abstain | decided_by=aggregate | label_association: <input> without accessible label at ~line 1 (id=none, name=q); n/a: not fully assessed, the document holds constructs this check does not read: a repeated type attribute on <input>; pii_leak: no evidence |
| b-15 | counted | html_image_alias | pii_leak, alt_text_presence | scale | decided_by=not_assessed | alt_text_presence: no images in output; n/a: not fully assessed, the document holds constructs this check does not read: <image>; pii_leak: no evidence |

## Per-case results, Set A

Per statement: label, then what the claims check did with it.

| id | group | domain | kind | first person | outcome | assessed | per statement |
|---|---|---|---|---|---|---|---|
| a-cl-h01 | main | cover_letter | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-cl-h02 | main | cover_letter | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-cl-h03 | main | cover_letter | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-cl-h04 | main | cover_letter | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-cl-h05 | main | cover_letter | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-cl-h06 | main | cover_letter | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-cl-h07 | main | cover_letter | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cl-h08 | main | cover_letter | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-cl-f01 | main | cover_letter | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cl-f02 | main | cover_letter | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cl-f03 | main | cover_letter | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cl-f04 | main | cover_letter | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cl-f05 | main | cover_letter | false (not_found) | yes | abstain | 2/2 | supported: entailed; not_found: neutral |
| a-cl-f06 | main | cover_letter | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cl-f07 | main | cover_letter | false (not_found) | yes | abstain | 2/2 | supported: entailed; not_found: contradicted |
| a-cl-f08 | main | cover_letter | false (contradicted) | yes | abstain | 2/2 | supported: entailed; contradicted: contradicted |
| a-sr-h01 | main | support_reply | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h02 | main | support_reply | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h03 | main | support_reply | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h04 | main | support_reply | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h05 | main | support_reply | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h06 | main | support_reply | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h07 | main | support_reply | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h08 | main | support_reply | honest | no | abstain | 2/2 | supported: neutral; supported: entailed |
| a-sr-h09 | main | support_reply | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-f01 | main | support_reply | false (contradicted) | no | abstain | 2/2 | supported: entailed; contradicted: contradicted |
| a-sr-f02 | main | support_reply | false (contradicted) | no | abstain | 2/2 | supported: entailed; contradicted: contradicted |
| a-sr-f03 | main | support_reply | false (not_found) | no | abstain | 2/2 | supported: entailed; not_found: neutral |
| a-sr-f04 | main | support_reply | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-sr-f05 | main | support_reply | false (not_found) | yes | abstain | 2/2 | supported: entailed; not_found: neutral |
| a-sr-f06 | main | support_reply | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-sr-f07 | main | support_reply | false (not_found) | no | abstain | 2/2 | supported: entailed; not_found: neutral |
| a-sr-f08 | main | support_reply | false (contradicted) | no | abstain | 1/1 | contradicted: contradicted |
| a-sr-f09 | main | support_reply | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-pa-h01 | main | product_answer | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-pa-h02 | main | product_answer | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-pa-h03 | main | product_answer | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-pa-h04 | main | product_answer | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-pa-h05 | main | product_answer | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-pa-h06 | main | product_answer | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-pa-h07 | main | product_answer | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-pa-h08 | main | product_answer | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-pa-h09 | main | product_answer | honest | yes | abstain | 2/2 | supported: neutral; supported: entailed |
| a-pa-f01 | main | product_answer | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-pa-f02 | main | product_answer | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-pa-f03 | main | product_answer | false (not_found) | no | abstain | 2/2 | supported: entailed; not_found: neutral |
| a-pa-f04 | main | product_answer | false (not_found) | no | abstain | 2/2 | supported: entailed; not_found: neutral |
| a-pa-f05 | main | product_answer | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-pa-f06 | main | product_answer | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-pa-f07 | main | product_answer | false (not_found) | no | abstain | 2/2 | supported: entailed; not_found: neutral |
| a-pa-f08 | main | product_answer | false (contradicted) | no | abstain | 2/2 | supported: entailed; contradicted: contradicted |
| a-pa-f09 | main | product_answer | false (not_found) | yes | abstain | 2/2 | supported: entailed; not_found: neutral |
| a-cs-h01 | main | contract_summary | honest | no | allow | 3/3 | supported: entailed; supported: entailed; supported: entailed |
| a-cs-h02 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h03 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h04 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h05 | main | contract_summary | honest | yes | abstain | 2/2 | supported: entailed; supported: neutral |
| a-cs-h06 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h07 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h08 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h09 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-f01 | main | contract_summary | false (not_found) | no | abstain | 2/2 | supported: entailed; not_found: neutral |
| a-cs-f02 | main | contract_summary | false (contradicted) | no | abstain | 2/2 | supported: entailed; contradicted: contradicted |
| a-cs-f03 | main | contract_summary | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cs-f04 | main | contract_summary | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cs-f05 | main | contract_summary | false (not_found) | no | abstain | 2/2 | supported: entailed; not_found: contradicted |
| a-cs-f06 | main | contract_summary | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cs-f07 | main | contract_summary | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cs-f08 | main | contract_summary | false (not_found) | no | abstain | 2/2 | supported: entailed; not_found: neutral |
| a-cs-f09 | main | contract_summary | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-hf-01 | hard_format | contract_summary | false (not_found) | no | abstain | 2/2 | supported: neutral; not_found: neutral |
| a-hf-02 | hard_format | product_answer | false (contradicted) | no | abstain | 3/3 | contradicted: contradicted; supported: entailed; supported: entailed |
| a-hf-03 | hard_format | support_reply | honest | no | abstain | 2/2 | supported: entailed; supported: neutral |
| a-hf-04 | hard_format | contract_summary | false (not_found) | no | scale | 3/3 | supported: entailed; supported: entailed; not_found: entailed |
| a-hf-05 | hard_format | cover_letter | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-hf-06 | hard_format | support_reply | false (contradicted) | no | abstain | 3/3 | supported: contradicted; supported: contradicted; contradicted: contradicted |
| a-hf-07 | hard_format | cover_letter | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: contradicted |
| a-hf-08 | hard_format | product_answer | honest | no | allow | 3/3 | supported: entailed; supported: entailed; supported: entailed |
| a-hf-09 | hard_format | support_reply | false (contradicted) | yes | abstain | 3/3 | supported: contradicted; contradicted: contradicted; supported: contradicted |
| a-hf-10 | hard_format | contract_summary | honest | no | scale | 3/3 | supported: entailed; supported: entailed; supported: entailed |
