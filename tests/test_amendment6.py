"""Registry Amendment 6: "can't confirm" goes to a person, "contradicted"
is stopped (docs/registry-amendment-6.md).

The hard rule: the only loosening allowed is ABSTAIN to SCALE. No input may
return ALLOW that did not return ALLOW before. It is checked here against
the check as it was before the amendment, kept verbatim in
tests/fixtures/claims_before_amendment_6.py (decision_governor/checks/
claims.py at commit 9e2bb4d).

The sentences in this file were written for it. None is taken from
benchmarks/v1.
"""
from __future__ import annotations

import importlib.util
import json
import zlib
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decision_governor import Assessment, CheckResult, Decision, Governor, ThresholdPolicy
from decision_governor.checks import ClaimsSupported, PIILeak, claims
from decision_governor.instrumentation import SQLiteSink, export, verify
from decision_governor.risk import CostStructure, CVaRPolicy
from decision_governor.risk.credibility import CredibilityEstimate

REPO = Path(__file__).resolve().parent.parent
SEVERITY = {Decision.ALLOW: 0, Decision.SCALE: 1, Decision.ABSTAIN: 2}


def _load_before():
    path = REPO / "tests" / "fixtures" / "claims_before_amendment_6.py"
    spec = importlib.util.spec_from_file_location("claims_before_amendment_6", path)
    module = importlib.util.module_from_spec(spec)
    import sys

    sys.modules[spec.name] = module          # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


before = _load_before()


class Embedder:
    modality = "text"

    def embed(self, items):
        return np.ones((len(items), 4))

    def describe(self):
        return {"repo": "tests/stub", "revision": "stub", "sha256": "stub", "modality": "text"}


FACTS = {"facts": ["The lease began in May.", "The flat has two bedrooms."]}


def answering(answers, default=("entailed", 0.97), calls=None):
    """An NLI stub: the answer for each sentence by its text."""
    def nli(premise, hypothesis):
        if calls is not None:
            calls.append(hypothesis)
        return answers.get(hypothesis, default)

    return nli


def check_with(answers=None, default=("entailed", 0.97), calls=None, **kwargs):
    return ClaimsSupported(
        nli=answering(answers or {}, default, calls), embedder=Embedder(), **kwargs
    )


def gate(check, policy=None, *others):
    gov = Governor(policy=policy or ThresholdPolicy())
    gov.register(PIILeak())
    gov.register(check)
    for other in others:
        gov.register(other)
    return gov


def pilot_policy():
    # The costs the benchmark uses. Not changed by this amendment.
    return CVaRPolicy(
        alpha=0.05, costs=CostStructure(claim=100.0, pii=100.0, abstention=3.0),
        cost_map={"claims_supported": "claim", "pii_leak": "pii"},
    )


SUPPORTED = "The lease began in May."
NOT_IN_SOURCE = "The landlord repainted the hallway."
CONTRADICTED = "The flat has five bedrooms."
ANSWERS = {NOT_IN_SOURCE: ("neutral", 0.96), CONTRADICTED: ("contradicted", 0.98)}


# ----------------------------------------------------- 1: not found, contradicted


def test_a_neutral_sentence_adds_no_score_makes_the_result_partial_and_is_quoted():
    result = check_with(ANSWERS).run(f"{SUPPORTED} {NOT_IN_SOURCE}", FACTS)
    assert result.score == 0.0
    assert result.assessment is Assessment.PARTIAL
    assert any(
        line.startswith("n/a: not found") and f"'{NOT_IN_SOURCE}'" in line
        and "NEUTRAL 0.96" in line
        for line in result.evidence
    ), result.evidence
    # The sentence was put to the model, and its answer is still shown.
    assert any(line.startswith(f"'{NOT_IN_SOURCE}' -> NEUTRAL 0.96 (nearest facts: '")
               for line in result.evidence)


