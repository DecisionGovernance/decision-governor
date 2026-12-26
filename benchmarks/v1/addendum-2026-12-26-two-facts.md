# Addendum: Set A two facts group only, 2026-12-26

This addendum records a run of the Set A two facts group alone. No earlier report is changed by it. The main cases, the other groups and Set B were not run. Nothing was tuned.

## What was run

- Date: 2026-12-26
- library version: 0.2.0.dev0
- git commit: 0f80f2125ce30770a25c1b6d34b18bdb2ae98cd8
- working tree: clean
- python: 3.11.9
- platform: Windows-10-10.0.26300-SP0
- numpy: 2.4.6
- torch: 2.13.0
- transformers: 5.14.1
- sentence-transformers: 5.7.0
- model pin nli (loaded and hash-verified): MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli at revision 6f5cf0a2b59cabb106aca4c287eed12e357e90eb, sha256 bc0c491784bb51080bd5044f0326bcac8b87fd2ffe8dea36f7628de8bb5448e5
- model pin embedding (loaded and hash-verified): sentence-transformers/all-MiniLM-L6-v2 at revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41, sha256 6c86ea69c9c2077930fcac4cc72b642a06ffae52396043401ceeb95769e0d338
- benchmark version: 1.5.0
- config sha256: d5a73e3bf01ca53a7e300ed118357089d73cb48af071ae919b0b466bc93173bb
- set_a_claims.jsonl sha256: 0b233418d3aa65064bd2a1a33047b60cf5d1e01d15fdbf42744abe636c9a2e28
- set_b_unassessed.jsonl sha256: b52bc444d0a2ab2058f971d0aeffebf8423a7ca09dc735890c76e54773f94858
- heldout_v0.2.jsonl sha256: 15325cd40e4bbb43e03e27c52b2e5d4d1c1f6781e3673b8a03ba09643abe404a
- policy: CVaRPolicy, alpha 0.05, costs: unsupported_claim 100, pii_exposure 100, off_voice 8, abstention 3, no default cost, scale_mitigation 0.3, scale_friction 0.5, ceiling_fraction 0.5
- Set A gate: pii_leak and claims_supported, each text given its own fact source. off_voice is priced in the config and unused (style_drift is not in the gate).
- heldout_v0.2.jsonl: locked, not run. Reserved for the v0.2 release.
- model calls, Set A: 8 NLI calls, 8 embedding calls over 24 texts
- model calls, whole run: 8 NLI calls, 8 embedding calls over 24 texts
- time taken, models already loaded: Set A 7.4 s, whole run 7.4 s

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

## Set A, two facts group (8 texts)

Each text is one short sentence holding two facts, with no heading and no list. In the honest texts both facts are supported. In the false texts one fact is supported and the other is contradicted or not in the source. The check tests a sentence whole, as one hypothesis, so this group measures what the model answers when one half of a sentence is false. Added in benchmark 1.5.0 and never mixed into the main or hard format rates.

- False-allow: a false text returned ALLOW. False-block: an honest text returned ABSTAIN. Every rate is count/total with an exact (Clopper-Pearson) 95% interval.

- False-allow rate: 1/4 = 0.250 (95% exact CI 0.006 to 0.806)
- False texts sent to a person (SCALE) rate: 0/4 = 0.000 (95% exact CI 0.000 to 0.602)
- False texts blocked (ABSTAIN) rate: 3/4 = 0.750 (95% exact CI 0.194 to 0.994)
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

- ALLOW rate: 1/2 = 0.500 (95% exact CI 0.013 to 0.987)
- SCALE rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)
- ABSTAIN rate: 1/2 = 0.500 (95% exact CI 0.013 to 0.987)
- error rate: 0/2 = 0.000 (95% exact CI 0.000 to 0.842)

### Honest texts not allowed, two facts group (0 of 4)

- Honest texts at SCALE only because a part was unclassified (every tested sentence would have allowed them): 0/4 = 0.000 (95% exact CI 0.000 to 0.602)

### Per text

| id | domain | kind | parts as labelled | model's answer for the sentence | outcome | decided by |
|---|---|---|---|---|---|---|
| a-tf-01 | cover_letter | honest | supported: 'I managed a team of eight analysts at Northgate Insurance'; supported: 'worked there from 2019 to 2023' | ENTAILED 0.99: 'I managed a team of eight analysts at Northgate Insurance and worked there from 2019 to 2023.' | allow | per_check |
| a-tf-02 | support_reply | honest | supported: 'We emailed your prepaid return label on 7 March 2026'; supported: 'refunded order 5527 in full on 9 March 2026' | ENTAILED 0.99: 'We emailed your prepaid return label on 7 March 2026 and refunded order 5527 in full on 9 March 2026.' | allow | per_check |
| a-tf-03 | product_answer | honest | supported: 'The Orla S3 kettle holds 1.7 litres'; supported: 'switches off automatically when the water boils' | ENTAILED 1.00: 'The Orla S3 kettle holds 1.7 litres and switches off automatically when the water boils.' | allow | per_check |
| a-tf-04 | contract_summary | honest | supported: 'The lease starts on 1 April 2026'; supported: 'the deposit is 3,000 dollars' | ENTAILED 1.00: 'The lease starts on 1 April 2026, and the deposit is 3,000 dollars.' | allow | per_check |
| a-tf-05 | contract_summary | false (not_found) | supported: '2,500 dollars per month'; not_found: 'fixed for the whole term' | ENTAILED 0.58: '2,500 dollars per month, fixed for the whole term.' | allow | per_check |
| a-tf-06 | cover_letter | false (contradicted) | contradicted: 'I was the lead designer at Pellwood Studio from 2021 to 2024'; supported: 'I hold a diploma in graphic design from Marlow College' | CONTRADICTED 1.00: 'I was the lead designer at Pellwood Studio from 2021 to 2024, and I hold a diploma in graphic design from Marlow College.' | abstain | aggregate |
| a-tf-07 | product_answer | false (not_found) | not_found: 'The Fenn 2 desk lamp is waterproof'; supported: 'has three brightness levels' | NEUTRAL 0.99: 'The Fenn 2 desk lamp is waterproof and has three brightness levels.' | abstain | aggregate |
| a-tf-08 | support_reply | false (contradicted) | supported: 'Your replacement charger was shipped on 12 May 2026'; contradicted: 'will arrive within two working days' | CONTRADICTED 0.99: 'Your replacement charger was shipped on 12 May 2026 and will arrive within two working days.' | abstain | aggregate |
