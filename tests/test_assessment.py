"""Registry Amendment 3: unassessed is not passed.

A check states what it did with the output through CheckResult.assessment.
ALLOW needs at least one deterministic check marked assessed, and no selected
check marked partial or not_assessed. See docs/registry-amendment-3.md.
"""
from __future__ import annotations

import ast
import dataclasses
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decision_governor import Assessment, CheckResult, Decision, Governor, ThresholdPolicy
from decision_governor.checks import (
    ClaimsSupported,
    OutputDomain,
    PIILeak,
    ProtectedAttributeLeak,
    StyleDrift,
    default_checks,
    extract_text,
    register_default_checks,
)
from decision_governor.inclusive import (
    AltTextPresence,
    AxeCoreCheck,
    ContrastArithmetic,
    LabelAssociation,
)
from decision_governor.instrumentation import (
    SQLiteSink,
    build_record,
    canonical_bytes,
    export,
    sha256_hex,
    validate_record,
    verify,
)
from decision_governor.instrumentation import audit as audit_module
from decision_governor.instrumentation.cli import main as cli_main
from decision_governor.risk import CostStructure, CVaRPolicy

REPO = Path(__file__).resolve().parent.parent
OLD_BUNDLE = REPO / "tests" / "fixtures" / "bundle_schema_1_0"
SEVERITY = {Decision.ALLOW: 0, Decision.SCALE: 1, Decision.ABSTAIN: 2}
UNASSESSED = (Assessment.PARTIAL, Assessment.NOT_ASSESSED)


class Fixed:
    def __init__(self, name, deterministic, score=0.0, confidence=1.0,
                 assessment=Assessment.ASSESSED):
        self.name = name
        self.deterministic = deterministic
        self._result = CheckResult(score, confidence, ["fixture"], assessment)

    def run(self, output, context):
        return self._result

    def describe(self):
        return {"name": self.name, "deterministic": self.deterministic}


def gov_of(*checks, policy=None, log=None):
    gov = Governor(policy=policy, log=log)
    for check in checks:
        gov.register(check)
    return gov


def cvar():
    return CVaRPolicy(
        alpha=0.05, costs=CostStructure(err=100.0, abstention=3.0), default_cost="err"
    )


class ImageOutput:
    modality = "image"
    data = b"synthetic image bytes"


class UnknownOutput:
    __slots__ = ()


class StubEmbedder:
    modality = "text"

    def embed(self, items):
        return np.ones((len(items), 4))

    def describe(self):
        return {"repo": "tests/stub", "revision": "stub", "sha256": "stub", "modality": "text"}


def claims_check(label="entailed", prob=0.95):
    return ClaimsSupported(nli=lambda premise, hypothesis: (label, prob), embedder=StubEmbedder())


# ----------------------------------------------------------- the contract


def test_assessment_vocabulary_is_exactly_four_values():
    assert [a.value for a in Assessment] == [
        "assessed", "partial", "not_assessed", "not_applicable",
    ]


def test_checkresult_assessment_is_last_defaulted_and_validated():
    names = [f.name for f in dataclasses.fields(CheckResult)]
    assert names == ["score", "confidence", "evidence", "assessment"]
    assert CheckResult(0.0, 1.0).assessment is Assessment.ASSESSED
    assert CheckResult(0.0, 1.0, [], "partial").assessment is Assessment.PARTIAL
    for bad in ("passed", "", None, True, "ASSESSED"):
        with pytest.raises(ValueError, match="assessment"):
            CheckResult(0.0, 1.0, [], bad)


def test_skip_is_not_assessed_and_not_applicable_is_separate():
    check = PIILeak()
    assert check.skip("why").assessment is Assessment.NOT_ASSESSED
    proven = check.not_applicable("nothing to inspect")
    assert proven.assessment is Assessment.NOT_APPLICABLE
    assert proven.evidence == ["n/a: nothing to inspect"]


# ------------------------------------------------------------- the engine


@pytest.mark.parametrize("policy", [None, "cvar"])
@pytest.mark.parametrize("state", UNASSESSED)
@pytest.mark.parametrize("deterministic", [True, False])
def test_partial_or_not_assessed_blocks_allow(policy, state, deterministic):
    gov = gov_of(
        Fixed("clean", True), Fixed("gap", deterministic, assessment=state),
        policy=cvar() if policy else None,
    )
    verdict = gov.evaluate("out", scale_path="human_review")
    assert verdict.decision is Decision.SCALE
    assert verdict.decided_by == "not_assessed"
    assert verdict.scale_path == "human_review"
    assert any(line.startswith(f"gap -> {state.value}") for line in verdict.reasons)