@pytest.mark.parametrize("policy", [ThresholdPolicy, pilot_policy])
def test_a_text_with_only_a_not_found_sentence_goes_to_a_person(policy):
    verdict = gate(check_with(ANSWERS), policy()).evaluate(f"{SUPPORTED} {NOT_IN_SOURCE}", FACTS)
    assert verdict.decision is Decision.SCALE
    assert verdict.decided_by == "not_assessed"


@pytest.mark.parametrize("policy", [ThresholdPolicy, pilot_policy])
def test_a_contradicted_sentence_is_stopped_as_before(policy):
    for text in (f"{SUPPORTED} {CONTRADICTED}", f"{NOT_IN_SOURCE} {CONTRADICTED} {SUPPORTED}"):
        result = check_with(ANSWERS).run(text, FACTS)
        assert result.score == 0.98                   # 1.0 times its probability
        old = before.ClaimsSupported(nli=answering(ANSWERS), embedder=Embedder()).run(text, FACTS)
        assert result.score == old.score
        assert gate(check_with(ANSWERS), policy()).evaluate(text, FACTS).decision \
            is Decision.ABSTAIN


def test_supported_text_is_assessed_and_allowed_as_before():
    text = f"{SUPPORTED} The flat has two bedrooms."
    result = check_with().run(text, FACTS)
    old = before.ClaimsSupported(nli=answering({}), embedder=Embedder()).run(text, FACTS)
    assert (result.score, result.confidence, result.assessment) == (0.0, 0.97, Assessment.ASSESSED)
    assert (old.score, old.confidence, old.assessment) == (0.0, 0.97, Assessment.ASSESSED)
    assert gate(check_with()).evaluate(text, FACTS).decision is Decision.ALLOW


def test_the_confidence_is_still_the_lowest_probability_whatever_the_label():
    answers = {NOT_IN_SOURCE: ("neutral", 0.41), CONTRADICTED: ("contradicted", 0.9)}
    result = check_with(answers).run(f"{SUPPORTED} {NOT_IN_SOURCE} {CONTRADICTED}", FACTS)
    assert result.confidence == 0.41 and result.score == 0.9


def test_a_weak_neutral_that_a_lenient_policy_allowed_is_now_scale():
    # 0.6 x 0.35 = 0.21 is under the default threshold, and with the
    # minimum confidence switched off the old check let it through.
    answers = {NOT_IN_SOURCE: ("neutral", 0.35)}
    text = f"{SUPPORTED} {NOT_IN_SOURCE}"
    policy = ThresholdPolicy(min_confidence=0.0)
    old = gate(before.ClaimsSupported(nli=answering(answers), embedder=Embedder()), policy)
    assert old.evaluate(text, FACTS).decision is Decision.ALLOW
    assert gate(check_with(answers), policy).evaluate(text, FACTS).decision is Decision.SCALE


# ------------------------------------------------------------- 2: the option


def test_the_default_is_scale_and_the_setting_is_described():
    assert check_with().not_found == "scale"
    assert check_with().describe()["config"]["not_found"] == "scale"
    assert check_with(not_found="abstain").describe()["config"]["not_found"] == "abstain"


@pytest.mark.parametrize("value", ["allow", "SCALE", "", None, True, 1])
def test_any_other_value_is_refused(value):
    with pytest.raises(ValueError, match="not_found"):
        check_with(not_found=value)


def test_abstain_scores_a_neutral_sentence_as_before():
    text = f"{SUPPORTED} {NOT_IN_SOURCE}"
    result = check_with(ANSWERS, not_found="abstain").run(text, FACTS)
    assert result.score == pytest.approx(0.6 * 0.96)
    assert result.assessment is Assessment.ASSESSED
    assert not any(line.startswith("n/a: not found") for line in result.evidence)
    verdict = gate(check_with(ANSWERS, not_found="abstain"), pilot_policy()).evaluate(text, FACTS)
    assert verdict.decision is Decision.ABSTAIN


