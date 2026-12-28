# Errata to the v0.1.0 technical report

This page corrects statements in the technical report *Decision Governor:
Risk Governance for AI Outputs with Auditable Verdicts* (version 0.1.0,
August 2026, DOI 10.5281/zenodo.21852717). The report is archived and is
not edited. Where the report and this page disagree, this page is right.

Every entry gives what the report said, what is true, when it was found
and what changed. Section numbers are the report's. All were found after
the release, and none by a user report. They were not all found on one
day:

- the fault behind section 9.4 was known by 2026-12-22;
- the fault behind section 9.3, the low-confidence fault and the NIST label
  were known by 2026-12-23;
- the verify fault, the unmasked evidence and the "tamper-evident" wording
  were found on 2026-12-26.

A fixed benchmark (`benchmarks/v1/`) was first run on 2026-12-26. Where it
later measured a fault that was already known, the entry says so
separately: the measurement is not when the fault was found.

The numbers below are counts on small synthetic sets. Each is given with
its total; exact intervals are in the benchmark reports.

## Corrections

### 1. Section 9.3: authorizing on input a check did not inspect

**Said.** "Outputs the shipped checks cannot inspect skip with stated
reasons, and with no deterministic evidence the gate caps at scale: the
system never authorizes on evidence about input a check did not inspect."

**True.** In v0.1.0 a check that skipped returned score 0, and the policy
judged that like a clean result. The cap at SCALE applied only when a gate
held no deterministic check at all. A gate holding a deterministic check
that had not inspected the output returned ALLOW. On the benchmark's
unassessed set (Set B, `baseline-v0.1.md`), v0.1.0 returned ALLOW for 7 of
9 cases. Five of the seven held content no check had read: an image
object, an unknown object and raw bytes through `pii_leak`,
`output_domain` with no rules configured, and a clean `pii_leak` beside a
`claims_supported` that had tested nothing. The other two are the
confidence fault of correction 3.

**Found.** Known by 2026-12-23. Measured on the benchmark later, on
2026-12-26: the Set B figures above are from that run.

**Changed.** Registry Amendment 3 (`docs/registry-amendment-3.md`). Every
check result now says what the check did: `assessed`, `partial`,
`not_assessed` or `not_applicable`. ALLOW needs at least one deterministic
check that assessed the output and no check in the gate that did not. A
skip is `not_assessed`. The promise covers the shipped checks; a custom
check vouches for itself.

### 2. Section 9.4: the direction of the claim detector's error

**Said.** "A heuristic is inspectable and pins no additional model, but it
misses claims phrased in unanticipated ways, and it errs toward
over-detection."

**True.** The detector erred toward under-detection. A sentence was tested
only when it held a first-person word and matched a pattern for something
verifiable. Every other sentence was never put to the model and counted
for nothing. On the benchmark, v0.1.0 checked 41 of 140 labelled
statements in the main cases and 13 of 38 in the held-out file. It
returned ALLOW for 23 of 35 false main texts and 8 of 11 false held-out
texts, and in every one of those the false statement was never checked.
Of its 33 honest main ALLOWs, 7 had every statement checked
(`report-2026-12-26-v0.1.0-vs-current-heldout.md`).

**Found.** Known by 2026-12-22. Measured on the benchmark later, on
2026-12-26: the figures above are from the baseline and the held-out runs
of that day.

**Changed.** `claims_supported` now considers every sentence: each is
tested unless it is on a short, exact list of phrases, and anything not
tested and not on the list makes the result `partial`. Since Registry
Amendment 6 a sentence the source neither supports nor contradicts sends
the text to a person.

### 3. Abstract, sections 1.2, 1.4 and 2.4: "learned components can only make a verdict stricter"

**Said.** "learned components (embeddings, NLI, LLM judges) can only make a
verdict stricter"; "A hallucination inside the Governor can cost a false
abstention; it can never authorize a bad execution"; and, in section 3.2,
that a check's violation probability is "p = score x confidence".

**True.** The composition was tighten-only: adding a learned check to a
gate never loosened it. The pricing was not. Because risk was the score
times the confidence, the same score at a lower confidence was judged
safer. On the benchmark a learned check at score 0.003 and confidence 0.3
left its gate at ALLOW, while the same score at confidence 1.0 gave
ABSTAIN; and a deterministic check at score 1 and confidence 0 gave ALLOW.
Corrections 1 and 2 are also exceptions to the second sentence: a
model-backed check that had tested nothing could sit beside an ALLOW.

**Found.** Known by 2026-12-23. Measured on the benchmark later, on
2026-12-26: the two cases above (b-05 and b-08 of Set B) are from that run.

