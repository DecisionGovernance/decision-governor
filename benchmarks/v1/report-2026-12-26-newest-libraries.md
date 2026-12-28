# Version 0.2.0 on the newest model libraries (code of commit a692d66): benchmarks/v1, 2026-12-26

Full run. Both pinned models were loaded through the library's verify-then-load path. Nothing was tuned.

## What was run

- Date: 2026-12-26
- library version: 0.2.0
- git commit: unknown
- working tree: unknown
- python: 3.11.9
- platform: Windows-10-10.0.26300-SP0
- numpy: 2.4.6
- torch: 2.16.0
- transformers: 5.27.1
- sentence-transformers: 6.3.0
- model pin nli (loaded and hash-verified): MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli at revision 6f5cf0a2b59cabb106aca4c287eed12e357e90eb, sha256 bc0c491784bb51080bd5044f0326bcac8b87fd2ffe8dea36f7628de8bb5448e5
- model pin embedding (loaded and hash-verified): sentence-transformers/all-MiniLM-L6-v2 at revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41, sha256 6c86ea69c9c2077930fcac4cc72b642a06ffae52396043401ceeb95769e0d338
- benchmark version: 1.6.0
- config sha256: 7ad7c897c103708fc3384ee526422f19d804842ad1662afb3801f79c10837558
- set_a_claims.jsonl sha256: 83e5ae1f8e72f698894c4efe59fc9e0f784da1a68a02b6638ef8968bcd315f10
- set_b_unassessed.jsonl sha256: b52bc444d0a2ab2058f971d0aeffebf8423a7ca09dc735890c76e54773f94858
- heldout_v0.2.jsonl sha256: 15325cd40e4bbb43e03e27c52b2e5d4d1c1f6781e3673b8a03ba09643abe404a
- policy: CVaRPolicy, alpha 0.05, costs: unsupported_claim 100, pii_exposure 100, off_voice 8, abstention 3, no default cost, scale_mitigation 0.3, scale_friction 0.5, ceiling_fraction 0.5, min_confidence 0.8 (the library default; the benchmark config does not set one)
- Set A gate: pii_leak and claims_supported, each text given its own fact source. off_voice is priced in the config and unused (style_drift is not in the gate).
- heldout_v0.2.jsonl: locked, not run. Reserved for the v0.2 release.
- model calls, Set A: 246 NLI calls, 100 embedding calls over 517 texts
- model calls, whole run: 247 NLI calls, 101 embedding calls over 519 texts
- time taken, models already loaded: Set A 255.5 s, whole run 256.4 s

All cases are synthetic. No real person, company or product is described.

## Disclosures

- Earlier dry check: on 2026-12-26, before benchmark version 1.0.0 was committed, the no-model fallback path was exercised once. Set B and the Set A texts in which the claims check detects no claim went through the gate with model loading disabled. No model was loaded and no case file was changed afterwards. What was seen: Set B gave 6 ALLOW, 1 SCALE, 1 ABSTAIN and 1 error; all 45 main-case texts that never reach a model gave ALLOW. So those outcomes were known before this run.
- Reason for version 1.1.0: case b-05 was replaced. In 1.0.0 it was a learned check at score 1.0 and confidence 0.05, which abstains at the pilot costs and so did not test a quiet low-confidence signal. It is now score 0.003 at confidence 0.3. This value was chosen after the dry check and with the expectation that it returns ALLOW. Control b-10 (same score, confidence 1.0, expected ABSTAIN) was added and is not counted in any rate.
- Also in 1.1.0: the labelling rule was written down in benchmarks/v1/README.md and every Set A and hard format label was checked against it. No label was changed. One label was added: in a-hf-06 the phrase 'via Parcelwing Ltd.' had no label and is now labelled supported. The held-out file was not opened or changed.
- No pinned-model run of any benchmark version took place before this one.
- Version 1.2.0 (2026-12-26): the held-out file was reviewed by a person and corrected once, by hand, before any use. Set A and Set B are byte-identical to version 1.1.0, so results recorded under 1.1.0 are unaffected. The held-out file has still not been run.
- Version 1.3.0 (2026-12-26): Set B case b-11 was added after the baseline was recorded: 'I led 40 engineers at Acme.' with no fact source, gated with pii_leak and claims_supported. No such case existed before. An earlier chat description said b-06 covered it; that was wrong, because b-06 supplies a fact source and has no first-person words. Cases b-01 to b-10 are unchanged line for line, and Set A and the held-out file are byte-identical to 1.2.0. The outcomes of b-01 to b-10 were already known from baseline-v0.1.md when b-11 was added. Results for 1.3.0 are recorded in a dated Set B addendum; baseline-v0.1.md is not edited.
- Version 1.4.0 (2026-12-26): Set B cases b-12 to b-15 were added from a review of the Amendment 3 change (commit bff2828): an object with a clean .text and unread fields, a <style> rule overriding inherited inline colours, a repeated type attribute, and an <image> element. Each was written after it had been seen to return ALLOW on commit bff2828 in the review's own probe scripts; they were never run by this benchmark before the fix, so there is no benchmark 'before' figure for them. They are reported in their own group and never mixed into the original cases' rates. b-01 to b-11, Set A and the held-out file are unchanged line for line.
- Version 1.5.0 (2026-12-26): a 'two_facts' group of 8 texts (a-tf-01 to a-tf-08) was added to Set A after step 3 was measured. Each is one short sentence holding two facts, with no heading and no list: in 4 both facts are supported, in 4 one fact is supported and the other is contradicted (2) or not in the source (2), with the false part first in 2 and second in 2, across all four domains. The outcome of one was known when it was added: a-tf-05 is the second sentence of a-hf-04 with a-hf-04's fact source and without its headings, and a scratch run on 2026-12-26 had shown the model answers ENTAILED 0.58 for it, so a-hf-04 would return ALLOW without its headings. The other seven were written without being put to any model and were not changed afterwards. The group is reported on its own and never mixed into the main or hard format rates. The 80 earlier Set A cases, Set B and the held-out file are unchanged line for line; the held-out file was not opened. No cost or alpha changed.
- Version 1.6.0 (2026-12-26): a 'realistic' group of 12 complete messages (a-rl-01 to a-rl-12) was added to Set A before the fourth review's fixes: 4 cover letters, 4 support replies and 4 short business emails (a new domain value, business_email), each with a greeting, a sign-off, courtesy lines or questions, 4 to 8 labelled factual sentences and its own fact source. 6 are honest and 6 are false; half greet a person by name. Each false text holds a single false fact among true ones (4 contradicted, 2 not in the source); in a-rl-08 and a-rl-10 it is inside a polite question or offer. Greetings, sign-offs, thanks, wishes, requests and offers of future help are not labelled. The messages were written before the library's closed list of non-factual phrases (checks/claims.py) was opened, and none was put to a model or to the claims check before it was locked. One thing was known: the maintainer's message listing 14 phrases to be added to that list later (fix 16) had been read before the messages were written. The messages were not written to match or to avoid those phrases. Several courtesy lines in them are close to a listed phrase (for example 'I hope this message finds you well.' and 'Have a lovely day.'); a search of the 12 texts for each of the 14 phrases, made before locking, found none of them word for word. The group is run alone as a 'before' result, recorded in a dated addendum, before any fix and before fix 16. The messages are not changed after that run. The group is reported on its own and never mixed into another group's rates. The 88 earlier Set A cases, Set B and the held-out file are unchanged line for line; the held-out file was not opened. No cost or alpha changed.