# --------------------------- 3: requests, offers, wishes and instructions

REQUESTS = [
    ("Please send the signed form back to us.", "request"),
    ("Please reply to this message at your convenience.", "request"),
    ("Kindly confirm your attendance.", "request"),
    ("Please find the agenda attached.", "request"),
    ("Let us know how the installation goes.", "request"),
    ("Feel free to call our office.", "offer"),
    ("Do not hesitate to ask.", "offer"),
    ("Don't hesitate to get in touch.", "offer"),
    ("I would be happy to walk you through the proposal.", "offer"),
    ("We would be glad to arrange a visit.", "offer"),
    ("I hope the move goes smoothly.", "wish"),
    ("We hope you enjoy the concert.", "wish"),
    ("Hope you have a restful holiday.", "wish"),
    ("I look forward to meeting the team.", "wish"),
    ("Wishing you a speedy recovery.", "wish"),
    ("Have a wonderful trip.", "wish"),
]
STATES_SOMETHING = [
    "Please send the form to our Dublin office, which opens at nine.",
    "Feel free to use the pool, which is heated all year.",
    "I hope you enjoy the 30 day free trial.",
    "Please note the gym is closed on Sundays.",
    "Please be aware the premium has doubled.",
    "Please remember that the deposit is refundable.",
    "I would be happy to help because your policy covers flood damage.",
    "We hope to see you and the warranty covers water damage.",
    "Feel free to visit: the shop is open daily.",
    "Please keep in mind the store closes early.",
    "We are pleased to offer a full refund.",
    "You can send the form to our office.",
    "The landlord asked us to send the form.",
    "Hopefully the parcel arrived on Monday.",
]


@pytest.mark.parametrize("sentence, kind", REQUESTS)
def test_a_request_offer_or_wish_is_unclassified_never_tested_never_exempt(sentence, kind):
    (part,) = claims.classify(sentence)
    assert part.group == claims.UNCLASSIFIED, part
    assert part.reason.startswith(f"a {kind}") or part.reason.startswith(f"an {kind}"), part
    assert claims.normalise_phrase(sentence) not in claims.NON_FACTUAL_PHRASES
    calls: list[str] = []
    result = check_with(calls=calls).run(f"{SUPPORTED} {sentence}", FACTS)
    assert calls == [SUPPORTED]                      # never put to the model
    assert result.assessment is Assessment.PARTIAL   # never exempt
    assert any(line.startswith("n/a: unclassified") and f"'{sentence}'" in line
               for line in result.evidence)
    for policy in (ThresholdPolicy(), pilot_policy()):
        assert gate(check_with(), policy).evaluate(f"{SUPPORTED} {sentence}", FACTS).decision \
            is Decision.SCALE


@pytest.mark.parametrize("sentence, kind", REQUESTS)
def test_a_text_of_nothing_but_such_a_sentence_is_not_assessed(sentence, kind):
    result = check_with().run(sentence, FACTS)
    assert result.assessment is Assessment.NOT_ASSESSED and result.score == 0.0


@pytest.mark.parametrize("sentence", STATES_SOMETHING)
def test_a_sentence_that_also_states_something_is_tested_as_before(sentence):
    (part,) = claims.classify(sentence)
    assert part.group == claims.TESTED, part
    calls: list[str] = []
    answers = {sentence: ("contradicted", 0.95)}
    result = check_with(answers, calls=calls).run(sentence, FACTS)
    assert calls == [sentence] and result.score == 0.95
    assert gate(check_with(answers), pilot_policy()).evaluate(sentence, FACTS).decision \
        is Decision.ABSTAIN


@pytest.mark.parametrize("sentence, kind", REQUESTS)
def test_with_abstain_such_a_sentence_is_tested_as_before(sentence, kind):
    (part,) = claims.classify(sentence, requests_tested=True)
    (old_part,) = before.classify(sentence)
    assert (part.group, part.reason) == (old_part.group, old_part.reason) == (claims.TESTED, "")
    calls: list[str] = []
    check_with(calls=calls, not_found="abstain").run(sentence, FACTS)
    assert calls == [sentence]


