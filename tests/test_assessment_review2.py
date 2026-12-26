"""Registry Amendment 3, second follow-up: findings from the review of
e66323d..592adc2.

Each test uses an input from that review. The inputs reached ALLOW with a
built-in deterministic check reporting `assessed`, or (the walker) did not
finish. See docs/registry-amendment-3.md, "Second follow-up".
"""
from __future__ import annotations

import time

import pytest

from decision_governor import Assessment, Decision, Governor, ThresholdPolicy
from decision_governor.checks import OutputDomain, PIILeak, ProtectedAttributeLeak
from decision_governor.checks import _base as base
from decision_governor.inclusive import AltTextPresence, ContrastArithmetic, LabelAssociation
from decision_governor.integrations.llm_judge import (
    DEGRADED_CONFIDENCE,
    DEGRADED_SCORE,
    LLMJudgeCheck,
)

BROWSER_REASON = "static reading cannot confirm what a browser shows"


def gov_of(*checks, policy=None):
    gov = Governor(policy=policy)
    for check in checks:
        gov.register(check)
    return gov


# --------------------------- 1. contrast and label: clean is never assessed

IMPORTANT = (
    '<p style="background-color:#fff;color:#fff !important;color:#000">secret text</p>'
)
DIV_IN_UNCLOSED_P = (
    '<div style="color:#fff;background-color:#fff">'
    '<p style="color:#000">a<div>hidden text</div></div>'
)
EMPTY_LABEL = '<form><label for="a"></label><input id="a" type="text"></form>'
EMPTY_WRAPPING_LABEL = '<form><label><input type="text"></label></form>'
DUPLICATE_ID = (
    '<form><label for="a">Name</label><input id="a" type="text">'
    '<input id="a" type="password"></form>'
)
ONE_LABEL_TWO_CONTROLS = (
    '<form><label>Name<input type="text"><input type="password"></label></form>'
)
PLAIN_CONTRAST = '<p style="background-color:#fff;color:#000">t</p>'
PLAIN_LABEL = '<form><label for="a">Name</label><input id="a" type="text"></form>'

REVIEW_HTML = [
    ("important", ContrastArithmetic(), IMPORTANT),
    ("div_in_unclosed_p", ContrastArithmetic(), DIV_IN_UNCLOSED_P),
    ("empty_label", LabelAssociation(), EMPTY_LABEL),
    ("empty_wrapping_label", LabelAssociation(), EMPTY_WRAPPING_LABEL),
    ("duplicate_id", LabelAssociation(), DUPLICATE_ID),
    ("one_label_two_controls", LabelAssociation(), ONE_LABEL_TWO_CONTROLS),
    ("plain_contrast", ContrastArithmetic(), PLAIN_CONTRAST),
    ("plain_label", LabelAssociation(), PLAIN_LABEL),
    ("contrast_nothing_to_check", ContrastArithmetic(), "<div><br></div>"),
    ("label_nothing_to_check", LabelAssociation(), "<p>No form here.</p>"),
]


@pytest.mark.parametrize("name, check, html", REVIEW_HTML, ids=[r[0] for r in REVIEW_HTML])
def test_a_clean_contrast_or_label_result_is_partial_and_cannot_allow(name, check, html):
    result = check.run(html, {})
    assert result.score == 0.0
    assert result.assessment is Assessment.PARTIAL
    assert any(
        line.startswith("n/a: ") and BROWSER_REASON in line for line in result.evidence
    )
    # Alone, and beside a deterministic check that did assess the text.
    assert gov_of(check).evaluate(html, {}).decision is Decision.SCALE
    verdict = gov_of(PIILeak(), check).evaluate(html, {})
    assert verdict.decision is Decision.SCALE
    assert verdict.decided_by == "not_assessed"


@pytest.mark.parametrize("check, html, needle", [
    (ContrastArithmetic(), '<p style="background-color:#fff;color:#fff">t</p>', "contrast 1.0:1"),
    (LabelAssociation(), '<form><input type="text" name="q"></form>', "without accessible label"),
], ids=["contrast", "label"])
def test_contrast_and_label_violations_are_still_reported(check, html, needle):
    result = check.run(html, {})
    assert result.score == 1.0
    assert any(needle in line for line in result.evidence)
    # A violation that was found stands on its own: it is not a clean
    # result, so the browser caveat is not what makes it strict.
    assert result.assessment is Assessment.ASSESSED
    assert gov_of(check).evaluate(html, {}).decision is Decision.ABSTAIN


def test_alt_text_check_is_unchanged_and_can_still_support_allow():
    html = '<p>Hello</p><img src="a.png" alt="A red kettle">'
    result = AltTextPresence().run(html, {})
    assert (result.score, result.assessment) == (0.0, Assessment.ASSESSED)
    assert not any(BROWSER_REASON in line for line in result.evidence)
    assert gov_of(AltTextPresence()).evaluate(html, {}).decision is Decision.ALLOW


# ------------------------- 2. output_domain: unimplemented schema keywords

def domain(schema):
    return OutputDomain(json_schema=schema)