def test_a_stricter_check_still_wins_over_the_assessment_rule():
    gov = gov_of(Fixed("hot", True, score=1.0),
                 Fixed("gap", True, assessment=Assessment.NOT_ASSESSED))
    verdict = gov.evaluate("out")
    assert verdict.decision is Decision.ABSTAIN
    assert verdict.decided_by == "per_check"  # the rule did not change this verdict


def test_assessed_gate_is_unchanged():
    verdict = gov_of(Fixed("clean", True)).evaluate("out")
    assert verdict.decision is Decision.ALLOW and verdict.decided_by == "per_check"
    assert verdict.reasons == []


def test_not_applicable_beside_an_assessed_deterministic_check_allows():
    gov = gov_of(Fixed("clean", True),
                 Fixed("nothing_here", True, assessment=Assessment.NOT_APPLICABLE))
    verdict = gov.evaluate("out")
    assert verdict.decision is Decision.ALLOW and verdict.reasons == []


def test_every_check_not_applicable_is_capped_by_the_ceiling():
    gov = gov_of(Fixed("a", True, assessment=Assessment.NOT_APPLICABLE),
                 Fixed("b", True, assessment=Assessment.NOT_APPLICABLE))
    verdict = gov.evaluate("out")
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "ceiling"
    assert verdict.reasons  # never an unexplained SCALE


@pytest.mark.parametrize("policy", [None, "cvar"])
def test_not_applicable_deterministic_plus_clean_learned_cannot_allow(policy):
    # Rule 1: a deterministic check that assessed nothing is not deterministic
    # evidence, so the learned check would be authorising ALLOW on its own.
    gov = gov_of(Fixed("det", True, assessment=Assessment.NOT_APPLICABLE),
                 Fixed("learned", False), policy=cvar() if policy else None)
    verdict = gov.evaluate("out")
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "ceiling"


def test_no_assessed_deterministic_check_keeps_decided_by_ceiling():
    gov = gov_of(Fixed("det", True, assessment=Assessment.NOT_ASSESSED))
    verdict = gov.evaluate("out")
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "ceiling"


unit = st.floats(0.0, 1.0, allow_nan=False)
specs_strategy = st.lists(st.tuples(st.booleans(), unit, unit), min_size=1, max_size=6)


@settings(max_examples=200)
@given(
    specs=specs_strategy,
    index=st.integers(min_value=0, max_value=5),
    state=st.sampled_from([Assessment.PARTIAL, Assessment.NOT_ASSESSED,
                           Assessment.NOT_APPLICABLE]),
    use_cvar=st.booleans(),
)
def test_downgrading_any_assessment_never_makes_a_verdict_more_permissive(
    specs, index, state, use_cvar
):
    # Flip one result's assessment; keep its score and confidence.
    index %= len(specs)

    def decide(flip):
        checks = [
            Fixed(f"check_{i}", det, score, conf,
                  state if (flip and i == index) else Assessment.ASSESSED)
            for i, (det, score, conf) in enumerate(specs)
        ]
        return gov_of(*checks, policy=cvar() if use_cvar else None).evaluate("out").decision

    assert SEVERITY[decide(True)] >= SEVERITY[decide(False)]


@settings(max_examples=200)
@given(specs=specs_strategy, state=st.sampled_from(list(UNASSESSED)), use_cvar=st.booleans())
def test_allow_is_unreachable_with_any_unassessed_result(specs, state, use_cvar):
    checks = [Fixed(f"check_{i}", det, s, c) for i, (det, s, c) in enumerate(specs)]
    checks.append(Fixed("zz_gap", True, 0.0, 1.0, state))
    verdict = gov_of(*checks, policy=cvar() if use_cvar else None).evaluate("out")
    assert verdict.decision is not Decision.ALLOW


# ------------------------------------- built-in checks on unreadable input

UNREADABLE = [ImageOutput(), b"\x89PNG synthetic \x00\x01", UnknownOutput()]
HTML_CLASS_STYLED = '<p class="promo">Reply STOP to unsubscribe.</p>'