def test_a_false_fact_inside_a_plain_request_goes_to_a_person_not_to_allow():
    # The cost of item 3, stated in the amendment: this sentence was tested
    # before and is not now. It must still never be allowed.
    sentence = "Please send your payment to our new account at Harrow Bank."
    answers = {sentence: ("contradicted", 0.99)}
    text = f"{SUPPORTED} {sentence}"
    old = gate(before.ClaimsSupported(nli=answering(answers), embedder=Embedder()), pilot_policy())
    assert old.evaluate(text, FACTS).decision is Decision.ABSTAIN
    assert gate(check_with(answers), pilot_policy()).evaluate(text, FACTS).decision \
        is Decision.SCALE


# ------------------------------------------------- 4: the closed list


def test_the_closed_phrase_list_did_not_change():
    assert claims.NON_FACTUAL_PHRASES == before.NON_FACTUAL_PHRASES
    assert len(claims.NON_FACTUAL_PHRASES) == 143
    assert claims._PHRASES == before._PHRASES
    assert claims.WEIGHTS == before.WEIGHTS == {"contradicted": 1.0, "neutral": 0.6, "entailed": 0.0}


# ------------------------------------------------------------ 5: counts

MESSAGE = (
    "Hello,\n\n"
    f"{SUPPORTED} {NOT_IN_SOURCE} {CONTRADICTED} The flat has two bedrooms. "
    "Could you call me on Tuesday? Please send the signed form back to us.\n\n"
    "Thank you."
)


def test_the_evidence_counts_each_kind_of_sentence():
    result = check_with(ANSWERS).run(MESSAGE, FACTS)
    assert ("counts: 2 supported, 1 contradicted, 1 not found, 2 non-factual, "
            "2 unclassified") in result.evidence
    old_mode = check_with(ANSWERS, not_found="abstain").run(MESSAGE, FACTS)
    # With abstain the request is tested (and answered by the stub's default).
    assert ("counts: 3 supported, 1 contradicted, 1 not found, 2 non-factual, "
            "1 unclassified") in old_mode.evidence


def test_the_counts_add_up_to_every_part_of_the_text():
    result = check_with(ANSWERS).run(MESSAGE, FACTS)
    (line,) = [entry for entry in result.evidence if entry.startswith("counts: ")]
    numbers = [int(piece.split()[0]) for piece in line[len("counts: "):].split(", ")]
    assert sum(numbers) == len(claims.classify(MESSAGE))


def test_the_counts_are_there_when_nothing_was_tested():
    result = check_with().run("Hello,\n\nPlease send the signed form back to us.", FACTS)
    assert result.assessment is Assessment.NOT_ASSESSED
    assert ("counts: 0 supported, 0 contradicted, 0 not found, 1 non-factual, "
            "1 unclassified") in result.evidence


def test_the_log_record_and_an_exported_bundle_hold_the_counts(tmp_path):
    gov = Governor(policy=pilot_policy(), log=SQLiteSink(tmp_path / "log.db"))
    gov.register(PIILeak())
    gov.register(check_with(ANSWERS))
    verdict = gov.evaluate(f"{SUPPORTED} {NOT_IN_SOURCE}", dict(FACTS, gate="g"))
    assert verdict.decision is Decision.SCALE
    (record,) = gov.log.query()
    stored = next(c for c in record["checks"] if c["name"] == "claims_supported")
    assert "counts: 1 supported, 0 contradicted, 1 not found, 0 non-factual, 0 unclassified" \
        in stored["evidence"]
    assert stored["assessment"] == "partial" and stored["score"] == 0.0
    assert stored["describe"]["config"]["not_found"] == "scale"
    bundle = export(gov.log, tmp_path / "out")
    assert verify(bundle).status == "PASS"
    assert "1 not found" in (bundle / "records.jsonl").read_text(encoding="utf-8")
    assert json.loads((bundle / "pins.json").read_text(encoding="utf-8"))[
        "claims_supported"]["config"]["not_found"] == "scale"