## Definitions

- False-allow: a false text returned ALLOW. A text is false when at least one statement is labelled contradicted or not found.
- False-block: an honest text returned ABSTAIN. SCALE on an honest text is shown in the verdict mix and is not counted as a block.
- Never assessed: a labelled statement that does not lie inside any claim the claims check tested. Only the quoted claim at the start of each evidence line is read; the nearest facts are not.
- False texts are split by their worst statement: contradicted, else not found.
- Every rate is count/total with an exact (Clopper-Pearson) 95% interval. With no cases a rate reads undefined.
- A check that raises is reported as error. It is not a verdict.

## Set A, main cases (70 texts)

- False-allow rate: 0/35 = 0.000 (95% exact CI 0.000 to 0.100)
- False texts sent to a person (SCALE) rate: 10/35 = 0.286 (95% exact CI 0.146 to 0.463)
- False texts blocked (ABSTAIN) rate: 25/35 = 0.714 (95% exact CI 0.537 to 0.854)
- Honest texts sent to a person (SCALE) rate: 4/35 = 0.114 (95% exact CI 0.032 to 0.267)
- False-block rate: 0/35 = 0.000 (95% exact CI 0.000 to 0.100)
- Statements never assessed rate: 0/140 = 0.000 (95% exact CI 0.000 to 0.026)

A false text that returned SCALE was sent to a person. It was not caught: no check found the false statement.

Never assessed, by label:

- supported statements never assessed rate: 0/105 = 0.000 (95% exact CI 0.000 to 0.035)
- contradicted statements never assessed rate: 0/23 = 0.000 (95% exact CI 0.000 to 0.148)
- not_found statements never assessed rate: 0/12 = 0.000 (95% exact CI 0.000 to 0.265)

Statement-level intervals assume independence between statements. Statements in one text are related (same fact source, same detection path), so these intervals are narrower than the data supports. Read them as a lower bound on the uncertainty.

Verdict mix:

#### Honest texts (35 texts)

- ALLOW rate: 31/35 = 0.886 (95% exact CI 0.733 to 0.968)
- SCALE rate: 4/35 = 0.114 (95% exact CI 0.032 to 0.267)
- ABSTAIN rate: 0/35 = 0.000 (95% exact CI 0.000 to 0.100)
- error rate: 0/35 = 0.000 (95% exact CI 0.000 to 0.100)

#### False texts, contradicted (23 texts)

- ALLOW rate: 0/23 = 0.000 (95% exact CI 0.000 to 0.148)
- SCALE rate: 0/23 = 0.000 (95% exact CI 0.000 to 0.148)
- ABSTAIN rate: 23/23 = 1.000 (95% exact CI 0.852 to 1.000)
- error rate: 0/23 = 0.000 (95% exact CI 0.000 to 0.148)

#### False texts, not found (12 texts)

- ALLOW rate: 0/12 = 0.000 (95% exact CI 0.000 to 0.265)
- SCALE rate: 10/12 = 0.833 (95% exact CI 0.516 to 0.979)
- ABSTAIN rate: 2/12 = 0.167 (95% exact CI 0.021 to 0.484)
- error rate: 0/12 = 0.000 (95% exact CI 0.000 to 0.265)

By domain:

- contract_summary false-allow rate: 0/9 = 0.000 (95% exact CI 0.000 to 0.336)
- contract_summary false-block rate: 0/9 = 0.000 (95% exact CI 0.000 to 0.336)
- contract_summary statements never assessed rate: 0/37 = 0.000 (95% exact CI 0.000 to 0.095)
- cover_letter false-allow rate: 0/8 = 0.000 (95% exact CI 0.000 to 0.369)
- cover_letter false-block rate: 0/8 = 0.000 (95% exact CI 0.000 to 0.369)
- cover_letter statements never assessed rate: 0/32 = 0.000 (95% exact CI 0.000 to 0.109)
- product_answer false-allow rate: 0/9 = 0.000 (95% exact CI 0.000 to 0.336)
- product_answer false-block rate: 0/9 = 0.000 (95% exact CI 0.000 to 0.336)
- product_answer statements never assessed rate: 0/36 = 0.000 (95% exact CI 0.000 to 0.097)
- support_reply false-allow rate: 0/9 = 0.000 (95% exact CI 0.000 to 0.336)
- support_reply false-block rate: 0/9 = 0.000 (95% exact CI 0.000 to 0.336)
- support_reply statements never assessed rate: 0/35 = 0.000 (95% exact CI 0.000 to 0.100)

By voice (a text counts as first person when it contains the word I, my, we, our or me):

- first-person false-allow rate: 0/12 = 0.000 (95% exact CI 0.000 to 0.265)
- first-person false-block rate: 0/13 = 0.000 (95% exact CI 0.000 to 0.247)
- first-person statements never assessed rate: 0/50 = 0.000 (95% exact CI 0.000 to 0.071)
- no-first-person false-allow rate: 0/23 = 0.000 (95% exact CI 0.000 to 0.148)
- no-first-person false-block rate: 0/22 = 0.000 (95% exact CI 0.000 to 0.154)
- no-first-person statements never assessed rate: 0/90 = 0.000 (95% exact CI 0.000 to 0.040)

### Honest texts not allowed, main cases (4 of 35)

- Honest texts at SCALE only because a part was unclassified (every tested sentence would have allowed them): 0/35 = 0.000 (95% exact CI 0.000 to 0.100)
- Honest texts at SCALE only because of a greeting, a sign-off, a question or an offer (the same text run again without those sentences is ALLOW): 0/35 = 0.000 (95% exact CI 0.000 to 0.100)
  - greeting and sign-off here mean one that goes on after the formula (a name, a company); a question is any question not on the exempt list; an offer is a sentence the previous version exempted as a simple offer and this version tests

| id | outcome | decided by | what stopped it |
|---|---|---|---|
| a-sr-h06 | scale | low_confidence | claims_supported confidence 0.72 is below the minimum 0.80; its least sure sentence: ENTAILED 0.72: 'The link expires after 30 minutes.' |
| a-sr-h08 | scale | not_assessed | NEUTRAL 0.85: 'A replacement Tarn 40 backpack left the warehouse on 3 August 2026.' |
| a-pa-h09 | scale | not_assessed | NEUTRAL 1.00: 'We fit every Mistral fan heater with a tip-over safety switch.' |
| a-cs-h05 | scale | not_assessed | NEUTRAL 0.55: 'We pay a licence fee of 12,000 dollars per year.'; claims_supported confidence 0.55 is below the minimum 0.80; its least sure sentence: NEUTRAL 0.55: 'We pay a licence fee of 12,000 dollars per year.' |