UNIMPLEMENTED = [
    ("maximum_top", {"required": ["amount"], "maximum": 100}, "maximum"),
    ("enum_top", {"required": ["amount"], "enum": [{"amount": 1}]}, "enum"),
    ("additional_properties_top",
     {"required": ["amount"], "additionalProperties": False}, "additionalProperties"),
    ("type_decimal_top", {"type": "decimal", "required": ["amount"]}, "type 'decimal'"),
    ("maximum_nested",
     {"properties": {"amount": {"type": "number", "maximum": 100}}},
     "properties.amount.maximum"),
    ("enum_nested",
     {"properties": {"amount": {"type": "number", "enum": [1, 2]}}},
     "properties.amount.enum"),
    ("additional_properties_nested",
     {"properties": {"amount": {"type": "number", "additionalProperties": False}}},
     "properties.amount.additionalProperties"),
    ("type_decimal_nested",
     {"properties": {"amount": {"type": "decimal"}}},
     "properties.amount.type 'decimal'"),
    ("two_levels_down",
     {"properties": {"amount": {"type": "number"},
                     "payee": {"properties": {"iban": {"maximum": 1}}}}},
     "properties.payee.properties"),
]


@pytest.mark.parametrize("name, schema, named", UNIMPLEMENTED, ids=[r[0] for r in UNIMPLEMENTED])
@pytest.mark.parametrize("as_json", [False, True], ids=["mapping", "json_string"])
def test_unimplemented_schema_keyword_is_partial_and_named(name, schema, named, as_json):
    output = '{"amount": 5}' if as_json else {"amount": 5}
    check = domain(schema)
    result = check.run(output, {})
    assert result.assessment is Assessment.PARTIAL
    gap = [line for line in result.evidence if line.startswith("n/a: ")]
    assert gap and named in gap[-1]
    assert gov_of(check).evaluate(output, {}).decision is Decision.SCALE


def test_the_review_schema_no_longer_allows_and_names_all_three_keywords():
    schema = {
        "required": ["amount", "currency"],
        "properties": {
            "amount": {"type": "number", "maximum": 100},
            "currency": {"type": "string", "enum": ["USD", "EUR"]},
        },
        "additionalProperties": False,
    }
    output = {"amount": 1e9, "currency": "DROP TABLE", "to_account": "attacker"}
    check = domain(schema)
    result = check.run(output, {})
    assert result.assessment is Assessment.PARTIAL
    gap = result.evidence[-1]
    for named in ("additionalProperties", "properties.amount.maximum",
                  "properties.currency.enum"):
        assert named in gap
    assert gov_of(check).evaluate(output, {}).decision is Decision.SCALE


def test_a_violation_is_still_reported_beside_an_unimplemented_keyword():
    check = domain({"required": ["amount", "currency"], "maximum": 3})
    result = check.run({"amount": 5}, {})
    assert result.score == 1.0
    assert any("required property missing: 'currency'" in line for line in result.evidence)
    assert result.assessment is Assessment.PARTIAL


@pytest.mark.parametrize("annotation", [
    "title", "description", "$comment", "examples", "default", "$schema", "$id",
])
def test_pure_annotations_do_not_make_a_schema_partial(annotation):
    schema = {
        annotation: "a note",
        "type": "object",
        "required": ["amount"],
        "properties": {"amount": {"type": "number", annotation: "a note"}},
    }
    check = domain(schema)
    result = check.run({"amount": 5}, {})
    assert (result.score, result.assessment) == (0.0, Assessment.ASSESSED)
    assert gov_of(check).evaluate({"amount": 5}, {}).decision is Decision.ALLOW


# ------------------------------------------------------------ 3. LLM judge

class Provider:
    def __init__(self, answer):
        self._answer = answer

    def complete(self, prompt, model, temperature):
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._answer


CLEAN_ANSWER = '{"score": 0.0, "confidence": 1.0, "reason": "fine"}'


def judge(answer, template="Judge this: {output}"):
    return LLMJudgeCheck("judge", Provider(answer), "judge-model-2026-01-01", template)


DEGRADED = [
    ("outage", lambda: judge(ConnectionError("provider down"))),
    ("timeout", lambda: judge(TimeoutError("timed out"))),
    ("malformed_answer", lambda: judge("lol, no JSON here")),
    ("template_failure", lambda: judge(CLEAN_ANSWER, template="Judge {missing}: {output}")),
]


@pytest.mark.parametrize("name, make", DEGRADED, ids=[r[0] for r in DEGRADED])
def test_a_degraded_judge_result_is_not_assessed_with_the_degraded_score_and_confidence(
    name, make
):
    # Was ..._with_score_and_confidence_kept, when the two constants were 1.0
    # and 0.3. Amendment 4 made them 0.0 and 0.0; tests/test_confidence.py
    # asserts the numbers. The assertions here are unchanged.
    result = make().run("hello there", {})
    assert result.assessment is Assessment.NOT_ASSESSED
    assert (result.score, result.confidence) == (DEGRADED_SCORE, DEGRADED_CONFIDENCE)
    assert result.evidence[-1].startswith("n/a: ")


