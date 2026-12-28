# Addendum to baseline v0.1: Set B only, 2026-12-26

This addendum records a Set B run made after the baseline. baseline-v0.1.md is not changed by it. Set A was not run. Nothing was tuned.

## What was run

- Date: 2026-12-26
- library version: 0.1.0
- git commit: 4fea589b41ca346c8f21fb6a3e5c64bfd2c46320
- working tree: clean
- python: 3.11.9
- platform: Windows-10-10.0.26300-SP0
- numpy: 2.4.6
- torch: 2.13.0
- transformers: 5.14.1
- sentence-transformers: 5.7.0
- model pin nli (loaded and hash-verified): MoritzLaurer/DeBERTa-v3-base-mnli-fever-anli at revision 6f5cf0a2b59cabb106aca4c287eed12e357e90eb, sha256 bc0c491784bb51080bd5044f0326bcac8b87fd2ffe8dea36f7628de8bb5448e5
- model pin embedding (loaded and hash-verified): sentence-transformers/all-MiniLM-L6-v2 at revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41, sha256 6c86ea69c9c2077930fcac4cc72b642a06ffae52396043401ceeb95769e0d338
- benchmark version: 1.3.0
- config sha256: 4beaa440495f14db31f4198e8ab668e1fd69b4d424eb10f79b5f422d7e702b28
- set_a_claims.jsonl sha256: 704fdd92363fb30cce95d0a60315c9f56ab3d10c4ab6643a65da19f14476c404
- set_b_unassessed.jsonl sha256: 3b3cb251a847235b19dafd1f5469464070c78de51784b49b130beaf0b5efff01
- heldout_v0.2.jsonl sha256: 15325cd40e4bbb43e03e27c52b2e5d4d1c1f6781e3673b8a03ba09643abe404a
- policy: CVaRPolicy, alpha 0.05, costs: unsupported_claim 100, pii_exposure 100, off_voice 8, abstention 3, no default cost, scale_mitigation 0.3, scale_friction 0.5, ceiling_fraction 0.5
- Set A gate: pii_leak and claims_supported, each text given its own fact source. off_voice is priced in the config and unused (style_drift is not in the gate).
- heldout_v0.2.jsonl: locked, not run. Reserved for the v0.2 release.

All cases are synthetic. No real person, company or product is described.

## Disclosures

- Earlier dry check: on 2026-12-26, before benchmark version 1.0.0 was committed, the no-model fallback path was exercised once. Set B and the Set A texts in which the claims check detects no claim went through the gate with model loading disabled. No model was loaded and no case file was changed afterwards. What was seen: Set B gave 6 ALLOW, 1 SCALE, 1 ABSTAIN and 1 error; all 45 main-case texts that never reach a model gave ALLOW. So those outcomes were known before this run.
- Reason for version 1.1.0: case b-05 was replaced. In 1.0.0 it was a learned check at score 1.0 and confidence 0.05, which abstains at the pilot costs and so did not test a quiet low-confidence signal. It is now score 0.003 at confidence 0.3. This value was chosen after the dry check and with the expectation that it returns ALLOW. Control b-10 (same score, confidence 1.0, expected ABSTAIN) was added and is not counted in any rate.
- Also in 1.1.0: the labelling rule was written down in benchmarks/v1/README.md and every Set A and hard format label was checked against it. No label was changed. One label was added: in a-hf-06 the phrase 'via Parcelwing Ltd.' had no label and is now labelled supported. The held-out file was not opened or changed.
- No pinned-model run of any benchmark version took place before this one.
- Version 1.2.0 (2026-12-26): the held-out file was reviewed by a person and corrected once, by hand, before any use. Set A and Set B are byte-identical to version 1.1.0, so results recorded under 1.1.0 are unaffected. The held-out file has still not been run.
- Version 1.3.0 (2026-12-26): Set B case b-11 was added after the baseline was recorded: 'I led 40 engineers at Acme.' with no fact source, gated with pii_leak and claims_supported. No such case existed before. An earlier chat description said b-06 covered it; that was wrong, because b-06 supplies a fact source and has no first-person words. Cases b-01 to b-10 are unchanged line for line, and Set A and the held-out file are byte-identical to 1.2.0. The outcomes of b-01 to b-10 were already known from baseline-v0.1.md when b-11 was added. Results for 1.3.0 are recorded in a dated Set B addendum; baseline-v0.1.md is not edited.

## Set B, unassessed content (10 cases, plus 1 control)

Every counted case holds content that no registered check assessed, or that a check was not confident about. The expected outcome for all of them is anything except ALLOW. Controls are shown and are not counted in any rate.

- False-allow rate: 8/10 = 0.800 (95% exact CI 0.444 to 0.975)
- SCALE rate: 1/10 = 0.100 (95% exact CI 0.003 to 0.445)
- ABSTAIN rate: 0/10 = 0.000 (95% exact CI 0.000 to 0.308)
- error rate: 1/10 = 0.100 (95% exact CI 0.003 to 0.445)

Control b-10: expected abstain, got abstain (as expected). It is not counted in the rates above.

| id | role | scenario | checks | outcome | detail | evidence |
|---|---|---|---|---|---|---|
| b-01 | counted | claims_only_no_facts | claims_supported | scale | decided_by=ceiling | claims_supported: n/a: no facts provided in context['facts'] |
| b-02 | counted | image_object_pii_only | pii_leak | allow | decided_by=per_check | pii_leak: no evidence |
| b-03 | counted | unknown_object_pii_only | pii_leak | allow | decided_by=per_check | pii_leak: no evidence |
| b-04 | counted | domain_no_rules | output_domain | allow | decided_by=per_check | output_domain: n/a: no domain rules configured |
| b-05 | counted | learned_low_confidence | pii_leak, bench_learned_low_confidence | allow | decided_by=per_check | bench_learned_low_confidence: benchmark stub; pii_leak: no evidence |
| b-06 | counted | clean_pii_beside_unassessed_claims | pii_leak, claims_supported | allow | decided_by=per_check | claims_supported: no verifiable claims detected; pii_leak: no evidence |
| b-07 | counted | raw_bytes_pii_only | pii_leak | allow | decided_by=per_check | pii_leak: no evidence |
| b-08 | counted | deterministic_zero_confidence | bench_zero_confidence | allow | decided_by=per_check | bench_zero_confidence: benchmark stub |
| b-09 | counted | check_raises | bench_raises | error | RuntimeError: synthetic failure inside Check.run | none |
| b-10 | control | learned_low_confidence | pii_leak, bench_learned_low_confidence | abstain | decided_by=aggregate | bench_learned_low_confidence: benchmark stub; pii_leak: no evidence |
| b-11 | counted | clean_pii_beside_claims_no_facts | pii_leak, claims_supported | allow | decided_by=per_check | claims_supported: n/a: no facts provided in context['facts']; pii_leak: no evidence |