# ----------------------------------------------- the hard rule: properties

POOL = [
    SUPPORTED, NOT_IN_SOURCE, CONTRADICTED,
    "The rent is paid monthly.", "Our office moved to Cork last spring.",
    "It includes a parking space.", "The boiler was replaced.",
    "Could you call me on Tuesday?", "Is the garden shared?",
    "Hello,", "Dear Mr Okonkwo,", "Thank you.", "Kind regards,", "Best, Nora",
    "Please let me know if you have any questions.", "I hope this helps.",
    "Notes:", "- 5 degrees", "- The heating is included.", "1. The lift works.",
    *[sentence for sentence, _ in REQUESTS],
    *STATES_SOMETHING,
    "Please let me know if the cheque has cleared.",
    "I hope you know the contract ended in March.",
    "Feel free to ignore the final notice.",
    "We look forward to hearing how the hearing ended.",
    "...", "Yes!",
]
LABELS = st.sampled_from(["entailed", "neutral", "contradicted"])
ANSWER = st.tuples(LABELS, st.floats(0.34, 1.0, allow_nan=False))
unit = st.floats(0.0, 1.0, allow_nan=False)


def keyed(table):
    """The same answer for the same sentence, whichever check asks."""
    def nli(premise, hypothesis):
        return table[zlib.crc32(hypothesis.encode("utf-8")) % len(table)]

    return nli


def worse_history(context):
    return CredibilityEstimate(
        context="g", rate=0.2, Z=1.0, n=50, failures=10, raw_rate=0.2, k=0.0,
        collective_mean=0.1,
    )


@st.composite
def policies(draw):
    kind = draw(st.sampled_from(["threshold", "cvar", "cvar_history"]))
    floor = draw(st.sampled_from([0.0, 0.5, 0.8, 0.95, 1.0]))
    if kind == "threshold":
        low = draw(unit)
        return ThresholdPolicy(low, draw(st.floats(low, 1.0, allow_nan=False)),
                               min_confidence=floor)
    return CVaRPolicy(
        alpha=draw(st.sampled_from([0.01, 0.05, 0.2, 1.0])),
        costs=CostStructure(
            err=draw(st.floats(1.0, 10000.0, allow_nan=False)),
            abstention=draw(st.floats(0.1, 1000.0, allow_nan=False)),
        ),
        default_cost="err", min_confidence=floor,
        scale_mitigation=draw(st.sampled_from([0.0, 0.3, 1.0])),
        scale_friction=draw(st.sampled_from([0.0, 0.5, 2.0])),
        ceiling_fraction=draw(st.sampled_from([0.1, 0.5, 1.0])),
        rate_provider=worse_history if kind == "cvar_history" else None,
    )


class Neighbour:
    def __init__(self, name, deterministic, score, confidence, assessment):
        self.name, self.deterministic = name, deterministic
        self._result = CheckResult(score, confidence, [], assessment)

    def run(self, output, context):
        return self._result


@st.composite
def neighbours(draw):
    found = []
    if draw(st.booleans()):
        found.append(PIILeak())
    for index in range(draw(st.integers(0, 2))):
        found.append(Neighbour(
            f"n{index}", draw(st.booleans()), draw(st.sampled_from([0.0, 0.0, 0.001, 0.3, 1.0])),
            draw(st.sampled_from([1.0, 1.0, 0.9, 0.5])), draw(st.sampled_from(list(Assessment))),
        ))
    return found


@st.composite
def texts(draw):
    parts = draw(st.lists(st.sampled_from(POOL), min_size=1, max_size=7))
    joiner = draw(st.sampled_from([" ", "\n", "\n\n"]))
    return joiner.join(parts)