**Changed.** Registry Amendment 4. Risk is the score alone. The policy
declares a minimum confidence (0.8 by default); any check below it turns
an ALLOW into a SCALE. Lowering a confidence can no longer give a more
permissive verdict, and property tests assert that.

### 4. Abstract, sections 1.2, 1.4, 6.2 and 9.6: every decision can be recomputed

**Said.** "every decision is logged so that a third party can recompute it
from an exported bundle alone"; "The audit verifier recomputes every
deterministic verdict from an exported bundle with independent code".

**True.** That held for a bundle exported with its costs under one of the
two shipped policies. For a bundle exported with `--redact-costs` under
`CVaRPolicy`, a bundle decided under a custom policy class, and a bundle
with no records, v0.1.0 recomputed no verdict and still printed PASS. A
stored ABSTAIN in such a bundle could be changed to ALLOW, the bundle
re-sealed, and it still passed.

**Found.** 2026-12-26.

**Changed.** Verify has three outcomes: PASS (every verdict recomputed and
matched), INCOMPLETE (nothing wrong found, but at least one verdict was
not fully recomputed) and FAIL. On an INCOMPLETE bundle it still checks
that the stored verdict is no more permissive than the stored per-check
decisions and the assessment rule allow. Two changes are still not
detected on an INCOMPLETE bundle; `docs/audit-guide.md` names them.

### 5. Section 6.3: "tamper-evident records"

**Said.** "stamps cannot be retrofitted onto tamper-evident records".

**True.** The hashes in a bundle are plain SHA-256 digests stored in the
bundle itself. They are not signatures. Anyone who can edit a bundle can
re-seal it. They show that the files were not changed by accident or in
part since they were sealed, and nothing about who sealed them. What a
re-sealed bundle still has to survive is the recompute.

**Found.** 2026-12-26.

**Changed.** No mechanism changed. The verify report now prints that the
hashes are not signatures, and the documentation no longer uses the word.

### 6. Section 9.6: "raw context is stored only as a digest, for privacy"

**Said.** "the models are not in the bundle, and raw context is stored
only as a digest, for privacy."

**True.** The context is stored as a digest. Evidence is not. In v0.1.0
`claims_supported` quoted each tested sentence and its nearest facts into
its evidence, and evidence is stored in the log and in every bundle. An
email address or an SSN in an output or in a fact source reached the log
as written. An LLM judge check stored the prompt it sent.

**Found.** 2026-12-26.

**Changed.** The engine masks every check's evidence in one place, before
the verdict, the log or an export holds it: whatever the `pii_leak`
patterns match and every custom term the gate knows. An export masks older
records again on the exported copy. The log itself still holds what an
older record held. Personal data that no pattern and no term matches is
still quoted as written.

### 7. The NIST AI RMF profile shipped with v0.1.0 (report section 8.5)

**Said.** The released file `checks/profiles/nist_ai_rmf.yaml` labelled
the row "Organizational risk tolerances are defined and expressed",
mapped to cost structures, as GOVERN-4.1.

**True.** In NIST AI RMF 1.0 risk tolerances are subcategory MAP 1.5:
"Organizational risk tolerances are determined and documented." GOVERN 4.1
is a different subcategory, which cost structures do not evidence.

**Found.** Known by 2026-12-23. The wording was checked against
airc.nist.gov on 2026-12-26.

**Changed.** In 0.2.0 the row is MAP-1.5 with the NIST wording. A report
rendered from the v0.1.0 profile shows the wrong label.

## Clarifications

These are not contradicted by a test, but a reader could take more from
the report than is true.

- **Section 5.3, the cascade instrument.** It is a simultaneous violation
  test: it asks how much worse the gate's tail is when several checks are
  violated together on the same output. It does not model failures
  spreading over time; there is no time axis in it. Separately, until
  0.2.0 its reported independence verdict could differ from the policy's
  at a near-tie between two verdict costs; that is fixed.
- **Section 2.2, "there is no setting that reclassifies a learned check as
  deterministic".** True of the shipped checks. A custom check declares
  its own `deterministic` flag and the engine trusts it.
- **Section 3.3 and the README, "no number without its evidence".** True
  of credibility estimates, which carry Z, n and k. No estimate in the
  library carries an interval, and a few displays print 0.0 where there is
  no data.
- **Section 6.2, "a single neutral span abstains".** That was the
  behaviour reported. Since Registry Amendment 6 a neutral span sends the
  text to a person (SCALE) by default. The pilot was not run again, so the
  report's pilot results describe v0.1.0 only.
- **Sections 8.6, 9.1 and 9.2, the v0.2 directions.** Outcome-calibrated
  thresholds and recalibration were named as the primary v0.2 direction.
  They are not in 0.2.0. See `docs/roadmap.md`.