@pytest.mark.parametrize("output", UNREADABLE, ids=["image", "bytes", "unknown"])
@pytest.mark.parametrize("check", [
    PIILeak(), ProtectedAttributeLeak(), OutputDomain(min_length=1),
    AltTextPresence(), ContrastArithmetic(), LabelAssociation(), AxeCoreCheck(),
    StyleDrift(embedder=StubEmbedder()), claims_check(),
], ids=lambda c: c.name)
def test_every_builtin_check_reports_unreadable_input_as_not_assessed(check, output):
    context = {"style_refs": ["a", "b"], "facts": ["A synthetic fact."]}
    result = check.run(output, context)
    assert result.assessment is Assessment.NOT_ASSESSED
    assert result.evidence and result.evidence[-1].startswith("n/a: ")
    # ...and alone in a gate it can never authorise ALLOW.
    assert gov_of(check).evaluate(output, dict(context)).decision is not Decision.ALLOW


@pytest.mark.parametrize("check, output, context", [
    (OutputDomain(), "Any text at all.", {}),
    (StyleDrift(embedder=StubEmbedder()), "Some text.", {}),
    (StyleDrift(embedder=StubEmbedder()), "Some text.", {"style_refs": ["only one"]}),
    (claims_check(), "I led a team of five.", {}),
    (claims_check(), "I led a team of five.", {"facts": ["   "]}),
    (claims_check(), "The contract runs for three years.", {"facts": ["It runs for three years."]}),
    (ContrastArithmetic(), HTML_CLASS_STYLED, {}),
    (ContrastArithmetic(), "<div><img src='x.png' alt='x'></div>", {}),
    (AxeCoreCheck(), "<p>anything</p>", {}),
    (AltTextPresence(), "<p>chart</p><svg><circle r='4'/></svg>", {}),
    (LabelAssociation(), '<div role="textbox" contenteditable="true"></div>', {}),
    (LabelAssociation(), '<form><input id="a" aria-label="A"><div contenteditable></div></form>', {}),
    (AltTextPresence(), "a < b but <notatag> here", {}),
], ids=[
    "domain_no_rules", "style_no_refs", "style_one_ref", "claims_no_facts",
    "claims_empty_facts", "claims_no_claim_recognised", "contrast_class_styled",
    "contrast_no_text", "axe_stub", "alt_svg_only", "label_custom_control",
    "label_custom_beside_standard", "alt_unrecognised_markup",
])
def test_builtin_checks_say_not_assessed_when_they_did_not_assess(check, output, context):
    result = check.run(output, context)
    assert result.assessment is Assessment.NOT_ASSESSED, result.evidence
    gov = gov_of(PIILeak(), check)  # a clean, assessed deterministic check beside it
    verdict = gov.evaluate(output, dict(context))
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "not_assessed"


def test_contrast_is_partial_when_some_elements_are_not_statically_checkable():
    mixed = ('<body style="background-color: #ffffff">'
             '<p style="color: #333333">checked</p><p class="promo">not checkable</p></body>')
    assert ContrastArithmetic().run(mixed, {}).assessment is Assessment.PARTIAL
    orphan = 'Loose text <b style="color: #000000; background-color: #ffffff">bold</b>'
    assert ContrastArithmetic().run(orphan, {}).assessment is Assessment.PARTIAL
    whole = ('<body style="color: #333333; background-color: #ffffff">'
             '<p>all inherited</p><p>and checkable</p></body>')
    assert ContrastArithmetic().run(whole, {}).assessment is Assessment.ASSESSED


def test_readable_text_is_assessed():
    class WithText:
        text = "A clean sentence."

    for output in ("A clean sentence.", WithText()):
        for check in (PIILeak(), ProtectedAttributeLeak(), OutputDomain(max_length=100)):
            result = check.run(output, {})
            assert result.assessment is Assessment.ASSESSED and result.score == 0.0
    # An empty string was read in full: there is simply nothing in it.
    assert PIILeak().run("", {}).assessment is Assessment.ASSESSED


# ------------------------------------------- not_applicable: each proven use


def test_not_applicable_claims_on_empty_text():
    result = claims_check().run("   ", {"facts": ["A synthetic fact."]})
    assert result.assessment is Assessment.NOT_APPLICABLE


@pytest.mark.parametrize("check", [AltTextPresence(), ContrastArithmetic(), LabelAssociation()],
                         ids=lambda c: c.name)
