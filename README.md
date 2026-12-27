# Decision Governor

**Risk governance for AI outputs and actions: `ALLOW` / `SCALE` / `ABSTAIN`.**

[![CI](https://img.shields.io/badge/CI-passing-brightgreen)](../../actions)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue)](pyproject.toml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Release](https://img.shields.io/badge/v0.1.0-August%208%2C%202026-orange)](CHANGELOG.md)
[![Typed](https://img.shields.io/badge/typing-mypy%20strict%20(core%2C%20risk)-informational)](pyproject.toml)

Decision Governor stands between an AI system's outputs and their consequences. Every output — or proposed **action** — passes through gates that return one of three verdicts, decided by a tail-risk policy over costs *you* define in your domain's own units, with every governance decision logged in an auditable, independently re-verifiable record.

```
ALLOW    execute as proposed
SCALE    execute in constrained form — human review, reduced limits, soft-delete
ABSTAIN  decline, with reasons
```

**The design invariant everything else serves:** the core is deterministic and reproducible. Learned models (embeddings, NLI, LLM judges) participate only in roles that can *tighten* a verdict — never loosen one. A hallucination inside the Governor can cost a false abstention; it can never authorize a bad execution.

> **Status:** pre-release. Public contracts are frozen and the engine, risk interface, and check library are built and property-tested; **v0.1.0 ships August 8, 2026** on PyPI with a technical report and DOI. This repository develops against pre-registered build cards with acceptance gates — the dated execution records are in [`docs/`](docs/).

---

## Install for testing

To try the pre-release code from this repository, create an isolated environment
and install the checkout in editable mode:

```bash
python -m venv .venv
source .venv/Scripts/activate  # Git Bash on Windows
python -m pip install --upgrade pip
python -m pip install -e .
```

Run the test suite to verify the checkout:

```bash
python -m pytest -q
```

Production installation remains available with the v0.1.0 PyPI release on
August 8, 2026.

## How a decision happens

```mermaid
flowchart LR
    A[AI output<br/>or proposed action] --> G{{Gate}}
    G --> C1[Deterministic checks<br/>PII · schema · allowlists · fairness screens]
    G --> C2[Learned checks<br/>claims-support NLI · style drift]
    C1 --> P[CVaR policy<br/>costs in YOUR units<br/>gate-level joint tail]
    C2 -->|tighten only| P
    P --> V{Verdict}
    V -->|ALLOW| X[Execute]
    V -->|SCALE| R[Constrained path<br/>e.g. human review]
    V -->|ABSTAIN| N[Declined + reasons]
    X & R & N --> L[(Decision record<br/>replayable · hashed · exportable)]
```

Only deterministic evidence can support `ALLOW`. With no deterministic checks in a gate, the best reachable verdict is `SCALE` — models alone cannot authorize. This is enforced *structurally* in the composition operator (and verified by ~200-example property tests), not offered as configuration.

## Quickstart

Runs verbatim on the base install: **no API keys, no LLM-provider SDKs, CPU-only.**
### Part 1 — deterministic governance
```python
from decision_governor import Governor, gate
from decision_governor.checks import PIILeak
from decision_governor.risk import CostStructure, CVaRPolicy

costs = CostStructure(
    pii_exposure=200.0,       # a customer identifier reaching a reader
    abstention=2.0,           # refusing is never free
)
gov = Governor(
    policy=CVaRPolicy(
        alpha=0.05,
        costs=costs,
        # Every check names the cost it puts at risk: no silent defaults.
        cost_map={"pii_leak": "pii_exposure"},
    ),
    log="decisions.db",
)
gov.register(PIILeak())      # a Governor starts empty; checks are explicit

class DemoLLM:               # stand-in, so this block runs as written
    def complete(self, prompt: str) -> str:
        return "The contract runs for three years and renews annually."

@gate(gov, checks=["pii_leak"], scale_path="human_review")
def summarize(llm, source_document: str) -> str:
    return llm.complete(f"Summarize: {source_document}")

result = summarize(DemoLLM(), source_document="Your source text here.")
if result.decision.allowed:
    print(result.output)
else:
    print(result.reasons)   # every escalation is traceable to its evidence
```

Swap `DemoLLM` for your own client and the gate is unchanged — it governs the output, not the caller.

### Part 2 — model-backed claim verification

`claims_supported` tests every sentence of the output against *your* supplied fact source, using pinned models whose hashes are checked at load. A sentence is tested whoever or whatever it is about. The only sentences it exempts are those on an exact, closed list of complete phrases: greetings such as "Hello," and "Dear Hiring Manager,", thanks, sign-offs, and the one question "Is there anything else I can help with?". A sentence is exempt only when the whole sentence is one of those phrases; no pattern decides that a sentence is harmless. Sentences it cannot put to a model as a statement are *unclassified*: a bare heading, a greeting or sign-off with a name attached, and every question that is not on the list. They are quoted in the evidence and make the result `partial`, so the gate cannot `ALLOW`. A request, an offer or a wish addressed to the reader ("Please send the form back.", "Feel free to call.", "I hope the move goes well.") is unclassified too: it states nothing the fact source could confirm, so it is not tested, and it is not exempt either. When such a sentence also states something ("Please send the form to our office, which opens at nine.") it is tested, and so is anything the rule is not sure of. A tested sentence has one of three outcomes. *Supported* counts for nothing. *Contradicted* is a violation, scored at the model's probability. *Not found* (the source neither supports nor contradicts it) adds no violation score and makes the result `partial`: the gate sends the text to a person, `SCALE` at least, and never allows it (Registry Amendment 6). `ClaimsSupported(not_found="abstain")` keeps the earlier behaviour, in which a not found sentence was scored at 0.6 of its probability and requests, offers and wishes were tested. It is **not** in the base install:

```console
$ pip install "decision-governor[llm]"
```

Continuing from the quickstart above (the `DemoLLM` stand-in is reused):

```python
from decision_governor import Governor, gate
from decision_governor.checks import ClaimsSupported, PIILeak
from decision_governor.risk import CostStructure, CVaRPolicy

gov = Governor(
    policy=CVaRPolicy(
        alpha=0.05,
        costs=CostStructure(
            unsupported_claim=50.0,   # a fabricated fact reaching a reader
            pii_exposure=200.0,
            abstention=2.0,
        ),
        cost_map={"claims_supported": "unsupported_claim",
                  "pii_leak": "pii_exposure"},
    ),
    log="decisions.db",
)
for check in (PIILeak(), ClaimsSupported()):
    gov.register(check)

# `facts` receives the wrapped call's KEYWORD arguments and returns the
# fact source to check the output against. The fact-source argument must
# therefore be passed by keyword — as `source_document=` is below.
@gate(gov, checks=["claims_supported", "pii_leak"],
      facts=lambda kwargs: kwargs["source_document"])
def summarize(llm, source_document: str) -> str:
    return llm.complete(f"Summarize: {source_document}")

result = summarize(DemoLLM(), source_document="The contract runs for three years.")
print(result.decision.value)   # scale
print(result.reasons)          # claims_supported -> partial: 'The contract runs for three years and renews annually.' -> NEUTRAL 1.00 ...
```

This example returns `SCALE` (model answers recorded with the pinned models on 2026-12-26). The summary says the contract "renews annually", which the source does not say. The sentence is tested whole against the source and the model answers *neutral* (not supported, not contradicted) with probability 0.996. That is *not found*: the gate cannot confirm the summary, so it goes to a person. It is not allowed and it is not stopped. Change the summary to "The contract lasts three years." and the same gate returns `ALLOW`: that sentence is entailed by the source. With `ClaimsSupported(not_found="abstain")` the first summary returns `ABSTAIN`, as it did before Registry Amendment 6.

What this check does and does not do:

- One sentence is one test. A sentence holding two facts is tested whole; here the true half ("runs for three years") did not rescue the unsupported half.
- The evidence holds one line counting the sentences: supported, contradicted, not found, non-factual and unclassified. It is stored in the decision record with the rest of the evidence.
- A false statement inside a plain request or wish, with no sign of a statement in it, is not put to the model. The text goes to a person; it is not stopped.
- Claims are checked against the fact source only. `claims_supported` never consults the open world, and never authorizes: as a learned check it can tighten a verdict, never relax one.
- The evidence quotes each tested sentence, the facts it was compared with, and each unclassified sentence, and evidence is stored in the decision log. Before anything is quoted, whatever the `pii_leak` patterns and your custom terms match is masked; nothing else is. The whole output and the whole fact source are matched before they are cut into sentences, so a term that lies across a sentence break is masked in both halves. The models are given the original text.
- An answer from the NLI model that is not a known label with a probability from 0 to 1 (NaN, for example) is not used: that sentence is unclassified.
- A sentence too long for a model (with its facts, more than the NLI model's 512 tokens, or more than the 256 tokens the embedding model reads) is not tested and is reported as unclassified.

## Why this exists

Most guardrails return a score and leave the decision to you. Decision Governor **makes the decision**, the way an insurer would:

| Piece | What it does | Why it's built this way |
|---|---|---|
| **Cost structures** | You price each error class — and abstention — in your units | A score of 0.7 is a mood; 0.7 × $100 exposure is a decision input. Refusal must cost something, or the safe strategy is refusing everything |
| **CVaR policy** | Prices the *worst-α tail* of every action, not the average | Averages hide rare catastrophes — which is exactly where AI harm lives. Same measure banking regulators require (expected shortfall) |
| **Gate-level joint pricing** | Prices all checks *together* (exact 2ᵏ enumeration ≤12 checks; conservative comonotonic bound beyond) | Two individually-tolerable risks can be jointly intolerable. Risks can't hide by being individually small |
| **Bühlmann–Straub credibility** | Failure rates learned from history, shrunk toward the collective by evidence weight — factors (Z, n, k) always exposed | Zero failures in two trials is not a zero failure rate. Shrinkage strength is *derived from the data's variance*, not hand-picked — and the feed is tighten-biased: history may make the Governor stricter, never laxer |
| **The decision record** | Every verdict logged with scores, costs, credibility factors, model pins, context digest | So that the next row is possible → |
| **`governor audit verify`** | A stranger recomputes the verdicts from the exported bundle alone, and is told when that was not possible: the result is `PASS`, `INCOMPLETE` or `FAIL` | Auditability as a *property*, not an adjective |

## The audit round-trip

```console
$ governor audit export --db decisions.db -o q3_bundle
bundle written to q3_bundle (schema 1.2)
$ governor audit verify q3_bundle
1847 records · 1847 deterministic verdicts recomputed · 0 mismatches
pins: pii_leak, protected_attribute_leak
config digest matches
hashes are not signatures: they show the files are unchanged since they were sealed, not who sealed them
PASS
```

The bundle is self-contained: records, schema, model pins, policy config, and a hash manifest whose own recipe is printed inside it. Verification re-derives verdicts from the recorded parameters with independent code (a verifier that imports the engine would share the engine's bugs). Flip one stored decision and verification fails, naming the record.

**Three outcomes, and three exit codes.** `PASS` (exit 0) means every verdict in the bundle was recomputed and matched. `FAIL` (exit 1) means a problem or a mismatch. `INCOMPLETE` (exit 3) means nothing wrong was found but at least one verdict was not fully recomputed, or the bundle holds no records, or the index of a multi-bundle export lists no bundles; the last line gives the count and the reason. A verdict cannot be fully recomputed when the costs were redacted from the bundle or the policy is a class of your own. For those, verify still checks what the stored fields allow: the verdict may not be more permissive than the stored per-check decisions and the assessment rule allow, and `decided_by` must be consistent with them. A record with a missing or malformed field, including a policy parameter the recompute needs, is a `FAIL` that names the field, not a traceback. When two verdict costs are within 1e-9 of each other, relatively, the stricter verdict is the right one (Registry Amendment 5): a schema 1.2 record must hold it, and for schema 1.0 and 1.1 records, written by engines that compared exactly, either tied verdict is accepted and the report says how many records that applied to.

**What a bundle proves.** The hashes are plain SHA-256 digests stored in the bundle, not signatures. Anyone who can edit a bundle can re-seal it. So the hashes show that the files were not changed by accident or in part, and nothing about who wrote them. What a re-sealed bundle still has to survive is the recompute, and that is as strong as the bundle is complete. On a `PASS` bundle, a changed verdict, score or assessment is caught unless the other stored fields are changed to agree with it. On an `INCOMPLETE` bundle, two changes are *not* detected as tampering: a verdict loosened where only the aggregate made it strict, and per-check decisions rewritten to match a loosened verdict. If you need to know who produced a bundle, sign it or keep its `bundle_sha256` somewhere the producer cannot write.

**Redacted exports.** `governor audit export --redact-costs` writes a bundle with no cost values in any file. In the exported copy of each record it removes the cost values (the names stay, set to null), every number worked out from a cost (`error_cost`, `cost_abstain`, `cost_scale`, `cvar_allow`, `cvar_gate`, `gate_cvar` and the whole gate block), the aggregate reason, and any other risk field that is not on a short reviewed list, which includes everything a custom policy adds. Evidence lines, a scale path and outcome notes are kept unless their text prints one of those numbers, exactly or rounded, whatever characters touch it (`USD6543.5` and `6543.5USD` both print 6543.5); such a line is replaced by a marker, so a line that happens to contain the same number as a price is lost too. A price written with a decimal comma is recognised (`6543,5`, `6.543,5`, `6 543,5`); `6,543` is read both as 6543 and as 6.543. Scores, confidences, assessments, per-check decisions, the verdict and `decided_by` stay, so verify can still check the floor, and the result is `INCOMPLETE`. The log itself is never changed. Two limits: a score beside its verdict still hints at the range a cost lies in (a check allowed at 0.001 and held at 0.002 brackets the threshold), and check descriptions and other free text you supply are searched only for the numbers the record itself held. Redacted exports made by v0.1.0 still contain the costs in every record; export them again.

**Export does not overwrite.** `governor audit export` refuses a folder that is not empty. With `--replace` it replaces an earlier export: the new one is built beside it, read back, and only then swapped in, and files the tool did not write are never deleted (their presence is a refusal). A log that spans record schema versions exports as one bundle per version with one index, `bundles.json`; verify fails if a listed bundle is missing or a bundle is there that the index does not list.

## It governs decisions, not documents

v0.1 ships check libraries for **text, structured, and HTML outputs** — but the engine gates *anything*. The bundled [`examples/agent_tool_gate.py`](examples/agent_tool_gate.py) governs **agent tool calls**: an email to an allowlisted domain sails through; a mid-size refund `SCALE`s to manager approval; an instruction that arrived *inside retrieved content* pointing at an off-list address is `ABSTAIN`ed — a structural prompt-injection defense based on provenance, not content matching; an irreversible deletion `SCALE`s to soft-delete. Four proposals, four fates, all replayable from the audit bundle.

Bring your own domain through two small protocols: a `Check` is about 15 lines, and a custom `Embedder` opens non-text modalities.

**What the shipped checks promise about content they did not read.** Every check result says what the check did with the output: `assessed`, `partial`, `not_assessed` or `not_applicable`. `ALLOW` needs at least one deterministic check that assessed the output, and no check in the gate that did not. A shipped check counts as having assessed only a plain string, or structured data (dicts, lists, tuples, sets) it walked completely, up to 50,000 items; past that the result is `partial`. Images, raw bytes, unknown objects and anything declaring a non-text modality are `not_assessed`. An object with a `.text` attribute is `partial`, because its other fields were not read: if you hold a response object, pass its text to the gate. The HTML checks assess a page only when every tag, attribute and inline style in it is on the short list they understand; anything else is `partial`. `output_domain` evaluates a small JSON-schema subset (`required`, and `type` per property); a schema that uses any other keyword or type name gives `partial` and names what was not evaluated. In all these cases the least strict verdict is `SCALE`.

Three shipped checks are narrower than that, and say so in their results:

- `contrast_arithmetic` and `label_association` find problems but cannot certify a page. They read markup statically and do not build a browser's tree, apply the cascade or compute an accessible name. A violation they find is reported. A result with nothing found is always `partial`, so a gate that holds either check returns `SCALE` at best. `alt_text_presence` is not affected and can support `ALLOW`.
- The optional LLM judge returns `not_assessed` whenever it gave no usable answer (an outage, a timeout, a malformed reply), and `partial` for any output that is not a plain string, because it was shown only the formatted form of the object. A verdict object that is already in the prompt (in the template, a context value or the output) is not read as the judge's answer when the reply repeats it, whatever the key order or spacing; a reworded copy is not detected. If your template shows a literal example verdict, the check warns when it is created: a reply that copies the example exactly counts as `not_assessed`.
- A policy's answer is converted to a `Decision` before any rule reads it. The strings `"allow"`, `"scale"` and `"abstain"` are accepted; anything else raises `InvalidPolicy`.

**What text is stored, and what is masked.** A decision record holds text that checks, policies and callers wrote. The engine masks it in one place, for built-in and custom checks alike, before the verdict, its reasons, the log or an export holds it. Masked: every check's evidence, the aggregate reason, the stored copy of the scale path, every string and key a check's `describe()` returns (except its `name` and `class`), every string value a policy writes into `context["risk"]`, and the detail given to `report_outcome`. What is masked is whatever the `pii_leak` patterns match and every custom term the gate knows: `context["custom_terms"]`, the custom terms of a registered `PIILeak`, and the `mask_terms` of `claims_supported` and of the LLM judge. A term is found whatever its letter case and across line breaks, by masking and by `PIILeak` alike, and `custom_terms` given as one string is one term. A masked email shows nothing after the `@`; a custom term of up to four characters shows nothing at all, and neither does anything else of one or two characters; everything else shows its last two characters. Evidence that is not a list of strings, or that cannot be masked, is not stored: the check is recorded as `not_assessed` and the gate is `SCALE` at least.

Not masked, because they are identifiers that must stay exact: check names, the gate name, the deployment name, the policy's class name and cost names. Do not build any of them from caller or output text. Also not covered: personal data that no pattern and no term matches; text a custom check cut before returning it (half an address is not recognised as an address); the `custom_terms` of an evaluation's context when its outcome is reported later; and custom terms in records written before this rule. An export masks every record again with the patterns, on the exported copy only, so recognised personal data in an older record is not exported; the log itself still holds it, because export never changes the log.
- One helper does not follow the rule: the keyword guard inside the adversarial example gate (`decision_governor/adversarial/example.py`) reads `str(output)` and reports `assessed`. It is only ever given strings from the bundled corpus.

This promise covers the shipped checks. A custom check vouches for itself: `assessment` defaults to `assessed`, so a check you write that returns a clean result without inspecting its input still supports `ALLOW`. Return `self.skip(reason)`, or set `assessment="not_assessed"`, whenever your check did not look. A check that raises, or that returns something other than a `CheckResult`, does not end the evaluation and does not pass: it is recorded as score 0, confidence 0, `not_assessed`, with the exception type (or the returned type) and never the message, so the gate returns `SCALE` at least and a stricter result from another check still wins. A `RuntimeWarning` names the check and the type. Three things still propagate: `KeyboardInterrupt` and `SystemExit`; a pinned model file that does not match its hash (`PinVerificationError`), which is an integrity failure and not an outage; and errors that do not come from a check, such as a policy with no cost for a check or a failed log write. With `@gate`, the wrapped function has already run by the time a check fails, so read the decision before using the output. One gap is open: a check that hangs is not covered, because the library has no timeout.

**What a check's confidence does.** Risk is the score alone. The confidence is never multiplied into it, so a less certain result is never judged safer. The policy declares a minimum confidence (`min_confidence`, 0.8 by default, set on `ThresholdPolicy` or `CVaRPolicy`); when any check in the gate, deterministic or learned, reports less, `ALLOW` becomes `SCALE`, and the record names the check, its confidence and the minimum. The probabilities the checks report are not calibrated: 0.8 is a policy choice, not a measured optimum, and `docs/registry-amendment-4.md` says how it was chosen. For `style_drift`, whose confidence is the number of writing samples divided by the five it asks for, this means at least four samples before a gate holding it can return `ALLOW`. `claims_supported` reports the lowest probability the NLI model gave across the sentences it tested. An LLM judge that gave no usable answer reports score 0 and `not_assessed`, so its gate returns `SCALE` at least; before version 0.2.0 some policies returned `ABSTAIN` there. The judge's stored prompt and reply are masked like other evidence.

## What's in the box

This list describes the v0.1.0 release. The code in this repository is the 0.2.0 development line (`0.2.0.dev0`), which adds the assessment states described above; see [CHANGELOG.md](CHANGELOG.md).

**Checks:** safety (`claims_supported` via pinned NLI entailment with evidence spans · `pii_leak` with masked evidence · `output_domain` · `style_drift` calibrated to *your* writing baseline), fairness (`protected_attribute_leak` · a cohort-level `verdict_disparity` monitor), compliance (checklist runner + a machine-readable **NIST AI RMF profile**, honest `not_covered` rows included). **Adversarial toolkit:** prompt-injection corpus · perturbation/shift harness · Clayton-copula cascade stress-testing the independence assumption · the *confident-but-wrong* statistic, wired for CI (`--fail-on "cbw>0.02"`). **Instrumentation:** the decision log, outcome callbacks, audit export/verify, monitoring hooks, and experimental IBNR / Kaplan–Meier estimators for late-arriving outcomes. **Integrations:** FastAPI middleware · optional LLM-judge extra (temperature-0, pinned model strings enforced, tighten-only hardcoded) · static WCAG checks for generated HTML (alt text, contrast, labels), of which the contrast and label checks find problems and cannot certify a page.

## Design principles, stated plainly

1. **Tighten-only.** A learned component can be the reason an action was constrained, never the reason one was authorized.
2. **No number without its evidence.** Every credibility estimate ships its Z, n, k; every verdict its full decomposition.
3. **Docs equal code.** The worked examples in the documentation *are* test fixtures — the published arithmetic and the implementation are asserted equal in CI.
4. **Safety properties live in code, not configuration.** The composition invariants are structural and property-tested; there is no flag that relaxes them.
5. **Declared boundaries.** Independence assumptions, heuristic claim detection, text-first checks — limitations are stated with their reopening conditions, not discovered by users. The admitted gaps are what make the claimed coverage believable.

## Roadmap

Ruin-theory governance budgets (Cramér–Lundberg surplus tracking — interface stubbed in `risk/ruin.py`) · outcome-calibrated thresholds · learned outcome-risk models (monotone, SHAP-evidenced, tighten-only like everything learned) · multi-step agent *session* governance · additional modalities via the Embedder seam. Each entry carries a reopening condition in [docs/roadmap](docs/) — parked with reasons, not forgotten.

## Citing

A Zenodo DOI is minted with the v0.1.0 release; see [`CITATION.cff`](CITATION.cff). The accompanying technical report (design, the actuarial program, adversarial evaluation, and a production case study) publishes August 8, 2026.

## Contributing

Issues and PRs welcome — read [`.github/skills/decision-governor-contracts/`](.github/skills/) first: this project develops against frozen public contracts and pre-registered build cards, and proposed scope changes follow a written amendment process. The dated gate records in [`docs/`](docs/) show how that works in practice.

## License

Apache-2.0 (LICENSE.md) — with an express patent grant, because a governance tool's users deserve to know exactly what they're licensed to.