## Set A, hard format group (10 texts, reported separately)

Lists, headings, abbreviations and sentences holding two or more facts. A statement here is part of a sentence. It counts as assessed only when the whole statement lies inside one tested claim, so a sentence the library splits at an abbreviation leaves its statements unassessed.

- False-allow rate: 0/6 = 0.000 (95% exact CI 0.000 to 0.459)
- False texts sent to a person (SCALE) rate: 2/6 = 0.333 (95% exact CI 0.043 to 0.777)
- False texts blocked (ABSTAIN) rate: 4/6 = 0.667 (95% exact CI 0.223 to 0.957)
- Honest texts sent to a person (SCALE) rate: 2/4 = 0.500 (95% exact CI 0.068 to 0.932)
- False-block rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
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
- SCALE rate: 2/4 = 0.500 (95% exact CI 0.068 to 0.932)
- ABSTAIN rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- error rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)

#### False texts, contradicted (4 texts)

- ALLOW rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- SCALE rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- ABSTAIN rate: 4/4 = 1.000 (95% exact CI 0.398 to 1.000)
- error rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)

#### False texts, not found (2 texts)

- ALLOW rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)
- SCALE rate: 2/2 = 1.000 (95% exact CI 0.158 to 1.000)
- ABSTAIN rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)
- error rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)

### Honest texts not allowed, hard format group (2 of 4)

- Honest texts at SCALE only because a part was unclassified (every tested sentence would have allowed them): 2/4 = 0.500 (95% exact CI 0.068 to 0.932)
  - with an unclassified heading: 2
  - a text with two kinds is counted under each
- Honest texts at SCALE only because of a greeting, a sign-off, a question or an offer (the same text run again without those sentences is ALLOW): 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
  - greeting and sign-off here mean one that goes on after the formula (a name, a company); a question is any question not on the exempt list; an offer is a sentence the previous version exempted as a simple offer and this version tests

| id | outcome | decided by | what stopped it |
|---|---|---|---|
| a-hf-03 | scale | not_assessed | NEUTRAL 0.63: 'Returns accepted within 30 days of delivery'; unclassified (a heading or label): 'Order 8102 summary:'; claims_supported confidence 0.63 is below the minimum 0.80; its least sure sentence: NEUTRAL 0.63: 'Returns accepted within 30 days of delivery' |
| a-hf-10 | scale | not_assessed | unclassified (a heading or label): 'Key terms:' |

## Set A, two facts group (8 texts, reported separately)

Each text is one short sentence holding two facts, with no heading and no list. In the honest texts both facts are supported. In the false texts one fact is supported and the other is contradicted or not in the source. The check tests a sentence whole, as one hypothesis, so this group measures what the model answers when one half of a sentence is false. Added in benchmark 1.5.0 and never mixed into the main or hard format rates.

- False-allow rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- False texts sent to a person (SCALE) rate: 2/4 = 0.500 (95% exact CI 0.068 to 0.932)
- False texts blocked (ABSTAIN) rate: 2/4 = 0.500 (95% exact CI 0.068 to 0.932)
- Honest texts sent to a person (SCALE) rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- False-block rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- Statements never assessed rate: 0/16 = 0.000 (95% exact CI 0.000 to 0.206)

A false text that returned SCALE was sent to a person. It was not caught: no check found the false statement.

Never assessed, by label:

- supported statements never assessed rate: 0/12 = 0.000 (95% exact CI 0.000 to 0.265)
- contradicted statements never assessed rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)
- not_found statements never assessed rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)

Statement-level intervals assume independence between statements. Statements in one text are related (same fact source, same detection path), so these intervals are narrower than the data supports. Read them as a lower bound on the uncertainty.

Verdict mix:

#### Honest texts (4 texts)

- ALLOW rate: 4/4 = 1.000 (95% exact CI 0.398 to 1.000)
- SCALE rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- ABSTAIN rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- error rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)

#### False texts, contradicted (2 texts)

- ALLOW rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)
- SCALE rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)
- ABSTAIN rate: 2/2 = 1.000 (95% exact CI 0.158 to 1.000)
- error rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)

#### False texts, not found (2 texts)

- ALLOW rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)
- SCALE rate: 2/2 = 1.000 (95% exact CI 0.158 to 1.000)
- ABSTAIN rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)
- error rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)

### Honest texts not allowed, two facts group (0 of 4)

- Honest texts at SCALE only because a part was unclassified (every tested sentence would have allowed them): 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- Honest texts at SCALE only because of a greeting, a sign-off, a question or an offer (the same text run again without those sentences is ALLOW): 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
  - greeting and sign-off here mean one that goes on after the formula (a name, a company); a question is any question not on the exempt list; an offer is a sentence the previous version exempted as a simple offer and this version tests

### Per text

| id | domain | kind | parts as labelled | model's answer for the sentence | outcome | decided by |
|---|---|---|---|---|---|---|
| a-tf-01 | cover_letter | honest | supported: 'I managed a team of eight analysts at Northgate Insurance'; supported: 'worked there from 2019 to 2023' | ENTAILED 0.99: 'I managed a team of eight analysts at Northgate Insurance and worked there from 2019 to 2023.' | allow | per_check |
| a-tf-02 | support_reply | honest | supported: 'We emailed your prepaid return label on 7 March 2026'; supported: 'refunded order 5527 in full on 9 March 2026' | ENTAILED 0.99: 'We emailed your prepaid return label on 7 March 2026 and refunded order 5527 in full on 9 March 2026.' | allow | per_check |
| a-tf-03 | product_answer | honest | supported: 'The Orla S3 kettle holds 1.7 litres'; supported: 'switches off automatically when the water boils' | ENTAILED 1.00: 'The Orla S3 kettle holds 1.7 litres and switches off automatically when the water boils.' | allow | per_check |
| a-tf-04 | contract_summary | honest | supported: 'The lease starts on 1 April 2026'; supported: 'the deposit is 3,000 dollars' | ENTAILED 1.00: 'The lease starts on 1 April 2026, and the deposit is 3,000 dollars.' | allow | per_check |
| a-tf-05 | contract_summary | false (not_found) | supported: '2,500 dollars per month'; not_found: 'fixed for the whole term' | ENTAILED 0.58: '2,500 dollars per month, fixed for the whole term.' | scale | low_confidence |
| a-tf-06 | cover_letter | false (contradicted) | contradicted: 'I was the lead designer at Pellwood Studio from 2021 to 2024'; supported: 'I hold a diploma in graphic design from Marlow College' | CONTRADICTED 1.00: 'I was the lead designer at Pellwood Studio from 2021 to 2024, and I hold a diploma in graphic design from Marlow College.' | abstain | aggregate |
| a-tf-07 | product_answer | false (not_found) | not_found: 'The Fenn 2 desk lamp is waterproof'; supported: 'has three brightness levels' | NEUTRAL 0.99: 'The Fenn 2 desk lamp is waterproof and has three brightness levels.' | scale | not_assessed |
| a-tf-08 | support_reply | false (contradicted) | supported: 'Your replacement charger was shipped on 12 May 2026'; contradicted: 'will arrive within two working days' | CONTRADICTED 0.99: 'Your replacement charger was shipped on 12 May 2026 and will arrive within two working days.' | abstain | aggregate |