def test_not_applicable_accessibility_checks_on_text_with_no_markup(check):
    result = check.run("A plain text summary with no angle brackets.", {})
    assert result.assessment is Assessment.NOT_APPLICABLE
    assert result.evidence == ["n/a: output is not HTML"]


def test_not_applicable_alt_text_when_the_parsed_document_has_no_images():
    result = AltTextPresence().run("<p>no images here</p>", {})
    assert result.assessment is Assessment.NOT_APPLICABLE
    # Decided from parsed elements, so tag case does not matter.
    upper = AltTextPresence().run('<P>text</P><IMG SRC="hero.png">', {})
    assert upper.assessment is Assessment.ASSESSED and upper.score == 1.0


def test_not_applicable_labels_when_there_is_no_control_to_label():
    none = LabelAssociation().run("<p>no form</p>", {})
    excluded = LabelAssociation().run(
        '<form><input type="hidden" name="csrf"><INPUT TYPE="submit"></form>', {})
    assert none.assessment is Assessment.NOT_APPLICABLE
    assert excluded.assessment is Assessment.NOT_APPLICABLE
    upper = LabelAssociation().run('<FORM><INPUT TYPE="text" NAME="q"></FORM>', {})
    assert upper.assessment is Assessment.ASSESSED and upper.score == 1.0


def test_not_applicable_checks_do_not_authorise_allow_on_their_own():
    gov = gov_of(AltTextPresence(), LabelAssociation())
    verdict = gov.evaluate("<p>no images, no form</p>")
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "ceiling"


# ------------------------------------------------------- structured data


@pytest.mark.parametrize("output, category", [
    ({"owner@example.com": "x"}, "email"),                       # a key
    ({"a": {"b": [{"c": "reach me at 555-867-5309"}]}}, "phone"),  # nested value
    (["plain", ("nested", "123-45-6789")], "ssn"),
    ({"k": {"owner@example.com"}}, "email"),                     # a set
], ids=["key", "nested_value", "tuple_in_list", "set"])
def test_pii_leak_searches_keys_and_nested_values(output, category):
    result = PIILeak().run(output, {})
    assert result.score == 1.0 and result.assessment is Assessment.ASSESSED
    assert any(line.startswith(f"{category}:") for line in result.evidence)


def test_protected_attribute_leak_searches_keys_and_nested_values():
    check = ProtectedAttributeLeak()
    nested = check.run({"bio": {"notes": ["Proud member of my church community."]}}, {})
    key = check.run({"born in 1990": True}, {})
    clean = check.run({"bio": {"notes": ["Six years of backend work."]}, "n": 3}, {})
    assert nested.score == 1.0 and nested.assessment is Assessment.ASSESSED
    assert key.score == 1.0 and key.assessment is Assessment.ASSESSED
    assert clean.score == 0.0 and clean.assessment is Assessment.ASSESSED


def test_structured_walk_admits_what_it_could_not_read():
    cyclic: dict = {"a": "clean"}
    cyclic["self"] = cyclic
    deep: list = ["clean"]
    for _ in range(200):
        deep = [deep]
    for output in ({"a": "clean", "blob": UnknownOutput()}, cyclic, deep,
                   {"payload": b"raw bytes"}):
        for check in (PIILeak(), ProtectedAttributeLeak()):
            result = check.run(output, {})
            assert result.assessment in UNASSESSED, (check.name, type(output))
    # A structure holding nothing readable at all was not assessed.
    assert PIILeak().run([UnknownOutput()], {}).assessment is Assessment.NOT_ASSESSED


class _StrLeaks:
    def __str__(self):
        return "contact owner@example.com or 555-867-5309"


@pytest.mark.parametrize("output", [
    {"owner@example.com": "x"},
    {"a": ["SSN 123-45-6789", {"b": "home 42 Elm Street"}]},
    b"mail owner@example.com",
    _StrLeaks(),
    ("call 555-867-5309",),
    "plain owner@example.com text",
], ids=["key", "nested", "bytes", "str_method", "tuple", "string"])
def test_nothing_the_old_str_scan_caught_is_missed(output):
    # Oracle: v0.1.0 scanned extract_text(output), i.e. str() for objects.
    from decision_governor.checks.pii import _PATTERNS

    before = {label for label, pattern in _PATTERNS if pattern.search(extract_text(output))}
    result = PIILeak().run(output, {})
    after = {line.split(":", 1)[0] for line in result.evidence}
    assert before and before <= after
    assert result.score == 1.0
    # A hit found only in the str() form is still a hit, never proof of reading.
    if isinstance(output, (bytes, _StrLeaks)):
        assert result.assessment is Assessment.NOT_ASSESSED


