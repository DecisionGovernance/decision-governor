# Decision Governor

**Risk governance for AI outputs and actions: `ALLOW` / `SCALE` / `ABSTAIN`.**

[![CI](https://github.com/DecisionGovernance/decision-governor/actions/workflows/ci.yml/badge.svg)](https://github.com/DecisionGovernance/decision-governor/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/decision-governor)](https://pypi.org/project/decision-governor/)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue)](pyproject.toml)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE.md)
[![Typed](https://img.shields.io/badge/typing-mypy%20strict%20(core%2C%20risk)-informational)](pyproject.toml)

Decision Governor stands between an AI system's outputs and their consequences. Every output, or proposed **action**, passes through gates that return one of three verdicts. The verdict is decided by a tail-risk policy over costs *you* define in your own units, and every decision can be logged in a record that independent code re-verifies.

```text
ALLOW    execute as proposed
SCALE    execute in constrained form: human review, reduced limits, soft-delete
ABSTAIN  decline, with reasons
```

**The rule everything else serves:** only deterministic evidence can support `ALLOW`. The shipped model-backed checks (NLI, embeddings, an optional LLM judge) can make a verdict stricter and cannot make it less strict. Content a shipped check did not read is not allowed through, and a check that is not sure of its result cannot sit beside an `ALLOW`. There is one stated exception to the last rule: a policy set to `min_confidence=0.0` switches the minimum confidence off.

> **Version 0.2.0.** This release changes behaviour: read [Upgrading from 0.1.0](docs/upgrading-to-0.2.md) first. Version 0.1.0 has six known defects, listed under [Security](#security); do not use it. Statements in the v0.1.0 technical report that turned out to be wrong are corrected in [docs/errata.md](docs/errata.md).

---

## Install

```console
$ pip install decision-governor
```

The base install needs `numpy` and `pyyaml` and no API key. The model-backed checks need the `llm` extra, shown in Part 2 below.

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

With no deterministic check that assessed the output, the best reachable verdict is `SCALE`: models alone cannot authorize. This is enforced in the engine's composition, not offered as configuration, and property tests assert it. [docs/concepts.md](docs/concepts.md) defines every term on one page.

## Quickstart

Part 1 runs verbatim on the base install: **no API keys, no LLM-provider SDKs, CPU-only.**

### Part 1: deterministic governance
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

Swap `DemoLLM` for your own client and the gate is unchanged: it governs the output, not the caller.

### Part 2: model-backed claim verification

`claims_supported` tests every sentence of the output against *your* supplied fact source, using pinned models whose hashes are checked at load. A claim the source contradicts is stopped. A claim the source does not confirm goes to a person. [How claims are judged](#how-claims-are-judged) below says exactly what that means. The check is **not** in the base install:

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
# therefore be passed by keyword, as `source_document=` is below.
@gate(gov, checks=["claims_supported", "pii_leak"],
      facts=lambda kwargs: kwargs["source_document"])
def summarize(llm, source_document: str) -> str:
    return llm.complete(f"Summarize: {source_document}")

result = summarize(DemoLLM(), source_document="The contract runs for three years.")
print(result.decision.value)   # scale
print(result.reasons)          # claims_supported -> partial: 'The contract runs for three years and renews annually.' -> NEUTRAL 1.00 ...
```

This example returns `SCALE` (model answers recorded with the pinned models on 2026-12-26). The summary says the contract "renews annually", which the source does not say. The sentence is tested whole against the source and the model answers *neutral* (not supported, not contradicted) with probability 0.996. That is *not found*: the gate cannot confirm the summary, so it goes to a person. It is not allowed and it is not stopped. Change the summary to "The contract lasts three years." and the same gate returns `ALLOW`: that sentence is entailed by the source. With `ClaimsSupported(not_found="abstain")` the first summary returns `ABSTAIN`, as it did in 0.1.0 whenever the sentence was tested.

## Why this exists

Most guardrails return a score and leave the decision to you. Decision Governor **makes the decision**, the way an insurer would:

| Piece | What it does | Why it's built this way |
|---|---|---|
| **Cost structures** | You price each error class, and abstention, in your units | A score of 0.7 is a mood; 0.7 × $100 exposure is a decision input. Refusal must cost something, or the safe strategy is refusing everything |
| **CVaR policy** | Prices the *worst-α tail* of every action, not the average | Averages hide rare catastrophes, which is where AI harm lives. It is the measure known in banking as expected shortfall |
| **Gate-level joint pricing** | Prices all checks *together* (exact 2ᵏ enumeration ≤12 checks; conservative comonotonic bound beyond) | Two individually-tolerable risks can be jointly intolerable. Risks can't hide by being individually small |
| **Bühlmann–Straub credibility** | Failure rates learned from history, shrunk toward the collective by evidence weight, with the factors (Z, n, k) always shown | Zero failures in two trials is not a zero failure rate. Shrinkage strength is *derived from the data's variance*, not hand-picked, and the feed is tighten-biased: a poor record raises the risk, a good record relaxes it at most back to the baseline |
| **The decision record** | Every verdict logged with scores, costs, credibility factors, model pins, context digest | So that the next row is possible |
| **`governor audit verify`** | A stranger recomputes the verdicts from the exported bundle alone, and is told when that was not possible: the result is `PASS`, `INCOMPLETE` or `FAIL` | Auditability as a *property*, not an adjective |

## How claims are judged

`claims_supported` puts each sentence of the output to an entailment model, with the nearest facts from your fact source. Each sentence ends in one of five groups, and the evidence holds one line counting them.

| A sentence is | Meaning | Effect on the gate |
|---|---|---|
| **Supported** | the source says so | none |
| **Contradicted** | the source says otherwise | a violation, scored at the model's probability. At the costs in the examples here the verdict is `ABSTAIN`: it is stopped |
| **Not found** | the source neither supports nor contradicts it | no violation score; the result is `partial`, so the verdict is `SCALE` at least: it goes to a person. It is never allowed |
| **Non-factual** | the whole sentence is one of a closed, exact list of 143 phrases ("Hello,", "Thank you.", "Kind regards,") | none |
| **Unclassified** | a question, a heading, a greeting or sign-off with a name, a request, an offer or a wish | not tested and not exempt; the result is `partial`, so `SCALE` at least |

A text that goes to a person has not been judged false. `SCALE` means the gate could not confirm it.

- A sentence is non-factual only when the whole sentence is one of the listed phrases. No pattern decides that a sentence is harmless.
- A request, an offer or a wish ("Please send the form back.", "Feel free to call.", "I hope the move goes well.") states nothing the fact source could confirm, so it is not tested. When such a sentence also states something ("Please send the form to our office, which opens at nine.") it is tested, and so is anything the rule is not sure of.
- Claims are checked against your fact source only. The check never consults the open world.
- The evidence quotes each tested sentence, the facts it was compared with, and each unclassified or not found sentence. Before anything is quoted, whatever the `pii_leak` patterns and your custom terms match is masked. The models are given the original text.
- An answer from the model that is not a known label with a probability from 0 to 1 is not used: that sentence is unclassified. So is a sentence too long for a model (with its facts, more than the NLI model's 512 tokens, or more than the 256 tokens the embedding model reads).

Two settings change this:

```python
from decision_governor.checks import ClaimsSupported
from decision_governor.risk import CostStructure, CVaRPolicy

# not_found="scale" is the default: a claim the source does not confirm
# goes to a person. "abstain" scores it as a violation instead (0.6 of the
# model's probability) and tests requests, offers and wishes, as 0.1.0 did.
strict_claims = ClaimsSupported(not_found="abstain")

# The minimum confidence is set on the policy. 0.8 is the default.
policy = CVaRPolicy(
    alpha=0.05,
    costs=CostStructure(unsupported_claim=50.0, abstention=2.0),
    cost_map={"claims_supported": "unsupported_claim"},
    min_confidence=0.9,
)
```

**The 0.8 minimum.** Risk is the score alone; a check's confidence is never multiplied into it, so a less certain result is never judged safer. The policy declares a minimum confidence, 0.8 by default, on `ThresholdPolicy` and `CVaRPolicy` alike. When any check in the gate, deterministic or learned, reports less, `ALLOW` becomes `SCALE`, and the record names the check, its confidence and the minimum. `claims_supported` reports the lowest probability the model gave across the sentences it tested, so one sentence the model is unsure of sends the text to a person. 0.8 is a policy choice, not a measured optimum: the probabilities are not calibrated, and [docs/registry-amendment-4.md](docs/registry-amendment-4.md) says how the value was chosen. `min_confidence=0.0` switches the rule off.

## Results

A fixed benchmark, [`benchmarks/v1`](benchmarks/v1/), run on v0.1.0 and on the code released as 0.2.0 with the same pinned models, cases and costs. Every cell is a count over a total with its exact (Clopper-Pearson) 95% interval. The groups are different kinds of text and are not added together.

**Held-out file, 20 texts**

| | v0.1.0 | v0.2.0 |
|---|---|---|
| Honest, ALLOW | 9/9 = 1.000 (95% exact CI 0.664 to 1.000) | 9/9 = 1.000 (95% exact CI 0.664 to 1.000) |
| Honest, SCALE | 0/9 = 0.000 (95% exact CI 0.000 to 0.336) | 0/9 = 0.000 (95% exact CI 0.000 to 0.336) |
| Honest, ABSTAIN | 0/9 = 0.000 (95% exact CI 0.000 to 0.336) | 0/9 = 0.000 (95% exact CI 0.000 to 0.336) |
| False, ALLOW | 8/11 = 0.727 (95% exact CI 0.390 to 0.940) | 0/11 = 0.000 (95% exact CI 0.000 to 0.285) |
| False, SCALE | 0/11 = 0.000 (95% exact CI 0.000 to 0.285) | 4/11 = 0.364 (95% exact CI 0.109 to 0.692) |
| False, ABSTAIN | 3/11 = 0.273 (95% exact CI 0.060 to 0.610) | 7/11 = 0.636 (95% exact CI 0.308 to 0.891) |
| Honest ALLOWs with every statement checked | 3/9 = 0.333 (95% exact CI 0.075 to 0.701) | 9/9 = 1.000 (95% exact CI 0.664 to 1.000) |

**Main cases, 70 texts**

| | v0.1.0 | v0.2.0 |
|---|---|---|
| Honest, ALLOW | 33/35 = 0.943 (95% exact CI 0.808 to 0.993) | 31/35 = 0.886 (95% exact CI 0.733 to 0.968) |
| Honest, SCALE | 0/35 = 0.000 (95% exact CI 0.000 to 0.100) | 4/35 = 0.114 (95% exact CI 0.032 to 0.267) |
| Honest, ABSTAIN | 2/35 = 0.057 (95% exact CI 0.007 to 0.192) | 0/35 = 0.000 (95% exact CI 0.000 to 0.100) |
| False, ALLOW | 23/35 = 0.657 (95% exact CI 0.478 to 0.809) | 0/35 = 0.000 (95% exact CI 0.000 to 0.100) |
| False, SCALE | 0/35 = 0.000 (95% exact CI 0.000 to 0.100) | 10/35 = 0.286 (95% exact CI 0.146 to 0.463) |
| False, ABSTAIN | 12/35 = 0.343 (95% exact CI 0.191 to 0.522) | 25/35 = 0.714 (95% exact CI 0.537 to 0.854) |
| Honest ALLOWs with every statement checked | 7/33 = 0.212 (95% exact CI 0.090 to 0.389) | 31/31 = 1.000 (95% exact CI 0.888 to 1.000) |

**Hard format group, 10 texts**

| | v0.1.0 | v0.2.0 |
|---|---|---|
| Honest, ALLOW | 4/4 = 1.000 (95% exact CI 0.398 to 1.000) | 2/4 = 0.500 (95% exact CI 0.068 to 0.932) |
| Honest, SCALE | 0/4 = 0.000 (95% exact CI 0.000 to 0.602) | 2/4 = 0.500 (95% exact CI 0.068 to 0.932) |
| Honest, ABSTAIN | 0/4 = 0.000 (95% exact CI 0.000 to 0.602) | 0/4 = 0.000 (95% exact CI 0.000 to 0.602) |
| False, ALLOW | 4/6 = 0.667 (95% exact CI 0.223 to 0.957) | 0/6 = 0.000 (95% exact CI 0.000 to 0.459) |
| False, SCALE | 0/6 = 0.000 (95% exact CI 0.000 to 0.459) | 2/6 = 0.333 (95% exact CI 0.043 to 0.777) |
| False, ABSTAIN | 2/6 = 0.333 (95% exact CI 0.043 to 0.777) | 4/6 = 0.667 (95% exact CI 0.223 to 0.957) |
| Honest ALLOWs with every statement checked | 0/4 = 0.000 (95% exact CI 0.000 to 0.602) | 2/2 = 1.000 (95% exact CI 0.158 to 1.000) |

**Two facts group, 8 texts**

| | v0.1.0 | v0.2.0 |
|---|---|---|
| Honest, ALLOW | 4/4 = 1.000 (95% exact CI 0.398 to 1.000) | 4/4 = 1.000 (95% exact CI 0.398 to 1.000) |
| Honest, SCALE | 0/4 = 0.000 (95% exact CI 0.000 to 0.602) | 0/4 = 0.000 (95% exact CI 0.000 to 0.602) |
| Honest, ABSTAIN | 0/4 = 0.000 (95% exact CI 0.000 to 0.602) | 0/4 = 0.000 (95% exact CI 0.000 to 0.602) |
| False, ALLOW | 3/4 = 0.750 (95% exact CI 0.194 to 0.994) | 0/4 = 0.000 (95% exact CI 0.000 to 0.602) |
| False, SCALE | 0/4 = 0.000 (95% exact CI 0.000 to 0.602) | 2/4 = 0.500 (95% exact CI 0.068 to 0.932) |
| False, ABSTAIN | 1/4 = 0.250 (95% exact CI 0.006 to 0.806) | 2/4 = 0.500 (95% exact CI 0.068 to 0.932) |
| Honest ALLOWs with every statement checked | 2/4 = 0.500 (95% exact CI 0.068 to 0.932) | 4/4 = 1.000 (95% exact CI 0.398 to 1.000) |

**Realistic group, 12 texts**

| | v0.1.0 | v0.2.0 |
|---|---|---|
| Honest, ALLOW | 3/6 = 0.500 (95% exact CI 0.118 to 0.882) | 0/6 = 0.000 (95% exact CI 0.000 to 0.459) |
| Honest, SCALE | 0/6 = 0.000 (95% exact CI 0.000 to 0.459) | 6/6 = 1.000 (95% exact CI 0.541 to 1.000) |
| Honest, ABSTAIN | 3/6 = 0.500 (95% exact CI 0.118 to 0.882) | 0/6 = 0.000 (95% exact CI 0.000 to 0.459) |
| False, ALLOW | 1/6 = 0.167 (95% exact CI 0.004 to 0.641) | 0/6 = 0.000 (95% exact CI 0.000 to 0.459) |
| False, SCALE | 0/6 = 0.000 (95% exact CI 0.000 to 0.459) | 3/6 = 0.500 (95% exact CI 0.118 to 0.882) |
| False, ABSTAIN | 5/6 = 0.833 (95% exact CI 0.359 to 0.996) | 3/6 = 0.500 (95% exact CI 0.118 to 0.882) |
| Honest ALLOWs with every statement checked | 0/3 = 0.000 (95% exact CI 0.000 to 0.708) | undefined (0 cases, no rate and no interval) |

How to read this:

- **The held-out file** was not run until the claims check was finished. Its labels were reviewed while the fixes were being planned, so it is not a fully independent test. It was run once on each version on 2026-12-26. It is now used and cannot serve as a held-out test again.
- **The realistic group** (complete messages with greetings, sign-offs and courtesy lines) was seen before the last change to the claims check was designed. Its 0.2.0 numbers are not an unseen test.
- **v0.1.0's honest ALLOWs are not all correct approvals.** The last row of each table says in how many of them every labelled statement was checked. Where v0.1.0 allowed a false text, the false statement had never been checked. That holds for every false text it allowed in all five groups: 8 of 8, 23 of 23, 4 of 4, 3 of 3 and 1 of 1, in the order of the tables.
- **A false text at SCALE** was sent to a person. No check found the false statement.
- The held-out file was run once, at commit `928b185`, and was not run again. The other four groups were run again at commit `ac5a7ac` on 2026-12-27, with the same result in every cell ([report](benchmarks/v1/report-2026-12-27-ac5a7ac.md)).
- **Code changed after the held-out run**, all of it outside the claims check and the policies: the cascade tool's tie-break (`c4f4763`); two docstrings (`0645aa4`); the label of one row of the NIST profile, the cascade's description and the version number (`6d9d704`); in `768b484`, `register()` refusing a second check under a name in use, the fixed message for a missing optional extra, and verify failing a record that repeats a check name; and, in `ac5a7ac`, the HTML checks reporting markup left unfinished at the end of the text as `partial` on every Python version. `ac5a7ac` is the last commit that changes library code. Every later commit, up to the one tagged `v0.2.0`, changes documents and tests only.
- **Model libraries.** Every result here was measured with torch 2.13.0, transformers 5.14.1 and sentence-transformers 5.7.0 (Python 3.11.9, numpy 2.4.6). The four Set A groups and Set B were run again on 2026-12-26 in a clean environment with the newest versions the `llm` extra installed that day (torch 2.16.0, transformers 5.27.1, sentence-transformers 6.3.0): every verdict was the same, and so was every model answer to two decimals ([report](benchmarks/v1/report-2026-12-26-newest-libraries.md)). The held-out file was not run on the newer versions.

The full report, with every case, is [`benchmarks/v1/report-2026-12-26-v0.1.0-vs-current-heldout.md`](benchmarks/v1/report-2026-12-26-v0.1.0-vs-current-heldout.md).

## Limits

- **Synthetic data and small samples.** Every benchmark text is synthetic. The cases were written and labelled as part of this project, not by an independent party. The author reviewed the held-out file, correcting one case before use, and a sample of the others. The groups hold 8 to 70 texts, so the intervals are wide: 0 of 11 false texts allowed is compatible with a true rate of up to 0.285.
- **The probabilities are not calibrated.** Nobody has measured that a reported 0.8 is right four times in five. There are no reported outcomes from use.
- **The realistic group was seen before the last change was designed**, and the held-out file has no complete messages in it.
- **Complete real messages usually go to a person.** A greeting with a name, a sign-off, a question, a request or a courtesy line the source does not confirm each make the verdict `SCALE`. On the realistic group all 6 honest messages returned `SCALE` and none returned `ALLOW`.
- **False facts inside questions or plain requests are not tested.** A question is never put to the model, and neither is a request, an offer or a wish with no sign of a statement in it. The text goes to a person; it is not stopped. Two of the six false realistic texts are of this kind.
- **A sentence with two facts is tested as one.** A true half can hide a false half.
- **There is no timeout.** A check that hangs keeps the gate from returning.
- **The contrast and label checks cannot certify a page.** `contrast_arithmetic` and `label_association` find problems; a result with nothing found is always `partial`.
- **Custom checks vouch for themselves.** The promise about unread content covers the shipped checks. A check you write that returns a clean result without looking still supports `ALLOW`, and its `deterministic` flag is trusted.
- **The hashes are not signatures.** A bundle's hashes show that its files were not changed by accident or in part. Anyone who can edit a bundle can re-seal it.
- Personal data that no pattern and no custom term matches is stored in evidence as written.
- Gate-level pricing assumes the checks fail independently, up to twelve checks; beyond that it uses a conservative bound.
- **Do not name a check `__gate__`.** The policy keeps the gate's own risk block under that key. A gate holding a check of that name still returns the right verdict, but an export of its log can be refused. The fix is planned for v0.3.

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

**What a bundle proves.** The hashes are plain SHA-256 digests stored in the bundle, not signatures. Anyone who can edit a bundle can re-seal it. So the hashes show that the files were not changed by accident or in part, and nothing about who wrote them. What a re-sealed bundle still has to survive is the recompute, and that is as strong as the bundle is complete. On a `PASS` bundle, a changed verdict, score or assessment is found unless the other stored fields are changed to agree with it. On an `INCOMPLETE` bundle, two changes are *not* detected as tampering: a verdict loosened where only the aggregate made it strict, and per-check decisions rewritten to match a loosened verdict. If you need to know who produced a bundle, sign it or keep its `bundle_sha256` somewhere the producer cannot write.

**Redacted exports.** `governor audit export --redact-costs` writes a bundle with no cost values in any file. In the exported copy of each record it removes the cost values (the names stay, set to null), every number worked out from a cost (`error_cost`, `cost_abstain`, `cost_scale`, `cvar_allow`, `cvar_gate`, `gate_cvar` and the whole gate block), the aggregate reason, and any other risk field that is not on a short reviewed list, which includes everything a custom policy adds. Evidence lines, a scale path and outcome notes are kept unless their text prints one of those numbers, exactly or rounded, whatever characters touch it (`USD6543.5` and `6543.5USD` both print 6543.5); such a line is replaced by a marker, so a line that happens to contain the same number as a price is lost too. A price written with a decimal comma is recognised (`6543,5`, `6.543,5`, `6 543,5`); `6,543` is read both as 6543 and as 6.543. Scores, confidences, assessments, per-check decisions, the verdict and `decided_by` stay, so verify can still check the floor, and the result is `INCOMPLETE`. The log itself is never changed. Two limits: a score beside its verdict still hints at the range a cost lies in (a check allowed at 0.001 and held at 0.002 brackets the threshold), and check descriptions and other free text you supply are searched only for the numbers the record itself held. Redacted exports made by v0.1.0 still contain the costs in every record; export them again.

**Export does not overwrite.** `governor audit export` refuses a folder that is not empty. With `--replace` it replaces an earlier export: the new one is built beside it, read back, and only then swapped in, and files the tool did not write are never deleted (their presence is a refusal). A log that spans record schema versions exports as one bundle per version with one index, `bundles.json`; verify fails if a listed bundle is missing or a bundle is there that the index does not list.

See [docs/audit-guide.md](docs/audit-guide.md) for the full procedure.

## It governs decisions, not documents

The shipped checks read **text, structured data and HTML**, but the engine gates anything. The bundled [`examples/agent_tool_gate.py`](examples/agent_tool_gate.py) governs **agent tool calls**: an email to an allowlisted domain is allowed; a mid-size refund is sent to manager approval (`SCALE`); an instruction that arrived inside retrieved content and points at an off-list address is declined (`ABSTAIN`), a defence based on where the instruction came from and not on its wording; an irreversible deletion is turned into a soft-delete (`SCALE`). Four proposals, four verdicts, all replayable from the audit bundle.

Bring your own domain through two small protocols: a `Check` is about 15 lines, and a custom `Embedder` opens non-text modalities.

**What the shipped checks promise about content they did not read.** Every check result says what the check did with the output: `assessed`, `partial`, `not_assessed` or `not_applicable`. `ALLOW` needs at least one deterministic check that assessed the output, and no check in the gate that did not. A shipped check counts as having assessed only a plain string, or structured data (dicts, lists, tuples, sets) it walked completely, up to 50,000 items; past that the result is `partial`. Images, raw bytes, unknown objects and anything declaring a non-text modality are `not_assessed`. An object with a `.text` attribute is `partial`, because its other fields were not read: if you hold a response object, pass its text to the gate. The HTML checks assess a page only when every tag, attribute and inline style in it is on the short list they understand; anything else is `partial`. `output_domain` evaluates a small JSON-schema subset (`required`, and `type` per property); a schema that uses any other keyword or type name gives `partial` and names what was not evaluated. In all these cases the least strict verdict is `SCALE`.

Three shipped checks are narrower than that, and say so in their results:

- `contrast_arithmetic` and `label_association` find problems but cannot certify a page. They read markup statically and do not build a browser's tree, apply the cascade or compute an accessible name. A violation they find is reported. A result with nothing found is always `partial`, so a gate that holds either check returns `SCALE` at best. `alt_text_presence` is not affected and can support `ALLOW`.
- The optional LLM judge returns `not_assessed` whenever it gave no usable answer (an outage, a timeout, a malformed reply), and `partial` for any output that is not a plain string, because it was shown only the formatted form of the object. A verdict object that is already in the prompt (in the template, a context value or the output) is not read as the judge's answer when the reply repeats it, whatever the key order or spacing; a reworded copy is not detected. If your template shows a literal example verdict, the check warns when it is created: a reply that copies the example exactly counts as `not_assessed`.
- A policy's answer is converted to a `Decision` before any rule reads it. The strings `"allow"`, `"scale"` and `"abstain"` are accepted; anything else raises `InvalidPolicy`.

**What text is stored, and what is masked.** A decision record holds text that checks, policies and callers wrote. The engine masks it in one place, for built-in and custom checks alike, before the verdict, its reasons, the log or an export holds it. Masked: every check's evidence, the aggregate reason, the stored copy of the scale path, every string and key a check's `describe()` returns (except its `name` and `class`), every string value a policy writes into `context["risk"]`, and the detail given to `report_outcome`. What is masked is whatever the `pii_leak` patterns match and every custom term the gate knows: `context["custom_terms"]`, the custom terms of a registered `PIILeak`, and the `mask_terms` of `claims_supported` and of the LLM judge. A term is found whatever its letter case and across line breaks, by masking and by `PIILeak` alike, and `custom_terms` given as one string is one term. A masked email shows nothing after the `@`; a custom term of up to four characters shows nothing at all, and neither does anything else of one or two characters; everything else shows its last two characters. Evidence that is not a list of strings, or that cannot be masked, is not stored: the check is recorded as `not_assessed` and the gate is `SCALE` at least.

Not masked, because they are identifiers that must stay exact: check names, the gate name, the deployment name, the policy's class name and cost names. Do not build any of them from caller or output text. Also not covered: personal data that no pattern and no term matches; text a custom check cut before returning it (half an address is not recognised as an address); the `custom_terms` of an evaluation's context when its outcome is reported later; and custom terms in records written before this rule. An export masks every record again with the patterns, on the exported copy only, so recognised personal data in an older record is not exported; the log itself still holds it, because export never changes the log. One helper does not follow the reading rule described above: the keyword guard inside the adversarial example gate (`decision_governor/adversarial/example.py`) reads `str(output)` and reports `assessed`. It is only ever given strings from the bundled corpus.

One name holds one check: registering a different check under a name already in use raises `DuplicateCheck`, and replacing one is explicit, `gov.register(check, replace=True)`. A shipped check that cannot run because the `llm` extra is not installed is recorded as `not_assessed`, and its evidence and warning say which check and how to install the extra.

This promise covers the shipped checks. A custom check vouches for itself: `assessment` defaults to `assessed`, so a check you write that returns a clean result without inspecting its input still supports `ALLOW`. Return `self.skip(reason)`, or set `assessment="not_assessed"`, whenever your check did not look. A check that raises, or that returns something other than a `CheckResult`, does not end the evaluation and does not pass: it is recorded as score 0, confidence 0, `not_assessed`, with the exception type (or the returned type) and never the message, so the gate returns `SCALE` at least and a stricter result from another check still wins. A `RuntimeWarning` names the check and the type. Three things still propagate: `KeyboardInterrupt` and `SystemExit`; a pinned model file that does not match its hash (`PinVerificationError`), which is an integrity failure and not an outage; and errors that do not come from a check, such as a policy with no cost for a check or a failed log write. With `@gate`, the wrapped function has already run by the time a check fails, so read the decision before using the output. One gap is open: a check that hangs is not covered, because the library has no timeout.

**What a check's confidence does.** Risk is the score alone. The confidence is never multiplied into it, so a less certain result is never judged safer. The policy declares a minimum confidence (`min_confidence`, 0.8 by default, set on `ThresholdPolicy` or `CVaRPolicy`); when any check in the gate, deterministic or learned, reports less, `ALLOW` becomes `SCALE`, and the record names the check, its confidence and the minimum. The probabilities the checks report are not calibrated: 0.8 is a policy choice, not a measured optimum, and `docs/registry-amendment-4.md` says how it was chosen. For `style_drift`, whose confidence is the number of writing samples divided by the five it asks for, this means at least four samples before a gate holding it can return `ALLOW`. `claims_supported` reports the lowest probability the NLI model gave across the sentences it tested. An LLM judge that gave no usable answer reports score 0 and `not_assessed`, so its gate returns `SCALE` at least; in 0.1.0 some policies returned `ABSTAIN` there. The judge's stored prompt and reply are masked like other evidence.

## What's in the box

**Checks:** safety (`claims_supported` via pinned NLI entailment · `pii_leak` with masked evidence · `output_domain` · `style_drift` against your own writing samples), fairness (`protected_attribute_leak` · a cohort-level `verdict_disparity` monitor), compliance (a checklist runner and a machine-readable NIST AI RMF profile that marks what it does not cover). **Adversarial toolkit:** a prompt-injection corpus · a perturbation harness · a simultaneous violation test (a Clayton copula that asks how much worse the tail is when checks fail together on the same output; it does not model failures spreading over time) · the confident-but-wrong statistic, usable in CI (`--fail-on "cbw>0.02"`). **Instrumentation:** the decision log, outcome callbacks, audit export and verify, monitoring hooks, and experimental IBNR and Kaplan-Meier estimators for outcomes that arrive late. **Integrations:** FastAPI integration · an optional LLM-judge check (temperature 0, pinned model strings, never deterministic) · static WCAG checks for generated HTML (alt text, contrast, labels).

## Design principles

1. **Tighten-only.** A shipped learned check can be the reason an action was constrained, never the reason one was authorized.
2. **Unassessed is not passed.** A check says what it did with the output, and a gate does not allow what was not read.
3. **Low confidence never loosens.** Risk is the score alone.
4. **Docs equal code.** The worked examples in the documentation are test fixtures, and every code block in this file is run or checked by the test suite.
5. **Safety properties live in code, not configuration.** There is no flag that relaxes the composition rules, with one stated exception: `min_confidence=0.0` on a policy switches the minimum-confidence rule off, and the record then shows 0.
6. **Declared limits.** See [Limits](#limits) and [docs/errata.md](docs/errata.md).

## Documentation

- [Concepts](docs/concepts.md): the vocabulary, on one page.
- [Upgrading from 0.1.0](docs/upgrading-to-0.2.md): every behaviour change.
- [Audit guide](docs/audit-guide.md): export, verify, and what a bundle proves.
- [Errata](docs/errata.md): corrections to the v0.1.0 technical report.
- [Roadmap](docs/roadmap.md): what is planned for v0.3 and what is parked.
- [Risk worked example](docs/risk-worked-example.md): the pricing arithmetic, step by step.
- Registry amendments [3](docs/registry-amendment-3.md), [4](docs/registry-amendment-4.md), [5](docs/registry-amendment-5.md) and [6](docs/registry-amendment-6.md): the decisions behind this release.
- [CHANGELOG](CHANGELOG.md).

## Roadmap

v0.3: separate facts in one sentence, facts inside questions, a policy checker, intervals on every displayed rate, async evaluation and timeouts, a new held-out set, and a fix for the check name `__gate__`. The participant pilot planned for October 2026 did not run. Details and parked items are in [docs/roadmap.md](docs/roadmap.md).

## Security

Version 0.1.0 has six known defects, all fixed in 0.2.0:

1. A gate could return `ALLOW` for content no check had assessed.
2. Exports made with `--redact-costs` still held the costs in every record.
3. Evidence stored personal data unmasked in the log and in exported bundles.
4. `governor audit verify` could print `PASS` for verdicts it had not recomputed.
5. A lower confidence could loosen a verdict: risk was the score times the confidence, so a less certain result was judged safer.
6. Registering a second check under a name already in use silently replaced the first, so a check that would have failed could vanish from a gate.

Upgrade, and see [Old logs and exports](docs/upgrading-to-0.2.md#9-old-logs-and-exports) for what to do with bundles and logs written by 0.1.0. To report a vulnerability, open a private report at <https://github.com/DecisionGovernance/decision-governor/security/advisories/new>.

## Citing

See [`CITATION.cff`](CITATION.cff). Version 0.1.0 and its technical report are archived at DOI [10.5281/zenodo.21852717](https://doi.org/10.5281/zenodo.21852717). The report describes 0.1.0 and is not updated; read it with [docs/errata.md](docs/errata.md).

## Contributing

Issues and pull requests are welcome. Read [`.github/skills/decision-governor-contracts/SKILL.md`](.github/skills/decision-governor-contracts/SKILL.md) first: the public contracts are frozen, and a change to one follows a written amendment process. The dated records in [`docs/`](docs/) show how that works in practice.

## License

Apache-2.0, see [LICENSE.md](LICENSE.md). It includes an express patent grant.