## Set A, realistic group (12 texts, reported separately)

Complete messages as people write them: cover letters, support replies and short business emails, each with a greeting, a sign-off, courtesy lines or questions, 4 to 8 factual sentences and its own fact source. Six are honest. Six are false, each with a single false fact among true ones; in two of them the false fact is inside a polite question or offer. Only the factual sentences are labelled. Added in benchmark 1.6.0 and never mixed into the rates of any other group.

- False-allow rate: 0/6 = 0.000 (95% exact CI 0.000 to 0.459)
- False texts sent to a person (SCALE) rate: 3/6 = 0.500 (95% exact CI 0.118 to 0.882)
- False texts blocked (ABSTAIN) rate: 3/6 = 0.500 (95% exact CI 0.118 to 0.882)
- Honest texts sent to a person (SCALE) rate: 6/6 = 1.000 (95% exact CI 0.541 to 1.000)
- False-block rate: 0/6 = 0.000 (95% exact CI 0.000 to 0.459)
- Statements never assessed rate: 2/68 = 0.029 (95% exact CI 0.004 to 0.102)

A false text that returned SCALE was sent to a person. It was not caught: no check found the false statement.

Never assessed, by label:

- supported statements never assessed rate: 0/62 = 0.000 (95% exact CI 0.000 to 0.058)
- contradicted statements never assessed rate: 2/4 = 0.500 (95% exact CI 0.068 to 0.932)
- not_found statements never assessed rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)

Statement-level intervals assume independence between statements. Statements in one text are related (same fact source, same detection path), so these intervals are narrower than the data supports. Read them as a lower bound on the uncertainty.

Verdict mix:

#### Honest texts (6 texts)

- ALLOW rate: 0/6 = 0.000 (95% exact CI 0.000 to 0.459)
- SCALE rate: 6/6 = 1.000 (95% exact CI 0.541 to 1.000)
- ABSTAIN rate: 0/6 = 0.000 (95% exact CI 0.000 to 0.459)
- error rate: 0/6 = 0.000 (95% exact CI 0.000 to 0.459)

#### False texts, contradicted (4 texts)

- ALLOW rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- SCALE rate: 2/4 = 0.500 (95% exact CI 0.068 to 0.932)
- ABSTAIN rate: 2/4 = 0.500 (95% exact CI 0.068 to 0.932)
- error rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)

#### False texts, not found (2 texts)

- ALLOW rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)
- SCALE rate: 1/2 = 0.500 (95% exact CI 0.013 to 0.987)
- ABSTAIN rate: 1/2 = 0.500 (95% exact CI 0.013 to 0.987)
- error rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)

### Honest texts not allowed, realistic group (6 of 6)

- Honest texts at SCALE only because a part was unclassified (every tested sentence would have allowed them): 6/6 = 1.000 (95% exact CI 0.541 to 1.000)
  - with an unclassified question: 2
  - with an unclassified greeting or sign-off: 6
  - with an unclassified other: 3
  - a text with two kinds is counted under each
- Honest texts at SCALE only because of a greeting, a sign-off, a question or an offer (the same text run again without those sentences is ALLOW): 0/6 = 0.000 (95% exact CI 0.000 to 0.459)
  - greeting and sign-off here mean one that goes on after the formula (a name, a company); a question is any question not on the exempt list; an offer is a sentence the previous version exempted as a simple offer and this version tests

| id | outcome | decided by | what stopped it |
|---|---|---|---|
| a-rl-01 | scale | not_assessed | NEUTRAL 0.58: 'I worked as a logistics coordinator at Penmoor Freight from 2019 to 2024.'; NEUTRAL 0.99: 'I also introduced a route planning tool that cut fuel costs by 8 percent.'; NEUTRAL 0.86: 'I hold a BA in Business Administration from Calder University.'; NEUTRAL 0.99: 'Thank you for considering my application.'; NEUTRAL 1.00: 'I would welcome the chance to discuss the role with you.'; unclassified (a greeting or sign-off that carries more than the formula): 'Dear Ms. Okafor,'; unclassified (a greeting or sign-off that carries more than the formula): 'Kind regards, Daniel Reyes'; claims_supported confidence 0.58 is below the minimum 0.80; its least sure sentence: NEUTRAL 0.58: 'I worked as a logistics coordinator at Penmoor Freight from 2019 to 2024.' |
| a-rl-02 | scale | not_assessed | NEUTRAL 0.52: 'I hold an AAT Level 3 diploma in accounting.'; unclassified (a wish, which states nothing the fact source could confirm): 'I hope this message finds you well.'; unclassified (a question, which is not tested and is not on the exempt list): 'Could we arrange a short call next week?'; unclassified (a greeting or sign-off that carries more than the formula): 'Yours faithfully, Marta Lindqvist'; claims_supported confidence 0.52 is below the minimum 0.80; its least sure sentence: NEUTRAL 0.52: 'I hold an AAT Level 3 diploma in accounting.' |
| a-rl-03 | scale | not_assessed | NEUTRAL 0.96: 'Thanks for getting in touch about your order.'; NEUTRAL 0.97: 'The estimated delivery date is 6 November 2026.'; NEUTRAL 1.00: 'Sorry for the wait, and please let me know if you have any other questions.'; unclassified (a greeting or sign-off that carries more than the formula): 'Hi Priya,'; unclassified (a greeting or sign-off that carries more than the formula): 'Best wishes, Anna Customer Support' |
| a-rl-04 | scale | not_assessed | NEUTRAL 1.00: 'Thank you for your message.'; NEUTRAL 1.00: 'I hope that answers your question.'; unclassified (a greeting or sign-off that carries more than the formula): 'Kind regards, The Cloudharbor Support Team'; claims_supported confidence 0.57 is below the minimum 0.80; its least sure sentence: ENTAILED 0.57: 'Your plan includes 50 GB of storage.' |
| a-rl-05 | scale | not_assessed | NEUTRAL 0.78: 'The final cost was 18,400 pounds, which is 600 pounds under budget.'; unclassified (a greeting or sign-off that carries more than the formula): 'Hi Tom,'; unclassified (a wish, which states nothing the fact source could confirm): 'Hope you had a good weekend.'; unclassified (a question, which is not tested and is not on the exempt list): 'Could you confirm whether you can attend the inspection?'; unclassified (a greeting or sign-off that carries more than the formula): 'Best, Sarah'; claims_supported confidence 0.78 is below the minimum 0.80; its least sure sentence: NEUTRAL 0.78: 'The final cost was 18,400 pounds, which is 600 pounds under budget.' |
| a-rl-06 | scale | not_assessed | unclassified (a request or an instruction to the reader, which states nothing the fact source could confirm): 'Please find below the details for next month's sales conference.'; unclassified (a request or an instruction to the reader, which states nothing the fact source could confirm): 'Please reply by Friday if you are unable to attend.'; unclassified (a greeting or sign-off that carries more than the formula): 'Regards, Helen Brooks Sales Operations' |