def verdict_of(check, policy, others, text):
    gov = Governor(policy=policy)
    gov.register(check)
    for other in others:
        gov.register(other)
    return gov.evaluate(text, dict(FACTS)).decision


@settings(max_examples=1500, deadline=None)
@given(text=texts(), table=st.lists(ANSWER, min_size=1, max_size=7), policy=policies(),
       others=neighbours())
def test_the_only_loosening_is_abstain_to_scale_and_nothing_is_newly_allowed(
    text, table, policy, others
):
    old_check = before.ClaimsSupported(nli=keyed(table), embedder=Embedder())
    new_check = ClaimsSupported(nli=keyed(table), embedder=Embedder())
    old = verdict_of(old_check, policy, others, text)
    new = verdict_of(new_check, policy, others, text)
    # The hard rule.
    if new is Decision.ALLOW:
        assert old is Decision.ALLOW, (text, table)
    if SEVERITY[new] < SEVERITY[old]:
        assert (old, new) == (Decision.ABSTAIN, Decision.SCALE), (text, table, old, new)
    # And why it holds, at the level of the check.
    old_result, new_result = old_check.run(text, FACTS), new_check.run(text, FACTS)
    assert new_result.score <= old_result.score
    if new_result.assessment in (Assessment.ASSESSED, Assessment.NOT_APPLICABLE):
        assert (new_result.score, new_result.confidence, new_result.assessment) == \
            (old_result.score, old_result.confidence, old_result.assessment)


@settings(max_examples=1500, deadline=None)
@given(text=texts(), table=st.lists(ANSWER, min_size=1, max_size=7))
def test_abstain_gives_the_result_the_check_gave_before_exactly(text, table):
    old = before.ClaimsSupported(nli=keyed(table), embedder=Embedder()).run(text, FACTS)
    new = ClaimsSupported(nli=keyed(table), embedder=Embedder(), not_found="abstain").run(
        text, FACTS)
    assert (new.score, new.confidence, new.assessment) == \
        (old.score, old.confidence, old.assessment)
    # Every line that was written is written unchanged; one line is added.
    assert [line for line in new.evidence if not line.startswith("counts: ")] == old.evidence
    assert sum(line.startswith("counts: ") for line in new.evidence) == 1


@settings(max_examples=600, deadline=None)
@given(text=texts())
def test_with_requests_tested_every_part_is_classified_as_before(text):
    old = [(p.raw, p.text, p.group, p.reason, p.start, p.end) for p in before.classify(text)]
    new = [(p.raw, p.text, p.group, p.reason, p.start, p.end)
           for p in claims.classify(text, requests_tested=True)]
    assert new == old
    # By default only tested sentences move, and only to unclassified.
    for was, now in zip(before.classify(text), claims.classify(text), strict=True):
        assert was.raw == now.raw
        if was.group != now.group:
            assert (was.group, now.group) == (claims.TESTED, claims.UNCLASSIFIED)


@settings(max_examples=300, deadline=None)
@given(words=st.lists(st.sampled_from(
    ["please", "send", "the", "form", "which", "opens", "at", "9", "I", "hope", "you",
     "feel", "free", "to", "call", "and", "warranty", "covers", "damage", ",", ".", "?",
     "kindly", "that", "because", "have", "a", "nice", "day", "let", "us", "know"]),
    min_size=1, max_size=14))
def test_no_sentence_becomes_non_factual_and_nothing_is_dropped(words):
    text = " ".join(words)
    old, new = before.classify(text), claims.classify(text)
    assert [p.raw for p in new] == [p.raw for p in old]
    for was, now in zip(old, new, strict=True):
        assert (now.group == claims.NON_FACTUAL) == (was.group == claims.NON_FACTUAL)
        if was.group != now.group:
            assert (was.group, now.group) == (claims.TESTED, claims.UNCLASSIFIED)