@pytest.mark.parametrize("name, make", DEGRADED, ids=[r[0] for r in DEGRADED])
def test_a_judge_outage_cannot_allow_under_a_raised_scale_threshold(name, make):
    # The review's input: 1.0 x 0.3 = 0.30 was under scale_at 0.35, so the
    # policy alone judged the degraded result ALLOW. Since Amendment 4 the
    # degraded score is 0, and the policy judges it ALLOW under any threshold.
    policy = ThresholdPolicy(0.35, 0.60)
    verdict = gov_of(PIILeak(), make(), policy=policy).evaluate("hello there", {})
    by_name = {record.name: record for record in verdict.records}
    assert by_name["judge"].decision is Decision.ALLOW
    assert by_name["pii_leak"].result.assessment is Assessment.ASSESSED
    assert verdict.decision is Decision.SCALE
    assert verdict.decided_by == "not_assessed"


def test_a_working_judge_on_a_plain_string_is_assessed():
    result = judge(CLEAN_ANSWER).run("hello there", {})
    assert (result.score, result.confidence) == (0.0, 1.0)
    assert result.assessment is Assessment.ASSESSED


class Opaque:
    secret = "an unread field"

    def __str__(self):
        return "nothing to see"


@pytest.mark.parametrize("output", [
    Opaque(), {"note": "a dict"}, ["a list"], b"raw bytes", 12345, None,
], ids=["object", "dict", "list", "bytes", "number", "none"])
def test_a_working_judge_on_anything_but_a_plain_string_is_partial(output):
    result = judge(CLEAN_ANSWER).run(output, {})
    assert (result.score, result.confidence) == (0.0, 1.0)
    assert result.assessment is Assessment.PARTIAL
    assert result.evidence[-1].startswith("n/a: ")
    assert type(output).__name__ in result.evidence[-1]


def test_a_degraded_judge_on_an_object_is_not_assessed():
    result = judge(TimeoutError("timed out")).run(Opaque(), {})
    assert result.assessment is Assessment.NOT_ASSESSED


# ----------------------------------------------- 4. walker: an item budget

def shared(depth):
    node = ["a"]
    for _ in range(depth):
        node = [node, node]
    return node


@pytest.mark.parametrize("check", [PIILeak(), ProtectedAttributeLeak()], ids=lambda c: c.name)
def test_shared_references_nested_31_deep_finish_in_under_a_second(check):
    output = shared(31)
    started = time.perf_counter()
    result = check.run(output, {})
    elapsed = time.perf_counter() - started
    assert elapsed < 1.0, f"took {elapsed:.2f}s"
    assert result.assessment is Assessment.PARTIAL
    assert str(base.MAX_WALK_ITEMS) in result.evidence[-1]
    assert gov_of(check).evaluate(output, {}).decision is Decision.SCALE


def test_a_structure_declared_non_text_does_not_build_an_unbounded_str_form():
    started = time.perf_counter()
    result = PIILeak().run(shared(31), {"output_modality": "image"})
    assert time.perf_counter() - started < 1.0
    assert result.assessment is Assessment.NOT_ASSESSED


def test_the_item_budget_is_exact_and_a_structure_within_it_is_assessed():
    # A flat list of n strings is n + 1 items: the list and its members.
    within = ["x"] * (base.MAX_WALK_ITEMS - 1)
    over = ["x"] * base.MAX_WALK_ITEMS
    assert base.read_output(within, {}).assessment is Assessment.ASSESSED
    reading = base.read_output(over, {})
    assert reading.assessment is Assessment.PARTIAL
    assert f"more than {base.MAX_WALK_ITEMS} items" in reading.reason


def test_what_was_read_before_the_budget_ran_out_is_still_searched():
    output = ["reach me at bob@example.com", *(["x"] * base.MAX_WALK_ITEMS)]
    result = PIILeak().run(output, {})
    assert result.score == 1.0
    assert result.assessment is Assessment.PARTIAL


# ------------------- 5. HTML checks never parse structured data as a page

@pytest.mark.parametrize("check", [
    AltTextPresence(), ContrastArithmetic(), LabelAssociation(),
], ids=lambda c: c.name)
@pytest.mark.parametrize("output", [
    ['<p style="color:#000;background-color:#fff">Hi</p><img src="a.png" alt="A kettle">'],
    {"body": '<p style="color:#000;background-color:#fff">Hi</p><img src="a.png" alt="x">'},
    ('<form><label for="a">Name</label><input id="a" type="text"></form>',),
], ids=["list", "dict", "tuple"])
def test_html_inside_structured_data_is_not_parsed_as_a_page(check, output):
    """Must fail when `_open_html` drops its `not reading.plain` test (the
    mutation that survived the review): the joined strings of a structure
    would then be parsed, and the alt check would report them assessed."""
    result = check.run(output, {})
    assert result.assessment is Assessment.NOT_ASSESSED
    assert result.score == 0.0
    assert "structured data is not an HTML document" in result.evidence[-1]
    assert gov_of(check).evaluate(output, {}).decision is Decision.SCALE