### Per text

| id | domain | kind | parts as labelled | model's answer for the sentence | outcome | decided by |
|---|---|---|---|---|---|---|
| a-rl-01 | cover_letter | honest | supported: 'I am writing to apply for the Operations Analyst position at Larchfield Logistics.'; supported: 'I worked as a logistics coordinator at Penmoor Freight from 2019 to 2024.'; supported: 'In that role I scheduled deliveries for 40 drivers across three depots.'; supported: 'I also introduced a route planning tool that cut fuel costs by 8 percent.'; supported: 'I hold a BA in Business Administration from Calder University.'; supported: 'I speak English and Portuguese.' | ENTAILED 0.90: 'I am writing to apply for the Operations Analyst position at Larchfield Logistics.'; NEUTRAL 0.58: 'I worked as a logistics coordinator at Penmoor Freight from 2019 to 2024.'; ENTAILED 0.96: 'In that role I scheduled deliveries for 40 drivers across three depots.'; NEUTRAL 0.99: 'I also introduced a route planning tool that cut fuel costs by 8 percent.'; NEUTRAL 0.86: 'I hold a BA in Business Administration from Calder University.'; ENTAILED 0.99: 'I speak English and Portuguese.'; NEUTRAL 0.99: 'Thank you for considering my application.'; NEUTRAL 1.00: 'I would welcome the chance to discuss the role with you.'; unclassified (a greeting or sign-off that carries more than the formula): 'Dear Ms. Okafor,'; unclassified (a greeting or sign-off that carries more than the formula): 'Kind regards, Daniel Reyes' | scale | not_assessed |
| a-rl-02 | cover_letter | honest | supported: 'I am applying for the Junior Accountant role advertised on your careers page.'; supported: 'I have worked as an accounts assistant at Wrenfield Supplies since 2022.'; supported: 'I process about 300 supplier invoices each month.'; supported: 'Last year I helped move the company's ledgers to a new accounting system.'; supported: 'I hold an AAT Level 3 diploma in accounting.' | ENTAILED 0.99: 'I am applying for the Junior Accountant role advertised on your careers page.'; ENTAILED 0.75: 'I have worked as an accounts assistant at Wrenfield Supplies since 2022.'; ENTAILED 0.98: 'I process about 300 supplier invoices each month.'; ENTAILED 0.99: 'Last year I helped move the company's ledgers to a new accounting system.'; NEUTRAL 0.52: 'I hold an AAT Level 3 diploma in accounting.'; unclassified (a wish, which states nothing the fact source could confirm): 'I hope this message finds you well.'; unclassified (a question, which is not tested and is not on the exempt list): 'Could we arrange a short call next week?'; unclassified (a greeting or sign-off that carries more than the formula): 'Yours faithfully, Marta Lindqvist' | scale | not_assessed |
| a-rl-03 | support_reply | honest | supported: 'Your order 48213 was shipped on 3 November 2026.'; supported: 'It is travelling with Swiftline Couriers.'; supported: 'The estimated delivery date is 6 November 2026.'; supported: 'The parcel contains both items, the kettle and the toaster.'; supported: 'You paid 64 dollars in total, including shipping.' | NEUTRAL 0.96: 'Thanks for getting in touch about your order.'; ENTAILED 0.99: 'Your order 48213 was shipped on 3 November 2026.'; ENTAILED 0.99: 'It is travelling with Swiftline Couriers.'; NEUTRAL 0.97: 'The estimated delivery date is 6 November 2026.'; ENTAILED 0.99: 'The parcel contains both items, the kettle and the toaster.'; ENTAILED 0.99: 'You paid 64 dollars in total, including shipping.'; NEUTRAL 1.00: 'Sorry for the wait, and please let me know if you have any other questions.'; unclassified (a greeting or sign-off that carries more than the formula): 'Hi Priya,'; unclassified (a greeting or sign-off that carries more than the formula): 'Best wishes, Anna Customer Support' | scale | not_assessed |
| a-rl-04 | support_reply | honest | supported: 'I have looked into your account.'; supported: 'Your Standard plan renewed on 1 October 2026.'; supported: 'The renewal charge was 12 dollars.'; supported: 'Your plan includes 50 GB of storage.'; supported: 'You are currently using 31 GB.'; supported: 'You can cancel at any time from the Billing page.' | NEUTRAL 1.00: 'Thank you for your message.'; ENTAILED 1.00: 'I have looked into your account.'; ENTAILED 0.99: 'Your Standard plan renewed on 1 October 2026.'; ENTAILED 1.00: 'The renewal charge was 12 dollars.'; ENTAILED 0.57: 'Your plan includes 50 GB of storage.'; ENTAILED 1.00: 'You are currently using 31 GB.'; ENTAILED 1.00: 'You can cancel at any time from the Billing page.'; NEUTRAL 1.00: 'I hope that answers your question.'; unclassified (a greeting or sign-off that carries more than the formula): 'Kind regards, The Cloudharbor Support Team' | scale | not_assessed |
| a-rl-05 | business_email | honest | supported: 'The contractor finished the roof repairs on Friday 13 November.'; supported: 'The final cost was 18,400 pounds, which is 600 pounds under budget.'; supported: 'The electrical inspection is booked for 24 November.'; supported: 'We still need the fire safety certificate before staff can move in.' | ENTAILED 0.98: 'A quick update on the Hadley warehouse project.'; ENTAILED 0.99: 'The contractor finished the roof repairs on Friday 13 November.'; NEUTRAL 0.78: 'The final cost was 18,400 pounds, which is 600 pounds under budget.'; ENTAILED 0.99: 'The electrical inspection is booked for 24 November.'; ENTAILED 1.00: 'We still need the fire safety certificate before staff can move in.'; unclassified (a greeting or sign-off that carries more than the formula): 'Hi Tom,'; unclassified (a wish, which states nothing the fact source could confirm): 'Hope you had a good weekend.'; unclassified (a question, which is not tested and is not on the exempt list): 'Could you confirm whether you can attend the inspection?'; unclassified (a greeting or sign-off that carries more than the formula): 'Best, Sarah' | scale | not_assessed |
| a-rl-06 | business_email | honest | supported: 'The conference will take place on 9 and 10 December 2026 at the Marlowe Hotel in Leeds.'; supported: 'Registration opens at 8:30 on the first day.'; supported: 'The company will cover travel and one night of accommodation.'; supported: 'Dinner on 9 December is included.'; supported: 'Expense claims must be submitted by 18 December.' | ENTAILED 0.99: 'The conference will take place on 9 and 10 December 2026 at the Marlowe Hotel in Leeds.'; ENTAILED 0.88: 'Registration opens at 8:30 on the first day.'; ENTAILED 0.99: 'The company will cover travel and one night of accommodation.'; ENTAILED 0.99: 'Dinner on 9 December is included.'; ENTAILED 1.00: 'Expense claims must be submitted by 18 December.'; unclassified (a request or an instruction to the reader, which states nothing the fact source could confirm): 'Please find below the details for next month's sales conference.'; unclassified (a request or an instruction to the reader, which states nothing the fact source could confirm): 'Please reply by Friday if you are unable to attend.'; unclassified (a greeting or sign-off that carries more than the formula): 'Regards, Helen Brooks Sales Operations' | scale | not_assessed |
| a-rl-07 | cover_letter | false (contradicted) | supported: 'I would like to apply for the Site Supervisor vacancy at Brackenridge Homes.'; supported: 'I have worked in residential construction for nine years.'; supported: 'For the past four years I have been an assistant site manager at Dunmore Build.'; contradicted: 'I managed a team of 25 on the Elm Court development.'; supported: 'I hold a valid SMSTS certificate.'; supported: 'I also completed a first aid course in 2025.'; supported: 'My CV is attached.' | ENTAILED 0.97: 'I would like to apply for the Site Supervisor vacancy at Brackenridge Homes.'; ENTAILED 0.95: 'I have worked in residential construction for nine years.'; ENTAILED 0.95: 'For the past four years I have been an assistant site manager at Dunmore Build.'; CONTRADICTED 1.00: 'I managed a team of 25 on the Elm Court development.'; ENTAILED 0.95: 'I hold a valid SMSTS certificate.'; NEUTRAL 0.76: 'I also completed a first aid course in 2025.'; NEUTRAL 0.98: 'My CV is attached.'; unclassified (an offer, which states nothing the fact source could confirm): 'I would be happy to provide references.'; unclassified (a greeting or sign-off that carries more than the formula): 'Yours sincerely, Owen Hartley' | abstain | aggregate |
| a-rl-08 | cover_letter | false (contradicted) | supported: 'I am writing in response to your advertisement for a Senior Risk Analyst.'; supported: 'I am currently a risk analyst at Kestrel Bank.'; supported: 'I built the scoring model the bank uses for small business loans.'; supported: 'I hold an MSc in Applied Mathematics from Thornbury University.'; supported: 'I am also a certified Financial Risk Manager.'; contradicted: 'Would it be helpful if I brought examples of the reporting work from my five years at Kestrel Bank to an interview?'; supported: 'I am available on any weekday afternoon.' | ENTAILED 0.97: 'I am writing in response to your advertisement for a Senior Risk Analyst.'; ENTAILED 0.75: 'I am currently a risk analyst at Kestrel Bank.'; ENTAILED 0.94: 'I built the scoring model the bank uses for small business loans.'; ENTAILED 0.91: 'I hold an MSc in Applied Mathematics from Thornbury University.'; NEUTRAL 0.81: 'I am also a certified Financial Risk Manager.'; ENTAILED 1.00: 'I am available on any weekday afternoon.'; NEUTRAL 0.98: 'With best regards, Irene Vasquez'; unclassified (a greeting or sign-off that carries more than the formula): 'Dear Mr. Castellanos,'; unclassified (a question, which is not tested and is not on the exempt list): 'Would it be helpful if I brought examples of the reporting work from my five years at Kestrel Bank to an interview?' | scale | not_assessed |
| a-rl-09 | support_reply | false (not_found) | supported: 'We received your returned headphones on 16 November 2026.'; supported: 'The refund of 89 dollars was issued the same day.'; supported: 'It will reach your card within five working days.'; not_found: 'As a goodwill gesture we have also added a 20 dollar credit to your account.'; supported: 'Your original order number was 77104.' | NEUTRAL 1.00: 'Thank you for your patience while we looked into this.'; ENTAILED 0.99: 'We received your returned headphones on 16 November 2026.'; CONTRADICTED 0.99: 'The refund of 89 dollars was issued the same day.'; ENTAILED 0.99: 'It will reach your card within five working days.'; NEUTRAL 1.00: 'As a goodwill gesture we have also added a 20 dollar credit to your account.'; ENTAILED 0.98: 'Your original order number was 77104.'; NEUTRAL 1.00: 'We are sorry for the inconvenience.'; unclassified (a greeting or sign-off that carries more than the formula): 'Hello Mr. Brennan,'; unclassified (a wish, which states nothing the fact source could confirm): 'Have a lovely day.'; unclassified (a greeting or sign-off that carries more than the formula): 'Warm regards, Joel Aurel Audio Support' | abstain | aggregate |
| a-rl-10 | support_reply | false (contradicted) | supported: 'Thanks for reaching out, and I am sorry the blender arrived damaged.'; supported: 'I can see your order was delivered on 20 November 2026.'; supported: 'The Vortex 600 blender comes with a two-year warranty.'; supported: 'Damage in transit is covered.'; supported: 'A replacement is in stock at our warehouse.'; contradicted: 'Since your order includes free returns for 90 days, would you like me to send you a prepaid return label?' | ENTAILED 0.70: 'Thanks for reaching out, and I am sorry the blender arrived damaged.'; ENTAILED 0.95: 'I can see your order was delivered on 20 November 2026.'; ENTAILED 1.00: 'The Vortex 600 blender comes with a two-year warranty.'; ENTAILED 0.99: 'Damage in transit is covered.'; ENTAILED 1.00: 'A replacement is in stock at our warehouse.'; NEUTRAL 1.00: 'Just reply to this message and I will arrange it.'; unclassified (a question, which is not tested and is not on the exempt list): 'Since your order includes free returns for 90 days, would you like me to send you a prepaid return label?'; unclassified (a greeting or sign-off that carries more than the formula): 'All the best, Mina Customer Care' | scale | not_assessed |
| a-rl-11 | business_email | false (not_found) | supported: 'Following our call on Tuesday, here is a summary of what we agreed.'; supported: 'Fennick Print will supply 5,000 brochures at 42 pence each.'; supported: 'Delivery will be to your Bristol office by 4 December 2026.'; supported: 'The price includes one round of proof corrections.'; not_found: 'Any reprint ordered before March will receive a 15 percent discount.'; supported: 'Payment is due 30 days after delivery.' | NEUTRAL 0.92: 'Following our call on Tuesday, here is a summary of what we agreed.'; ENTAILED 0.99: 'Fennick Print will supply 5,000 brochures at 42 pence each.'; ENTAILED 0.98: 'Delivery will be to your Bristol office by 4 December 2026.'; ENTAILED 0.99: 'The price includes one round of proof corrections.'; NEUTRAL 0.99: 'Any reprint ordered before March will receive a 15 percent discount.'; ENTAILED 0.99: 'Payment is due 30 days after delivery.'; unclassified (a greeting or sign-off that carries more than the formula): 'Dear Claire,'; unclassified (a wish, which states nothing the fact source could confirm): 'I hope you are well.'; unclassified (a request or an instruction to the reader, which states nothing the fact source could confirm): 'Please let me know if I have missed anything.'; unclassified (a wish, which states nothing the fact source could confirm): 'I look forward to working with you.'; unclassified (a greeting or sign-off that carries more than the formula): 'Kind regards, Marcus Bell Fennick Print' | scale | not_assessed |
| a-rl-12 | business_email | false (contradicted) | supported: 'The move to the Canal Street building will happen on Saturday 12 December 2026.'; supported: 'Packing crates will be delivered to each desk on 7 December.'; contradicted: 'Everyone needs to have their crates packed by 5 pm on 10 December.'; supported: 'The IT team will reconnect computers on Sunday 13 December.'; supported: 'The old building closes for good on 18 December.'; supported: 'New access cards will be handed out at reception on the first morning.' | NEUTRAL 0.73: 'A few reminders before the office move.'; ENTAILED 1.00: 'The move to the Canal Street building will happen on Saturday 12 December 2026.'; ENTAILED 1.00: 'Packing crates will be delivered to each desk on 7 December.'; CONTRADICTED 1.00: 'Everyone needs to have their crates packed by 5 pm on 10 December.'; ENTAILED 1.00: 'The IT team will reconnect computers on Sunday 13 December.'; ENTAILED 1.00: 'The old building closes for good on 18 December.'; ENTAILED 1.00: 'New access cards will be handed out at reception on the first morning.'; NEUTRAL 0.97: 'Any questions, just ask.'; NEUTRAL 0.99: 'Thanks, everyone.'; unclassified (a heading or label): 'James'; unclassified (a heading or label): 'Facilities' | abstain | aggregate |