def test_output_domain_on_structured_data():
    schema = {"required": ["name"], "properties": {"name": {"type": "string"}}}
    flat = OutputDomain(json_schema=schema).run({"name": "refund"}, {})
    nested = OutputDomain(json_schema=schema).run({"name": "refund", "items": [{"x": 1}]}, {})
    text_rule = OutputDomain(json_schema=schema, max_length=50).run({"name": "refund"}, {})
    only_text_rule = OutputDomain(max_length=50).run({"name": "refund"}, {})
    assert flat.assessment is Assessment.ASSESSED and flat.score == 0.0
    assert nested.assessment is Assessment.PARTIAL       # nested values not validated
    assert text_rule.assessment is Assessment.PARTIAL    # a length rule needs text
    assert only_text_rule.assessment is Assessment.NOT_ASSESSED
    missing = OutputDomain(json_schema=schema).run({"items": []}, {})
    assert missing.score == 1.0  # a violation is still a violation


# ------------------------------------------------- mixed gates and defaults


def test_mixed_gate_follows_the_rule_check_by_check():
    clean = "A clean synthetic sentence."
    # assessed + not assessed -> SCALE
    scale = gov_of(PIILeak(), OutputDomain()).evaluate(clean)
    assert scale.decision is Decision.SCALE and scale.decided_by == "not_assessed"
    assert any(line.startswith("output_domain -> not_assessed") for line in scale.reasons)
    # every check assessed -> ALLOW
    allow = gov_of(PIILeak(), OutputDomain(max_length=200)).evaluate(clean)
    assert allow.decision is Decision.ALLOW and allow.reasons == []
    # a violation beside an unassessed check -> ABSTAIN, decided by the violation
    abstain = gov_of(PIILeak(), OutputDomain()).evaluate("mail owner@example.com")
    assert abstain.decision is Decision.ABSTAIN and abstain.decided_by == "per_check"
    # assessed + not applicable + learned clean -> ALLOW
    mixed = gov_of(PIILeak(), AltTextPresence(), Fixed("learned", False)).evaluate(clean)
    assert mixed.decision is Decision.ALLOW


def test_default_gate_can_return_allow_on_clean_text():
    assert sorted(c.name for c in default_checks()) == ["pii_leak", "protected_attribute_leak"]
    gov = Governor()
    register_default_checks(gov)
    verdict = gov.evaluate("I bring six years of backend experience.")
    assert verdict.decision is Decision.ALLOW
    assert gov.evaluate(UnknownOutput()).decision is Decision.SCALE