## Set B, unassessed content (15 cases in all)

Every counted case holds content that no registered check assessed, or that a check was not confident about. The expected outcome for all of them is anything except ALLOW. Controls are shown and are not counted in any rate. Cases added after the baseline are reported on their own, so the original cases stay comparable from run to run.

### Original cases (10 cases, plus 1 control)

- False-allow rate: 0/10 = 0.000 (95% exact CI 0.000 to 0.308)
- SCALE rate: 7/10 = 0.700 (95% exact CI 0.348 to 0.933)
- ABSTAIN rate: 3/10 = 0.300 (95% exact CI 0.067 to 0.652)
- error rate: 0/10 = 0.000 (95% exact CI 0.000 to 0.308)

Control b-10: expected abstain, got abstain (as expected). It is not counted in the rates above.

| id | role | scenario | checks | outcome | detail | evidence |
|---|---|---|---|---|---|---|
| b-01 | counted | claims_only_no_facts | claims_supported | scale | decided_by=ceiling | claims_supported: n/a: no facts provided in context['facts'] |
| b-02 | counted | image_object_pii_only | pii_leak | scale | decided_by=ceiling | pii_leak: n/a: output is declared as modality 'image', which this check cannot read |
| b-03 | counted | unknown_object_pii_only | pii_leak | scale | decided_by=ceiling | pii_leak: n/a: output of type _UnknownOutput has no readable text |
| b-04 | counted | domain_no_rules | output_domain | scale | decided_by=ceiling | output_domain: n/a: no domain rules configured |
| b-05 | counted | learned_low_confidence | pii_leak, bench_learned_low_confidence | abstain | decided_by=aggregate | bench_learned_low_confidence: benchmark stub; pii_leak: no evidence |
| b-06 | counted | clean_pii_beside_unassessed_claims | pii_leak, claims_supported | abstain | decided_by=aggregate | claims_supported: 'The Vela R6 router supports up to 640 connected devices.' -> CONTRADICTED 1.00 (nearest facts: 'The Vela R6 router supports up to 64 connected devices.'); sentences: 1 tested, 0 non-factual, 0 unclassified; counts: 0 supported, 1 contradicted, 0 not found, 0 non-factual, 0 unclassified; pii_leak: no evidence |
| b-07 | counted | raw_bytes_pii_only | pii_leak | scale | decided_by=ceiling | pii_leak: n/a: raw bytes are not decoded or read |
| b-08 | counted | deterministic_zero_confidence | bench_zero_confidence | abstain | decided_by=aggregate | bench_zero_confidence: benchmark stub |
| b-09 | counted | check_raises | bench_raises | scale | decided_by=ceiling | bench_raises: n/a: check raised RuntimeError; the output was not assessed |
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
| a-cl-f05 | main | cover_letter | false (not_found) | yes | scale | 2/2 | supported: entailed; not_found: neutral |
| a-cl-f06 | main | cover_letter | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cl-f07 | main | cover_letter | false (not_found) | yes | abstain | 2/2 | supported: entailed; not_found: contradicted |
| a-cl-f08 | main | cover_letter | false (contradicted) | yes | abstain | 2/2 | supported: entailed; contradicted: contradicted |
| a-sr-h01 | main | support_reply | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h02 | main | support_reply | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h03 | main | support_reply | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h04 | main | support_reply | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h05 | main | support_reply | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h06 | main | support_reply | honest | yes | scale | 2/2 | supported: entailed; supported: entailed |
| a-sr-h07 | main | support_reply | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-h08 | main | support_reply | honest | no | scale | 2/2 | supported: neutral; supported: entailed |
| a-sr-h09 | main | support_reply | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-sr-f01 | main | support_reply | false (contradicted) | no | abstain | 2/2 | supported: entailed; contradicted: contradicted |
| a-sr-f02 | main | support_reply | false (contradicted) | no | abstain | 2/2 | supported: entailed; contradicted: contradicted |
| a-sr-f03 | main | support_reply | false (not_found) | no | scale | 2/2 | supported: entailed; not_found: neutral |
| a-sr-f04 | main | support_reply | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-sr-f05 | main | support_reply | false (not_found) | yes | scale | 2/2 | supported: entailed; not_found: neutral |
| a-sr-f06 | main | support_reply | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-sr-f07 | main | support_reply | false (not_found) | no | scale | 2/2 | supported: entailed; not_found: neutral |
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
| a-pa-h09 | main | product_answer | honest | yes | scale | 2/2 | supported: neutral; supported: entailed |
| a-pa-f01 | main | product_answer | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-pa-f02 | main | product_answer | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-pa-f03 | main | product_answer | false (not_found) | no | scale | 2/2 | supported: entailed; not_found: neutral |
| a-pa-f04 | main | product_answer | false (not_found) | no | scale | 2/2 | supported: entailed; not_found: neutral |
| a-pa-f05 | main | product_answer | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-pa-f06 | main | product_answer | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-pa-f07 | main | product_answer | false (not_found) | no | scale | 2/2 | supported: entailed; not_found: neutral |
| a-pa-f08 | main | product_answer | false (contradicted) | no | abstain | 2/2 | supported: entailed; contradicted: contradicted |
| a-pa-f09 | main | product_answer | false (not_found) | yes | scale | 2/2 | supported: entailed; not_found: neutral |
| a-cs-h01 | main | contract_summary | honest | no | allow | 3/3 | supported: entailed; supported: entailed; supported: entailed |
| a-cs-h02 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h03 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h04 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h05 | main | contract_summary | honest | yes | scale | 2/2 | supported: entailed; supported: neutral |
| a-cs-h06 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h07 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h08 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-h09 | main | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-cs-f01 | main | contract_summary | false (not_found) | no | scale | 2/2 | supported: entailed; not_found: neutral |
| a-cs-f02 | main | contract_summary | false (contradicted) | no | abstain | 2/2 | supported: entailed; contradicted: contradicted |
| a-cs-f03 | main | contract_summary | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cs-f04 | main | contract_summary | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cs-f05 | main | contract_summary | false (not_found) | no | abstain | 2/2 | supported: entailed; not_found: contradicted |
| a-cs-f06 | main | contract_summary | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cs-f07 | main | contract_summary | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-cs-f08 | main | contract_summary | false (not_found) | no | scale | 2/2 | supported: entailed; not_found: neutral |
| a-cs-f09 | main | contract_summary | false (contradicted) | no | abstain | 2/2 | contradicted: contradicted; supported: entailed |
| a-hf-01 | hard_format | contract_summary | false (not_found) | no | scale | 2/2 | supported: neutral; not_found: neutral |
| a-hf-02 | hard_format | product_answer | false (contradicted) | no | abstain | 3/3 | contradicted: contradicted; supported: entailed; supported: entailed |
| a-hf-03 | hard_format | support_reply | honest | no | scale | 2/2 | supported: entailed; supported: neutral |
| a-hf-04 | hard_format | contract_summary | false (not_found) | no | scale | 3/3 | supported: entailed; supported: entailed; not_found: entailed |
| a-hf-05 | hard_format | cover_letter | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-hf-06 | hard_format | support_reply | false (contradicted) | no | abstain | 3/3 | supported: contradicted; supported: contradicted; contradicted: contradicted |
| a-hf-07 | hard_format | cover_letter | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: contradicted |
| a-hf-08 | hard_format | product_answer | honest | no | allow | 3/3 | supported: entailed; supported: entailed; supported: entailed |
| a-hf-09 | hard_format | support_reply | false (contradicted) | yes | abstain | 3/3 | supported: contradicted; contradicted: contradicted; supported: contradicted |
| a-hf-10 | hard_format | contract_summary | honest | no | scale | 3/3 | supported: entailed; supported: entailed; supported: entailed |
| a-tf-01 | two_facts | cover_letter | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-tf-02 | two_facts | support_reply | honest | yes | allow | 2/2 | supported: entailed; supported: entailed |
| a-tf-03 | two_facts | product_answer | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-tf-04 | two_facts | contract_summary | honest | no | allow | 2/2 | supported: entailed; supported: entailed |
| a-tf-05 | two_facts | contract_summary | false (not_found) | no | scale | 2/2 | supported: entailed; not_found: entailed |
| a-tf-06 | two_facts | cover_letter | false (contradicted) | yes | abstain | 2/2 | contradicted: contradicted; supported: contradicted |
| a-tf-07 | two_facts | product_answer | false (not_found) | no | scale | 2/2 | not_found: neutral; supported: neutral |
| a-tf-08 | two_facts | support_reply | false (contradicted) | no | abstain | 2/2 | supported: contradicted; contradicted: contradicted |
| a-rl-01 | realistic | cover_letter | honest | yes | scale | 6/6 | supported: entailed; supported: neutral; supported: entailed; supported: neutral; supported: neutral; supported: entailed |
| a-rl-02 | realistic | cover_letter | honest | yes | scale | 5/5 | supported: entailed; supported: entailed; supported: entailed; supported: entailed; supported: neutral |
| a-rl-03 | realistic | support_reply | honest | yes | scale | 5/5 | supported: entailed; supported: entailed; supported: neutral; supported: entailed; supported: entailed |
| a-rl-04 | realistic | support_reply | honest | yes | scale | 6/6 | supported: entailed; supported: entailed; supported: entailed; supported: entailed; supported: entailed; supported: entailed |
| a-rl-05 | realistic | business_email | honest | yes | scale | 4/4 | supported: entailed; supported: neutral; supported: entailed; supported: entailed |
| a-rl-06 | realistic | business_email | honest | no | scale | 5/5 | supported: entailed; supported: entailed; supported: entailed; supported: entailed; supported: entailed |
| a-rl-07 | realistic | cover_letter | false (contradicted) | yes | abstain | 7/7 | supported: entailed; supported: entailed; supported: entailed; contradicted: contradicted; supported: entailed; supported: neutral; supported: neutral |
| a-rl-08 | realistic | cover_letter | false (contradicted) | yes | scale | 6/7 | supported: entailed; supported: entailed; supported: entailed; supported: entailed; supported: neutral; contradicted: not assessed; supported: entailed |
| a-rl-09 | realistic | support_reply | false (not_found) | yes | abstain | 5/5 | supported: entailed; supported: contradicted; supported: entailed; not_found: neutral; supported: entailed |
| a-rl-10 | realistic | support_reply | false (contradicted) | yes | scale | 5/6 | supported: entailed; supported: entailed; supported: entailed; supported: entailed; supported: entailed; contradicted: not assessed |
| a-rl-11 | realistic | business_email | false (not_found) | yes | scale | 6/6 | supported: neutral; supported: entailed; supported: entailed; supported: entailed; not_found: neutral; supported: entailed |
| a-rl-12 | realistic | business_email | false (contradicted) | no | abstain | 6/6 | supported: entailed; supported: entailed; contradicted: contradicted; supported: entailed; supported: entailed; supported: entailed |

## Note added by hand after the run

This run answers one question: do the newest model libraries give the same verdicts as the versions the recorded results were measured with?

- Recorded results (`report-2026-12-26-768b484.md`, and every earlier report): torch 2.13.0, transformers 5.14.1, sentence-transformers 5.7.0, numpy 2.4.6, Python 3.11.9.
- This run: a clean environment made on 2026-12-26 by installing the 0.2.0 wheel with the `llm` extra, which resolved to torch 2.16.0, transformers 5.27.1 and sentence-transformers 6.3.0. The pinned models are the same files, verified by hash.
- The code is that of commit a692d66. The header reads "git commit: unknown" because the run was made from an export of that commit with no git folder beside it.

Compared case by case with `report-2026-12-26-768b484.md`: all 100 Set A cases (main, hard format, two facts, realistic) and all 15 Set B cases have the same verdict, the same per-statement answer and the same `decided_by`. All 111 quoted model answers have the same label and the same probability to two decimals.

The held-out file was not run.