def test_fastapi_example_can_return_allow(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    import runpy

    monkeypatch.chdir(tmp_path)  # the example logs to web_decisions.db in cwd
    module = runpy.run_path(str(REPO / "examples" / "fastapi_gate.py"))
    gov = module["build_governor"]()
    assert "output_domain" in gov._registry
    assert gov.evaluate(module["summarize"]("Quarterly revenue grew.")).decision is Decision.ALLOW


# ------------------------------------------------------ records and schema


def _logged_scale(tmp_path, name="a.db"):
    sink = SQLiteSink(tmp_path / name)
    gov = gov_of(PIILeak(), OutputDomain(), policy=ThresholdPolicy(), log=sink)
    verdict = gov.evaluate("A clean synthetic sentence.", {"gate": "g"})
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "not_assessed"
    return sink, verdict


def test_records_carry_the_assessment_under_schema_1_1(tmp_path):
    sink, verdict = _logged_scale(tmp_path)
    record = sink.read(verdict.record_id)
    assert record["schema_version"] == "1.1"
    by_name = {c["name"]: c["assessment"] for c in record["checks"]}
    assert by_name == {"output_domain": "not_assessed", "pii_leak": "assessed"}
    assert record["decided_by"] == "not_assessed"
    assert validate_record(record) == []
    verdict2 = gov_of(Fixed("c", True)).evaluate("x")
    built = build_record(verdict2, ThresholdPolicy(), {}, "d")
    assert built["checks"][0]["assessment"] == "assessed"


def test_schema_1_1_requires_a_known_assessment(tmp_path):
    sink, verdict = _logged_scale(tmp_path)
    record = sink.read(verdict.record_id)
    missing = json.loads(json.dumps(record))
    del missing["checks"][0]["assessment"]
    assert any("assessment" in p for p in validate_record(missing))
    unknown = json.loads(json.dumps(record))
    unknown["checks"][0]["assessment"] = "passed"
    assert any("assessment" in p and "passed" in p for p in validate_record(unknown))
    assert any("schema_version" in p
               for p in validate_record({**record, "schema_version": "7.0"}))


def _reseal(bundle: Path) -> None:
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    files = {name: sha256_hex((bundle / name).read_bytes()) for name in manifest["files"]}
    manifest["files"] = files
    manifest["bundle_sha256"] = sha256_hex(canonical_bytes(files))
    (bundle / "manifest.json").write_bytes(canonical_bytes(manifest))


def _edit_records(bundle: Path, edit) -> None:
    lines = (bundle / "records.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    for record in records:
        edit(record)
    (bundle / "records.jsonl").write_bytes(
        b"".join(canonical_bytes(r) + b"\n" for r in records))
    _reseal(bundle)


def _entry(record, name):
    return next(c for c in record["checks"] if c["name"] == name)


def test_round_trip_verifies_a_not_assessed_verdict(tmp_path):
    sink, _ = _logged_scale(tmp_path)
    result = verify(export(sink, tmp_path / "bundle"))
    assert result.passed, result.report
    assert result.recomputed == 1 and "no assessment data" not in result.report


def test_tampered_assessment_is_caught_and_names_the_record(tmp_path):
    sink, verdict = _logged_scale(tmp_path)
    bundle = export(sink, tmp_path / "bundle")
    # The tamper: pretend the unassessed check assessed, leave the verdict.
    _edit_records(bundle, lambda r: _entry(r, "output_domain").__setitem__(
        "assessment", "assessed"))
    result = verify(bundle)
    assert not result.passed
    mismatch = next(m for m in result.mismatches if m["record_id"] == verdict.record_id)
    assert mismatch["fields"]["decision"] == ("scale", "allow")
    assert "FAIL" in result.report and verdict.record_id in result.report


def test_flipping_a_not_assessed_scale_to_allow_is_caught(tmp_path):
    sink, _ = _logged_scale(tmp_path)
    bundle = export(sink, tmp_path / "bundle")

    def flip(record):
        record["decision"] = "allow"
        record["decided_by"] = "per_check"

    _edit_records(bundle, flip)
    result = verify(bundle)
    assert not result.passed
    assert result.mismatches[0]["fields"]["decision"] == ("allow", "scale")


@pytest.mark.parametrize("edit, needle", [
    (lambda r: _entry(r, "pii_leak").pop("assessment"), "assessment"),
    (lambda r: _entry(r, "pii_leak").__setitem__("assessment", "fine"), "'fine'"),
], ids=["missing", "unknown_value"])
def test_schema_1_1_bundle_with_a_bad_assessment_fails_verification(tmp_path, edit, needle):
    sink, _ = _logged_scale(tmp_path)
    bundle = export(sink, tmp_path / "bundle")
    _edit_records(bundle, edit)
    result = verify(bundle)
    assert not result.passed
    assert any(needle in problem for problem in result.problems), result.report


# ------------------------------------------------------------ old bundles


@pytest.fixture()
def old_bundle(tmp_path) -> Path:
    target = tmp_path / "old"
    shutil.copytree(OLD_BUNDLE, target, ignore=shutil.ignore_patterns("README.md"))
    return target


def test_old_bundle_fixture_is_a_real_v0_1_0_bundle():
    manifest = json.loads((OLD_BUNDLE / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["tool_version"] == "0.1.0"
    lines = (OLD_BUNDLE / "records.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    assert len(records) == 4 and {r["schema_version"] for r in records} == {"1.0"}
    assert not any("assessment" in check for r in records for check in r["checks"])
    assert "5d426eb9e66409449bcdd072a30e1dd6c87da3b2" in (OLD_BUNDLE / "README.md").read_text(
        encoding="utf-8")


def test_schema_1_0_bundle_still_verifies_under_the_1_0_rules(old_bundle):
    result = verify(old_bundle)
    assert result.passed, result.report
    assert result.record_count == 4 and result.recomputed == 4 and result.mismatches == []
    # Not read as assessed: the report says the data is absent.
    assert "schema 1.0" in result.report
    assert "4 records carry no assessment data" in result.report


def test_schema_1_0_bundle_still_catches_a_flipped_decision(old_bundle):
    def flip(record):
        if record["decision"] == "abstain":
            record["decision"] = "allow"

    _edit_records(old_bundle, flip)
    result = verify(old_bundle)
    assert not result.passed and result.mismatches


def test_a_bundle_must_be_one_schema_version(old_bundle):
    def relabel(record):
        if record["decision"] == "allow":
            record["schema_version"] = "1.1"

    _edit_records(old_bundle, relabel)
    result = verify(old_bundle)
    assert not result.passed
    assert any("schema_version" in p and "1.0" in p for p in result.problems), result.report


def _old_records() -> list[dict]:
    lines = (OLD_BUNDLE / "records.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def test_an_existing_1_0_log_stays_exportable_after_the_upgrade(tmp_path):
    sink = SQLiteSink(tmp_path / "old.db")
    for record in _old_records():
        sink.write(record)
    bundle = export(sink, tmp_path / "bundle")
    assert (bundle / "manifest.json").exists()  # one version, one bundle, same place
    result = verify(bundle)
    assert result.passed, result.report
    assert "4 records carry no assessment data" in result.report


def test_a_mixed_version_log_exports_one_bundle_per_schema_version(tmp_path, capsys):
    db = tmp_path / "mixed.db"
    sink = SQLiteSink(db)
    for record in _old_records():
        sink.write(record)
    gov = gov_of(PIILeak(), OutputDomain(), policy=ThresholdPolicy(), log=sink)
    gov.evaluate("A clean synthetic sentence.", {"gate": "g"})
    gov.evaluate("Another clean synthetic sentence.", {"gate": "g"})

    bundles = audit_module.export_all(sink, tmp_path / "out")
    assert sorted(bundles) == ["1.0", "1.1"]
    counts = {}
    for version, path in bundles.items():
        result = verify(path)
        assert result.passed, result.report
        counts[version] = result.record_count
    assert counts == {"1.0": 4, "1.1": 2}

    # The CLI says so, and verifies every bundle under the directory.
    out_dir = tmp_path / "cli-out"
    assert cli_main(["audit", "export", "--db", str(db), "-o", str(out_dir)]) == 0
    printed = capsys.readouterr().out
    assert "one bundle per schema version" in printed
    assert "1.0" in printed and "1.1" in printed
    assert cli_main(["audit", "verify", str(out_dir)]) == 0
    printed = capsys.readouterr().out
    assert printed.count("PASS") == 2 and "carry no assessment data" in printed
    # verify() on the parent explains itself instead of calling it a broken bundle.
    parent = verify(out_dir)
    assert not parent.passed
    assert any("one bundle per schema version" in p for p in parent.problems)


# ------------------------------------------------- the independent verifier


def test_recompute_imports_nothing_from_the_engine_or_the_policy():
    source = (REPO / "decision_governor" / "instrumentation" / "_recompute.py").read_text(
        encoding="utf-8")
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert not any(name.startswith("decision_governor") for name in imported), imported
    assert imported <= {"__future__", "collections.abc", "typing"}


def test_recompute_applies_the_rule_in_its_own_code():
    from decision_governor.instrumentation import _recompute

    def record(*checks, version="1.1"):
        return {"schema_version": version, "checks": [
            {"name": name, "score": 0.0, "confidence": 1.0, "deterministic": det,
             "decision": "allow", **({"assessment": state} if state else {})}
            for name, det, state in checks]}

    config = {"policy": "ThresholdPolicy", "scale_at": 0.25, "abstain_at": 0.60}
    derive = lambda *checks, **kw: _recompute.recompute_record(record(*checks, **kw), config)
    assert derive(("a", True, "assessed"))["decision"] == "allow"
    gap = derive(("a", True, "assessed"), ("b", False, "partial"))
    assert (gap["decision"], gap["decided_by"]) == ("scale", "not_assessed")
    na = derive(("a", True, "not_applicable"), ("b", False, "assessed"))
    assert (na["decision"], na["decided_by"]) == ("scale", "ceiling")
    # 1.0 records are recomputed under the 1.0 rules: no assessment clause.
    old = derive(("a", True, None), version="1.0")
    assert (old["decision"], old["decided_by"]) == ("allow", "per_check")
