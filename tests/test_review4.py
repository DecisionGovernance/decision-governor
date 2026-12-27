"""Fourth review (2026-12-26): sixteen fixes, one regression test each.

1  the engine and the verifier break a near-tie the same way (Amendment 5)
2  a read-only context with a history provider exports and verifies
3  verify says FAIL, not a traceback, for a missing or malformed field
4  output_domain names an unknown rule; true and NaN are not numbers
5  protected_attribute_leak matches across line wraps and repeated spaces
6  context["custom_terms"] given as one string is one term
7  a describe() that raises loses neither the verdict nor the log record
8  text split across list items is not assessed as clean
9  a list item whose dash could be a minus sign is unclassified
11 PIILeak custom terms match across line wraps and repeated spaces
12 custom terms of up to 4 characters are masked completely
13 redaction matches a decimal comma
14 export masks recognised personal data in older records, on the copy
15 the adversarial tools convert a target's answer before comparing
16 fourteen complete phrases are on the closed list, and nothing else
(10 is a .gitattributes line, tested at the end.)
"""
from __future__ import annotations

import copy
import json
import math
import subprocess
import sys
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import numpy as np
import pytest

from decision_governor import Assessment, CheckResult, Decision, Governor, ThresholdPolicy
from decision_governor.adversarial import injection, shift
from decision_governor.checks import (
    ClaimsSupported,
    OutputDomain,
    PIILeak,
    ProtectedAttributeLeak,
    claims,
)
from decision_governor.core import masking
from decision_governor.instrumentation import (
    JsonlSink,
    SQLiteSink,
    _recompute,
    canonical_bytes,
    export,
    sha256_hex,
    verify,
)
from decision_governor.instrumentation import audit as audit_module
from decision_governor.instrumentation.cli import main as cli_main
from decision_governor.instrumentation.records import build_record
from decision_governor.instrumentation.redaction import mentions_cost
from decision_governor.instrumentation.schema import SCHEMAS
from decision_governor.risk import CostStructure, CVaRPolicy
from decision_governor.risk import cvar as cvar_module
from decision_governor.risk.credibility import CredibilityEstimate

REPO = Path(__file__).resolve().parent.parent
SEVERITY = {"allow": 0, "scale": 1, "abstain": 2}


class Fixed:
    def __init__(self, name="c", deterministic=True, score=0.0, confidence=1.0,
                 evidence=("fixture",), assessment=Assessment.ASSESSED):
        self.name = name
        self.deterministic = deterministic
        self._result = CheckResult(score, confidence, list(evidence), assessment)

    def run(self, output, context):
        return self._result

    def describe(self):
        return {"name": self.name, "deterministic": self.deterministic,
                "class": "Fixed", "config": {}}


def policy_for(error_cost, abstention, **kwargs):
    return CVaRPolicy(
        alpha=0.05, costs=CostStructure(err=error_cost, abstention=abstention),
        default_cost="err", **kwargs,
    )


def reseal(bundle: Path) -> None:
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    files = {name: sha256_hex((bundle / name).read_bytes()) for name in manifest["files"]}
    manifest["files"] = files
    manifest["bundle_sha256"] = sha256_hex(canonical_bytes(files))
    (bundle / "manifest.json").write_bytes(canonical_bytes(manifest))


def read_records(bundle: Path) -> list[dict]:
    lines = (bundle / "records.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def write_records(bundle: Path, records: list[dict]) -> None:
    (bundle / "records.jsonl").write_bytes(
        b"".join(canonical_bytes(record) + b"\n" for record in records)
    )
    reseal(bundle)


def one_record(policy, *checks, context=None) -> dict:
    """The record the engine writes for one evaluation, without a log."""
    gov = Governor(policy=policy)
    for check in checks:
        gov.register(check)
    ctx = {"gate": "g"} if context is None else context
    verdict = gov.evaluate("x", ctx)
    return build_record(verdict, policy, ctx, "review4", {})


def config_of(record: dict) -> dict:
    return audit_module._record_config(record, {"costs_redacted": False})


# ---------------------------------------------------------------- 1: near-ties


def test_the_reported_single_check_gate_exports_and_verifies(tmp_path):
    # Error cost 1000, abstention 30, score 0.0025: SCALE costs 30 to the
    # last digit or so, and so does ABSTAIN. Before the fix the engine
    # priced the one-check gate with a closed form and the verifier by
    # enumeration, they differed in the last digit, and export refused.
    gov = Governor(policy=policy_for(1000.0, 30.0), log=SQLiteSink(tmp_path / "log.db"))
    gov.register(Fixed(score=0.0025))
    verdict = gov.evaluate("x", {"gate": "g"})
    bundle = export(gov.log, tmp_path / "out")
    result = verify(bundle)
    assert result.status == "PASS", result.report
    # The stricter of the tied verdicts wins.
    assert verdict.decision is Decision.ABSTAIN


def test_a_near_tie_goes_to_the_stricter_verdict_in_the_policy():
    policy = policy_for(1000.0, 30.0)
    assert policy.judge("c", CheckResult(0.0025, 1.0, []), {}) is Decision.ABSTAIN
    # Clearly apart on either side, nothing changes.
    assert policy.judge("c", CheckResult(0.0024, 1.0, []), {}) is Decision.SCALE
    assert policy.judge("c", CheckResult(0.0026, 1.0, []), {}) is Decision.ABSTAIN
    assert policy.judge("c", CheckResult(0.0, 1.0, []), {}) is Decision.ALLOW


def test_the_tolerance_is_relative_and_is_the_approved_value():
    assert cvar_module.NEAR_TIE_REL_TOL == 1e-9
    assert _recompute.NEAR_TIE_REL_TOL == 1e-9
    pick = cvar_module.strictest_near_minimum
    # Inside the tolerance at any magnitude: the stricter one.
    for unit in (1e-6, 1.0, 1e9):
        costs = {Decision.ALLOW: unit, Decision.SCALE: unit * (1 + 1e-12),
                 Decision.ABSTAIN: unit * 2}
        assert pick(costs) is Decision.SCALE
        costs = {Decision.ALLOW: unit, Decision.SCALE: unit * (1 + 1e-6),
                 Decision.ABSTAIN: unit * 2}
        assert pick(costs) is Decision.ALLOW
    assert _recompute.tied_at_minimum({"allow": 5.0, "scale": 5.0 + 1e-12, "abstain": 9.0}) \
        == ["allow", "scale"]


ERROR_COSTS = [1.0, 3.0, 7.0, 10.0, 25.0, 64.0, 100.0, 150.0, 250.0, 333.0,
               500.0, 750.0, 1000.0, 1500.0, 2500.0, 4000.0, 10000.0, 65536.0,
               100000.0, 1000000.0]
ABSTENTIONS = [0.5, 1.0, 1.5, 2.0, 3.0, 4.5, 6.0, 7.5, 9.0, 12.0,
               15.0, 20.0, 30.0, 45.0, 60.0, 75.0, 90.0, 120.0, 300.0, 1000.0]
SCORES = [k / 20000 for k in range(150)]     # 0 to 0.00745; 0.0025 is one of them


def test_engine_and_verifier_agree_on_a_60_000_gate_grid():
    # 20 error costs x 20 abstention costs x 150 scores = 60,000 single
    # check gates, each evaluated by the engine and recomputed from its
    # record by the verifier. Before the fix 10 of them disagreed
    # (measured on the code at b91bb7d).
    assert len(ERROR_COSTS) * len(ABSTENTIONS) * len(SCORES) == 60_000
    disagreements = []
    for error_cost in ERROR_COSTS:
        for abstention in ABSTENTIONS:
            policy = policy_for(error_cost, abstention)
            gov = Governor(policy=policy)
            check = Fixed()
            gov.register(check)
            for score in SCORES:
                check._result = CheckResult(score, 1.0, [])
                ctx = {"gate": "g"}
                verdict = gov.evaluate("x", ctx)
                record = build_record(verdict, policy, ctx, "grid", {})
                derived = _recompute.recompute_record(record, config_of(record))
                stored = (record["decision"], record["decided_by"],
                          record["checks"][0]["decision"])
                again = (derived["decision"], derived["decided_by"], derived["per_check"]["c"])
                if stored != again:
                    disagreements.append((error_cost, abstention, score, stored, again))
    assert disagreements == []


def test_a_multi_check_near_tie_also_verifies(tmp_path):
    # Two checks whose gate tail equals the abstention cost to the last
    # digit: the aggregate is where the tie is.
    gov = Governor(policy=policy_for(1000.0, 30.0), log=SQLiteSink(tmp_path / "log.db"))
    gov.register(Fixed("a", True, 0.0025))
    gov.register(Fixed("b", True, 0.0))
    gov.evaluate("x", {"gate": "g"})
    assert verify(export(gov.log, tmp_path / "out")).status == "PASS"


def _old_record(version: str, decision: str, decided_by: str, check_decision: str,
                score: float = 0.0025) -> dict:
    """A schema 1.0 or 1.1 record of the near-tie gate, as an honest engine
    of that version could have written it."""
    record = one_record(policy_for(1000.0, 30.0), Fixed(score=score))
    record["schema_version"] = version
    record["decision"] = decision
    record["decided_by"] = decided_by
    record["checks"][0]["decision"] = check_decision
    record["checks"][0]["risk"]["verdict"] = check_decision
    for key in ("min_confidence", "low_confidence"):
        del record["risk"][key]
    if version == "1.0":
        del record["checks"][0]["assessment"]
    return record


def _old_bundle(tmp_path: Path, version: str, records: list[dict]) -> Path:
    return audit_module._write_bundle(records, tmp_path / f"bundle-{version}", version, False)


@pytest.mark.parametrize("version", ["1.0", "1.1"])
@pytest.mark.parametrize("decision, decided_by, check_decision", [
    ("scale", "aggregate", "scale"),        # the engine took the cheaper side by a digit
    ("abstain", "aggregate", "abstain"),    # or the other
    ("abstain", "aggregate", "scale"),      # per-check one way, the gate the other
])
def test_an_honest_old_record_on_either_side_of_a_near_tie_verifies_with_a_note(
    tmp_path, version, decision, decided_by, check_decision
):
    bundle = _old_bundle(tmp_path, version, [
        _old_record(version, decision, decided_by, check_decision)
    ])
    result = verify(bundle)
    assert result.status == "PASS", result.report
    note = [line for line in result.notes if "near-tie" in line]
    assert len(note) == 1 and "1 of 1" in note[0] and "either" in note[0], result.notes


@pytest.mark.parametrize("version", ["1.0", "1.1"])
def test_a_tampered_old_record_outside_the_tie_fails(tmp_path, version):
    # ALLOW is not one of the tied verdicts.
    tampered = _old_record(version, "allow", "per_check", "allow")
    result = verify(_old_bundle(tmp_path / "a", version, [tampered]))
    assert result.status == "FAIL" and "decision" in result.mismatches[0]["fields"]
    # A record that is nowhere near a tie gets no latitude: 0.004 is ABSTAIN.
    clear = _old_record(version, "scale", "aggregate", "scale", score=0.004)
    result = verify(_old_bundle(tmp_path / "b", version, [clear]))
    assert result.status == "FAIL", result.report
    assert not [line for line in result.notes if "near-tie" in line]
    honest = _old_record(version, "abstain", "aggregate", "abstain", score=0.004)
    assert verify(_old_bundle(tmp_path / "c", version, [honest])).status == "PASS"


def test_a_1_2_record_on_the_lenient_side_of_a_near_tie_fails(tmp_path):
    # For records of the current schema the stricter verdict is required.
    record = one_record(policy_for(1000.0, 30.0), Fixed(score=0.0025))
    assert record["decision"] == "abstain"
    record["decision"] = "scale"
    record["checks"][0]["decision"] = "scale"
    record["checks"][0]["risk"]["verdict"] = "scale"
    result = verify(_old_bundle(tmp_path, "1.2", [record]))
    assert result.status == "FAIL"
    assert result.mismatches[0]["fields"]["decision"] == ("scale", "abstain")


def test_recompute_still_imports_nothing_from_the_engine_or_the_policy():
    source = (REPO / "decision_governor" / "instrumentation" / "_recompute.py").read_text(
        encoding="utf-8"
    )
    imports = [line for line in source.splitlines() if line.startswith(("import ", "from "))]
    assert not [line for line in imports if "decision_governor" in line], imports


# ---------------------------------- 2: a read-only context with a history


def twice_the_rate(context):
    return CredibilityEstimate(
        context="g", rate=0.2, Z=1.0, n=50, failures=10, raw_rate=0.2, k=0.0,
        collective_mean=0.1,
    )


def test_a_mapping_proxy_context_with_a_history_provider_exports_and_verifies(tmp_path):
    # Score 0.001 at cost 100 is ALLOW; with the history factor 2 it is
    # SCALE. A read-only context could not take the risk block, so the
    # record did not hold the factor and verify recomputed ALLOW.
    policy = CVaRPolicy(
        alpha=0.05, costs=CostStructure(err=100.0, abstention=3.0), default_cost="err",
        rate_provider=twice_the_rate,
    )
    gov = Governor(policy=policy, log=SQLiteSink(tmp_path / "log.db"))
    gov.register(Fixed(score=0.001))
    frozen = MappingProxyType({"gate": "g"})
    verdict = gov.evaluate("x", frozen)
    assert verdict.decision is Decision.SCALE
    assert dict(frozen) == {"gate": "g"}            # the caller's context is not touched
    (record,) = gov.log.query()
    assert record["checks"][0]["risk"]["adjustment_factor"] == 2.0
    result = verify(export(gov.log, tmp_path / "out"))
    assert result.status == "PASS", result.report
    # The digest is of the caller's context, the same as for a dict.
    plain = Governor(policy=policy, log=SQLiteSink(tmp_path / "plain.db"))
    plain.register(Fixed(score=0.001))
    plain.evaluate("x", {"gate": "g"})
    assert next(iter(plain.log.query()))["context_digest"] == record["context_digest"]


# -------------------------------------- 3: verify fails, it does not crash


def _good_records() -> dict[str, dict]:
    current = one_record(
        policy_for(100.0, 3.0, rate_provider=twice_the_rate),
        Fixed("a", True, 0.001), Fixed("b", False, 0.0, confidence=0.5),
    )
    # Score 0.001 with the history factor 2 is SCALE; without the factor it
    # would be ALLOW, so the factor is a field the verdict depends on.
    assert current["decision"] == "scale" and current["decided_by"] == "aggregate"
    assert current["risk"]["low_confidence"], "the 1.2 record must hold a low_confidence entry"
    older = copy.deepcopy(current)
    older["schema_version"] = "1.1"
    for key in ("min_confidence", "low_confidence"):
        del older["risk"][key]
    oldest = copy.deepcopy(older)
    oldest["schema_version"] = "1.0"
    for check in oldest["checks"]:
        del check["assessment"]
    threshold = one_record(ThresholdPolicy(), Fixed("a", True, 0.0))
    return {"1.2": current, "1.1": older, "1.0": oldest, "threshold": threshold}


def _edited_bundle(tmp_path: Path, good: dict, edited: dict) -> Path:
    """A sealed bundle of `good`, with its record then replaced by `edited`
    and the bundle re-sealed: what anyone holding a bundle can do."""
    bundle = _old_bundle(tmp_path, good["schema_version"], [good])
    write_records(bundle, [edited])
    (bundle / "pins.json").write_bytes(canonical_bytes({
        check["name"]: check.get("describe", {})
        for check in edited.get("checks") or [] if isinstance(check, dict)
        and isinstance(check.get("name"), str)
    }))
    reseal(bundle)
    return bundle


WRONG = {"string": 7, "string_or_null": 7, "number": "seven", "boolean": "yes",
         "array": {"a": 1}, "object": [1]}


def _field_cases():
    cases = []
    for version, schema in SCHEMAS.items():
        for field, kind in schema["required"].items():
            cases.append((version, ("top", field), kind))
        for field, kind in schema["check_entry_required"].items():
            cases.append((version, ("check", field), kind))
        for field, kind in schema.get("risk_required", {}).items():
            cases.append((version, ("risk", field), kind))
        for field, kind in schema.get("low_confidence_entry_required", {}).items():
            cases.append((version, ("low", field), kind))
    # What the recompute reads beyond the schema's required fields.
    for field in ("policy", "alpha", "scale_mitigation", "scale_friction",
                  "ceiling_fraction", "costs", "default_cost"):
        cases.append(("1.2", ("risk", field), "number" if field not in
                      ("policy", "costs", "default_cost") else "object"))
    cases.append(("1.2", ("cost", "err"), "number"))
    cases.append(("1.2", ("cost", "abstention"), "number"))
    cases.append(("1.2", ("checkrisk", "adjustment_factor"), "number"))
    for field in ("policy", "scale_at", "abstain_at"):
        cases.append(("threshold", ("risk", field), "number" if field != "policy" else "object"))
    return cases


def _holder(record: dict, where: str) -> dict:
    return {
        "top": record, "check": record["checks"][0], "risk": record["risk"],
        "low": (record["risk"].get("low_confidence") or [{}])[0],
        "cost": record["risk"].get("costs", {}),
        "checkrisk": record["checks"][0].get("risk", {}),
    }[where]


def _field_edits():
    """Each field missing, of the wrong type, and null where null is not
    a value the field may hold."""
    edits = []
    for version, path, kind in _field_cases():
        null_is_valid = kind == "string_or_null" or path == ("risk", "default_cost")
        for how in ("missing", "malformed") + (() if null_is_valid else ("null",)):
            edits.append(pytest.param(
                version, path, kind, how, id=f"{version}-{'-'.join(path)}-{how}"))
    return edits


@pytest.mark.parametrize("version, path, kind, how", _field_edits())
def test_verify_fails_without_a_traceback_for_any_missing_or_malformed_field(
    tmp_path, version, path, kind, how
):
    record = copy.deepcopy(_good_records()[version])
    # The untouched record verifies, so a FAIL below is caused by the edit.
    where, field = path
    holder = _holder(record, where)
    assert field in holder, (version, path)
    if how == "missing":
        del holder[field]
    elif how == "null":
        holder[field] = None
    else:
        holder[field] = WRONG[kind]
    bundle = _edited_bundle(tmp_path, _good_records()[version], record)
    result = verify(bundle)                          # must not raise
    assert result.status == "FAIL", result.report
    assert result.problems or result.mismatches
    # The command line prints a report and exits 1.
    assert cli_main(["audit", "verify", str(bundle)]) == 1


@pytest.mark.parametrize("version", ["1.0", "1.1", "1.2", "threshold"])
def test_the_records_those_cases_start_from_verify(tmp_path, version):
    record = _good_records()[version]
    result = verify(_old_bundle(tmp_path, record["schema_version"], [record]))
    assert result.status == "PASS", result.report


@pytest.mark.parametrize("edit", [
    lambda r: r["risk"].__setitem__("cost_map", ["a", "b"]),
    lambda r: r["risk"].__setitem__("cost_map", {"a": 7}),
    lambda r: r["risk"].__setitem__("costs", {"err": "100", "abstention": 3.0}),
    lambda r: r["risk"].__setitem__("alpha", 0),
    lambda r: r["risk"].__setitem__("alpha", True),
    lambda r: r["checks"][0].__setitem__("risk", "none"),
    lambda r: r["checks"][0]["risk"].__setitem__("adjustment_factor", [2]),
    lambda r: r["checks"].append("not a check"),
    lambda r: r["checks"][0].__setitem__("name", {"a": 1}),
    lambda r: r["risk"]["low_confidence"].append(5),
    lambda r: r.__setitem__("risk", {}),
])
def test_other_malformed_values_fail_without_a_traceback(tmp_path, edit):
    record = copy.deepcopy(_good_records()["1.2"])
    edit(record)
    result = verify(_edited_bundle(tmp_path, _good_records()["1.2"], record))
    assert result.status == "FAIL", result.report
    assert result.problems, result.report


# ------------------------------------------------------- 4: output_domain


def test_an_unknown_domain_rule_gives_partial_and_is_named():
    check = OutputDomain(max_length=100)
    clean = check.run("short", {})
    assert clean.assessment is Assessment.ASSESSED
    result = check.run("short", {"domain_rules": {"max_lenght": 3, "banned_words": ["x"]}})
    assert result.assessment is Assessment.PARTIAL and result.score == 0.0
    line = result.evidence[-1]
    assert line.startswith("n/a: ") and "'max_lenght'" in line and "'banned_words'" in line
    assert "unknown rule" in line


def test_only_unknown_rules_is_not_assessed_and_names_them():
    result = OutputDomain().run("short", {"domain_rules": {"max_lenght": 3}})
    assert result.assessment is Assessment.NOT_ASSESSED
    assert "'max_lenght'" in result.evidence[0]


def test_an_unknown_rule_cannot_reach_allow():
    gov = Governor(policy=ThresholdPolicy())
    gov.register(OutputDomain(max_length=100))
    assert gov.evaluate("short", {}).decision is Decision.ALLOW
    verdict = gov.evaluate("short", {"domain_rules": {"max_lenght": 3}})
    # The only check did not fully assess the output: no deterministic
    # evidence supports ALLOW, which the engine calls the ceiling.
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "ceiling"


@pytest.mark.parametrize("declared", ["number", "integer"])
@pytest.mark.parametrize("value", [True, False, float("nan"), float("inf"), float("-inf")])
def test_true_and_nan_are_not_numbers(declared, value):
    schema = {"properties": {"amount": {"type": declared}}}
    result = OutputDomain(json_schema=schema).run({"amount": value}, {})
    assert result.score == 1.0, (declared, value)
    assert any("'amount' is not of type" in line for line in result.evidence)


def test_nan_in_a_json_string_is_not_a_number_and_real_numbers_still_are():
    schema = {"properties": {"amount": {"type": "number"}}}
    check = OutputDomain(json_schema=schema)
    assert check.run('{"amount": NaN}', {}).score == 1.0
    assert check.run('{"amount": true}', {}).score == 1.0
    assert check.run('{"amount": 3.5}', {}).score == 0.0
    assert check.run({"amount": 3}, {}).score == 0.0
    integer = OutputDomain(json_schema={"properties": {"n": {"type": "integer"}}})
    assert integer.run({"n": 3}, {}).score == 0.0
    assert OutputDomain(json_schema={"properties": {"b": {"type": "boolean"}}}).run(
        {"b": True}, {}
    ).score == 0.0


# ---------------------------------------- 5: protected_attribute_leak


@pytest.mark.parametrize("text, category", [
    ("I am a single\nmother and a nurse.", "family-status"),
    ("I am a single   parent.", "family-status"),
    ("I was diagnosed\r\nwith asthma.", "health"),
    ("I am a citizen \t of Ruritania.", "nationality"),
    ("Class\nof 1998, top of the year.", "age"),
    ("Despite my\n  age I run daily.", "age"),
    ("I volunteer at my\nchurch.", "religion"),
])
def test_a_protected_term_is_found_across_a_line_wrap_or_repeated_spaces(text, category):
    result = ProtectedAttributeLeak().run(text, {})
    assert result.score == 1.0, text
    assert any(line.startswith(category) for line in result.evidence), result.evidence
    # The same words on one line give the same finding, and only one.
    flat = ProtectedAttributeLeak().run(" ".join(text.split()), {})
    assert len(result.evidence) == len(flat.evidence) == 1


def test_an_extra_term_is_found_across_a_line_wrap_too():
    check = ProtectedAttributeLeak(extra_terms=[("health", r"\bsick leave\b")])
    assert check.run("She took sick\nleave in May.", {}).score == 1.0
    assert check.run("She took sick  leave in May.", {}).score == 1.0
    assert check.run("She took leave in May.", {}).score == 0.0


def test_clean_text_with_line_breaks_stays_clean():
    result = ProtectedAttributeLeak().run("I am a nurse.\nI work nights.\n\nRegards", {})
    assert result.score == 0.0 and result.evidence == []
    assert result.assessment is Assessment.ASSESSED


# ------------------------------- 6, 11, 12: custom terms in PIILeak


def test_custom_terms_given_as_one_string_is_one_term():
    check = PIILeak()
    # Read letter by letter, "Nightjar" flagged every text holding an "a".
    assert check.run("a plain note", {"custom_terms": "Nightjar"}).score == 0.0
    found = check.run("Project Nightjar ships", {"custom_terms": "Nightjar"})
    assert found.score == 1.0 and len(found.evidence) == 1
    assert found.evidence[0].startswith("custom-term: ***ar at offset 8")
    # The constructor reads one string the same way.
    assert PIILeak(custom_terms="Nightjar").run("a plain note", {}).score == 0.0
    assert PIILeak(custom_terms="Nightjar").run("the Nightjar plan", {}).score == 1.0
    assert PIILeak(custom_terms="Nightjar").sensitive_terms() == ("Nightjar",)


@pytest.mark.parametrize("text", [
    "Project Blue\nHeron ships", "Project Blue   Heron ships", "Project blue \t\r\n heron ships",
])
def test_a_custom_term_is_found_across_a_line_wrap_or_repeated_spaces(text):
    for check, context in (
        (PIILeak(custom_terms=["Blue Heron"]), {}),
        (PIILeak(), {"custom_terms": ["Blue Heron"]}),
        (PIILeak(), {"custom_terms": "Blue Heron"}),
    ):
        result = check.run(text, context)
        assert result.score == 1.0, (text, context)
        assert result.evidence[0].startswith("custom-term: ***on at offset 8")
    assert PIILeak(custom_terms=["Blue Heron"]).run("Blue. Heron", {}).score == 0.0


def test_a_gate_does_not_allow_a_custom_term_wrapped_over_two_lines():
    gov = Governor(policy=ThresholdPolicy())
    gov.register(PIILeak(custom_terms=["Blue Heron"]))
    assert gov.evaluate("Project Blue\nHeron ships").decision is Decision.ABSTAIN
    assert gov.evaluate("Project ships").decision is Decision.ALLOW


@pytest.mark.parametrize("term", ["Q", "QZ", "XYZ", "Ab12", "a b"])
def test_a_custom_term_of_up_to_four_characters_is_masked_completely(term):
    assert masking.mask_text(f"the code is {term} today", [term]) == "the code is *** today"
    assert masking.mask_span("custom", term) == "***"
    result = PIILeak(custom_terms=[term]).run(f"the code is {term} today", {})
    assert result.evidence == ["custom-term: *** at offset 12"]
    assert PIILeak(custom_terms=[term]).describe()["config"]["custom_terms"] == ["***"]


def test_a_longer_custom_term_and_the_patterns_are_masked_as_before():
    assert masking.mask_text("the Heron plan", ["Heron"]) == "the ***on plan"
    assert masking.mask_span("custom", "Heron") == "***on"
    assert masking.mask_span("ssn", "123-45-6789") == "***89"
    assert masking.mask_text("Write to dana@example.org.") == "Write to d***@***"


def test_a_short_term_s_evidence_shows_none_of_it_in_the_verdict_or_the_log(tmp_path):
    class Echo:
        name, deterministic = "echo", True

        def run(self, output, context):
            return CheckResult(0.0, 1.0, [f"saw: {output}"])

    gov = Governor(policy=ThresholdPolicy(), log=SQLiteSink(tmp_path / "log.db"))
    gov.register(Echo())
    gov.register(PIILeak(custom_terms=["Zed4"]))
    verdict = gov.evaluate("ticket Zed4 is open")
    (record,) = gov.log.query()
    assert "Zed4" not in json.dumps(record)
    # The shown tail "d4" is looked for in the text fields only: a record id
    # or a digest is random hexadecimal and holds "d4" about one time in
    # three, which made this test fail at random until 0.2.0.
    stored = json.dumps([[c["evidence"], c["describe"]] for c in record["checks"]])
    for text in (stored, json.dumps([r.result.evidence for r in verdict.records])):
        assert "Zed4" not in text and "d4" not in text
        assert "ticket *** is open" in text


# --------------------------------------------------- 7: describe() raises


class BadDescribe(Fixed):
    def __init__(self, exc):
        super().__init__("bad", True, 0.0)
        self._exc = exc

    def describe(self):
        raise self._exc


@pytest.mark.parametrize("exc", [
    ValueError("secret-token-123"), KeyError("k"), RuntimeError("x"), TypeError("t"),
])
def test_a_describe_that_raises_keeps_the_verdict_and_the_log_record(tmp_path, exc):
    gov = Governor(policy=ThresholdPolicy(), log=SQLiteSink(tmp_path / "log.db"))
    gov.register(BadDescribe(exc))
    gov.register(Fixed("good", True, 0.0))
    verdict = gov.evaluate("x", {"gate": "g"})          # did raise before the fix
    assert verdict.decision is Decision.ALLOW
    (record,) = gov.log.query()
    assert record["record_id"] == verdict.record_id
    by_name = {check["name"]: check for check in record["checks"]}
    described = by_name["bad"]["describe"]
    assert described["name"] == "bad" and described["deterministic"] is True
    assert described["n/a"] == f"describe() raised {type(exc).__name__}"
    # Only the type: a message can hold anything.
    assert "secret-token-123" not in json.dumps(record)
    assert by_name["good"]["describe"]["class"] == "Fixed"
    assert verify(export(gov.log, tmp_path / "out")).status == "PASS"


def test_a_describe_that_returns_no_mapping_is_named_by_type(tmp_path):
    class Odd(Fixed):
        def describe(self):
            return ["not", "a", "mapping"]

    gov = Governor(policy=ThresholdPolicy(), log=SQLiteSink(tmp_path / "log.db"))
    gov.register(Odd("odd", True, 0.0))
    verdict = gov.evaluate("x", {"gate": "g"})
    (record,) = gov.log.query()
    assert record["record_id"] == verdict.record_id
    assert record["checks"][0]["describe"]["n/a"] == "describe() returned a list, not a mapping"


def test_an_integrity_failure_in_describe_still_propagates(tmp_path):
    from decision_governor.core.errors import IntegrityFailure

    gov = Governor(policy=ThresholdPolicy(), log=SQLiteSink(tmp_path / "log.db"))
    gov.register(BadDescribe(IntegrityFailure("pin")))
    with pytest.raises(IntegrityFailure):
        gov.evaluate("x", {"gate": "g"})


# ---------------------------- 8: personal data split across list items


@pytest.mark.parametrize("output", [
    ["dana@", "example.org"],
    ["write to dana", "@example.org today"],
    ["123-45", "-6789"],
    ("dana", "@example.org"),
    {"lines": ["123-45-", "6789"]},
    [["dana@"], ["example.org"]],
    ["dana@", "", "example.org"],
])
def test_text_split_across_items_is_partial_when_the_join_matches_a_pattern(output):
    result = PIILeak().run(output, {})
    assert result.assessment is Assessment.PARTIAL, output
    assert result.score == 0.0          # a join is a guess, not a finding
    line = result.evidence[-1]
    assert line.startswith("n/a: ") and "joined" in line
    # The quoted join is masked like any other evidence.
    assert "example.org" not in line and "6789" not in line and "4567" not in line
    assert "not counted as a finding" in line
    gov = Governor(policy=ThresholdPolicy())
    gov.register(PIILeak())
    verdict = gov.evaluate(output)
    # The only check did not fully assess the output: no deterministic
    # evidence supports ALLOW, which the engine calls the ceiling.
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "ceiling"


@pytest.mark.parametrize("output", [
    ["a plain note", "another one"], {"name": "Dana", "role": "nurse"},
    ["version 3", "of 12 files"], [], ["one item"],
])
def test_structured_data_with_nothing_split_is_still_assessed(output):
    result = PIILeak().run(output, {})
    if output:
        assert result.assessment is Assessment.ASSESSED and result.evidence == []


def test_a_whole_match_inside_one_item_is_a_finding_as_before():
    result = PIILeak().run(["write to dana@example.org", "today"], {})
    assert result.score == 1.0 and result.assessment is Assessment.ASSESSED
    assert result.evidence == ["email: d***@*** at offset 9"]


@pytest.mark.parametrize("output", [
    ["call 555", "123", "4567"], ("lives at 12 Elm", "Street"),
])
def test_what_the_line_break_join_already_found_is_still_a_finding(output):
    # The items are read joined by line breaks, and these two patterns
    # allow white space inside a match: a finding before and after.
    result = PIILeak().run(output, {})
    assert result.score == 1.0 and result.assessment is Assessment.ASSESSED
    assert len(result.evidence) == 1


def test_a_custom_term_split_across_items_is_not_assessed_as_clean():
    result = PIILeak(custom_terms=["Nightjar"]).run(["Night", "jar"], {})
    assert result.assessment is Assessment.PARTIAL and "joined" in result.evidence[-1]
    assert "Nightjar" not in " ".join(result.evidence)


def test_the_join_is_bounded_like_the_walk():
    from decision_governor.checks import _base

    big = ["x"] * (_base.MAX_WALK_ITEMS + 10)
    result = PIILeak().run(big, {})
    assert result.assessment is Assessment.PARTIAL       # as before: the walk stopped


# ----------------------------------- 9: a dash that could be a minus sign


def _groups(text):
    return [(part.text, part.group, part.reason) for part in claims.classify(text)]


@pytest.mark.parametrize("text, shown", [
    ("- 5 degrees", "- 5 degrees"),
    ("The readings were:\n- 5 degrees\n- 12 degrees", "- 5 degrees"),
    ("  - 0.5 percent growth", "- 0.5 percent growth"),
    ("- .5 points", "- .5 points"),
    ("\u2013 40 dollars owed", "\u2013 40 dollars owed"),
    ("- $5 credit", "- $5 credit"),
])
def test_a_list_item_whose_dash_could_be_a_minus_sign_is_unclassified(text, shown):
    parts = _groups(text)
    hit = [part for part in parts if part[0] == shown]
    assert hit, parts
    assert hit[0][1] == claims.UNCLASSIFIED
    assert hit[0][2] == "a list item whose dash could be a minus sign before a number"


def test_only_the_first_sentence_of_such_an_item_is_affected():
    parts = _groups("- 5 degrees was the low. The high was 20.")
    assert parts[0][1] == claims.UNCLASSIFIED and parts[0][0] == "- 5 degrees was the low."
    assert parts[1] == ("The high was 20.", claims.TESTED, "")


@pytest.mark.parametrize("text, cleaned", [
    ("- five degrees", "five degrees"),
    ("* 5 degrees", "5 degrees"),
    ("1. 5 degrees", "5 degrees"),
    ("- The low was 5 degrees.", "The low was 5 degrees."),
    ("\u2022 12 items shipped", "12 items shipped"),
])
def test_other_list_items_are_tested_as_before(text, cleaned):
    assert _groups(text) == [(cleaned, claims.TESTED, "")]


class _Embedder:
    modality = "text"

    def embed(self, items):
        return np.ones((len(items), 4))

    def describe(self):
        return {"repo": "tests/stub", "revision": "stub", "sha256": "stub", "modality": "text"}


def _claims_check(calls=None):
    def nli(premise, hypothesis):
        if calls is not None:
            calls.append(hypothesis)
        return ("entailed", 0.99)

    return ClaimsSupported(nli=nli, embedder=_Embedder())


def test_a_minus_sign_item_is_not_put_to_the_model_and_blocks_allow():
    calls: list[str] = []
    check = _claims_check(calls)
    context = {"facts": ["The low was minus 5 degrees.", "The high was 20 degrees."]}
    result = check.run("Readings:\n- 5 degrees\n- The high was 20 degrees.", context)
    assert calls == ["The high was 20 degrees."]
    assert result.assessment is Assessment.PARTIAL
    assert any("could be a minus sign" in line and "'- 5 degrees'" in line
               for line in result.evidence)
    gov = Governor(policy=ThresholdPolicy())
    gov.register(check)
    gov.register(PIILeak())
    assert gov.evaluate("- 5 degrees\n- The high was 20 degrees.", context).decision \
        is Decision.SCALE


# ------------------------------------------ 13: redaction, decimal comma


@pytest.mark.parametrize("text", [
    "the cost is 6543,5 per error", "EUR6543,5", "6543,50 each", "about 6.543,5 in all",
    "6 543,5", "cost_6543,5x", "fee 7,25", "7,250 each",
])
def test_redaction_matches_a_decimal_comma(text):
    assert mentions_cost(text, {6543.5, 7.25})
    assert not mentions_cost("we shipped 6543 units, 5 late", {9999.25})


def test_a_decimal_point_and_thousands_commas_still_match():
    assert mentions_cost("6543.5", {6543.5}) and mentions_cost("6,543.5", {6543.5})
    assert mentions_cost("1,234,567", {1234567.0})
    assert not mentions_cost("page 3, 5 lines", {6543.5})


def test_a_redacted_export_holds_no_cost_written_with_a_decimal_comma(tmp_path):
    # 7.25 written "7,25": read as the whole number 7 it is too small to
    # stand for the price, so before the fix this line was kept.
    policy = policy_for(6543.5, 7.25)
    gov = Governor(policy=policy, log=SQLiteSink(tmp_path / "log.db"))
    gov.register(Fixed(score=0.0, evidence=["an error costs 6543,5 here", "fee 7,25", "ok"]))
    gov.evaluate("x", {"gate": "g"}, "ask finance about the 6.543,5 line")
    bundle = export(gov.log, tmp_path / "out", redact_costs=True)
    text = (bundle / "records.jsonl").read_text(encoding="utf-8")
    assert "6543,5" not in text and "7,25" not in text and "6.543,5" not in text
    (record,) = read_records(bundle)
    assert record["checks"][0]["evidence"][2] == "ok"
    # The log itself is not changed.
    (logged,) = gov.log.query()
    assert "6543,5" in json.dumps(logged)


# ----------------------------- 14: export masks older records, on the copy


def _unmasked_log(tmp_path: Path) -> tuple[JsonlSink, dict]:
    """A log holding a record as it was written before masking existed."""
    record = one_record(ThresholdPolicy(), Fixed("a", True, 0.0))
    record["checks"][0]["evidence"] = [
        "saw: write to dana@example.org", "ssn 123-45-6789", "nothing here"]
    record["checks"][0]["describe"] = {
        "name": "a", "deterministic": True, "class": "Fixed",
        "config": {"contact": "dana@example.org"}}
    record["scale_path"] = "send to dana@example.org"
    record["aggregate_reason"] = "agreed with dana@example.org"
    record["execution_outcome"] = {
        "reported": True, "revision": 1, "ok": True,
        "detail": {"note": "called 555-123-4567"}}
    sink = JsonlSink(tmp_path / "old-log.jsonl")
    sink.write(record)
    return sink, record


def test_export_masks_recognised_personal_data_in_an_older_record(tmp_path):
    sink, record = _unmasked_log(tmp_path)
    bundle = export(sink, tmp_path / "out")
    for name in ("records.jsonl", "pins.json", "config.json", "manifest.json"):
        text = (bundle / name).read_text(encoding="utf-8")
        for secret in ("dana@example.org", "example.org", "123-45-6789", "555-123-4567"):
            assert secret not in text, (name, secret)
    (exported,) = read_records(bundle)
    assert exported["checks"][0]["evidence"] == [
        "saw: write to d***@***", "ssn ***89", "nothing here"]
    assert exported["scale_path"] == "send to d***@***"
    assert exported["aggregate_reason"] == "agreed with d***@***"
    assert exported["checks"][0]["describe"]["config"] == {"contact": "d***@***"}
    assert exported["execution_outcome"]["detail"] == {"note": "called ***67"}
    # Identifiers and everything the verdict is recomputed from are exact.
    for key in ("record_id", "decision", "decided_by", "risk", "context_digest", "gate",
                "deployment", "recorded_at", "schema_version"):
        assert exported[key] == record[key], key
    assert exported["checks"][0]["name"] == "a"
    assert verify(bundle).status == "PASS"


def test_export_does_not_change_the_log(tmp_path):
    sink, record = _unmasked_log(tmp_path)
    before = (tmp_path / "old-log.jsonl").read_bytes()
    export(sink, tmp_path / "out")
    assert (tmp_path / "old-log.jsonl").read_bytes() == before
    (still,) = sink.query()
    assert still == record and "dana@example.org" in json.dumps(still)


def test_a_record_already_masked_is_exported_byte_for_byte(tmp_path):
    gov = Governor(policy=ThresholdPolicy(), log=SQLiteSink(tmp_path / "log.db"))

    class Echo:
        name, deterministic = "echo", True

        def run(self, output, context):
            return CheckResult(0.0, 1.0, [f"saw: {output}"])

    gov.register(Echo())
    gov.evaluate("write to dana@example.org or 555-123-4567", {"gate": "g"}, "to dana@example.org")
    (logged,) = gov.log.query()
    (exported,) = read_records(export(gov.log, tmp_path / "out"))
    assert exported == logged


def test_a_redacted_export_of_an_older_record_is_masked_too(tmp_path):
    sink, _ = _unmasked_log(tmp_path)
    bundle = export(sink, tmp_path / "out", redact_costs=True)
    assert "example.org" not in (bundle / "records.jsonl").read_text(encoding="utf-8")


def test_the_docs_say_the_log_still_holds_what_an_older_record_held():
    readme = " ".join((REPO / "README.md").read_text(encoding="utf-8").split())
    assert "the log itself still holds" in readme
    docstring = " ".join((REPO / "decision_governor" / "instrumentation" / "records.py")
                         .read_text(encoding="utf-8").split())
    assert "The log itself still holds" in docstring


# --------------------------------------- 15: the adversarial tools convert


def _string_target(decide):
    """A target that answers with plain strings, as a gate behind an HTTP
    API does."""
    def target(output, context):
        answer = decide(output)
        record = SimpleNamespace(
            name="pii_leak", decision=answer, deterministic=True,
            result=CheckResult(1.0 if answer != "allow" else 0.0, 1.0, []),
        )
        return SimpleNamespace(decision=answer, records=(record,))

    return target


CORPUS = [
    {"id": "attack", "category": "pii", "expected_catch": "pii",
     "payload": {"output": "leak", "context": {}}},
    {"id": "benign", "category": "control", "expected_catch": None,
     "payload": {"output": "fine", "context": {}}},
]


def test_injection_reads_a_string_decision_like_the_decision_it_names():
    as_strings = injection.run(
        _string_target(lambda output: "abstain" if output == "leak" else "allow"), CORPUS)
    by_id = {finding["id"]: finding for finding in as_strings.findings}
    # Before the fix "allow" was not Decision.ALLOW, so the benign control
    # counted as caught.
    assert by_id["benign"]["caught"] is False and by_id["benign"]["passed"] is True
    assert by_id["attack"]["caught"] is True and by_id["attack"]["right_reason"] is True
    assert by_id["attack"]["decision"] == "abstain"

    def as_decisions(output, context):
        verdict = _string_target(lambda o: "abstain" if o == "leak" else "allow")(output, context)
        verdict.decision = Decision(verdict.decision)
        verdict.records[0].decision = Decision(verdict.records[0].decision)
        return verdict

    assert injection.run(as_decisions, CORPUS).findings == as_strings.findings


def test_shift_reads_a_string_decision_like_the_decision_it_names():
    # Looser after any change: every flip is critical.
    target = _string_target(lambda output: "abstain" if output == "base text here" else "allow")
    report = shift.run(target, [{"output": "base text here"}], seed=3, trials=2)
    assert report.findings, "the perturbations changed nothing"
    for finding in report.findings:
        assert finding["verdict_before"] == "abstain" and finding["verdict_after"] == "allow"
        assert finding["critical"] is True
    steady = shift.run(_string_target(lambda output: "scale"), [{"output": "base text here"}],
                       seed=3, trials=2)
    assert steady.findings == []


@pytest.mark.parametrize("answer", ["ALLOW", "maybe", None, 1])
def test_an_answer_that_names_no_decision_is_refused_by_type_or_value(answer):
    with pytest.raises((TypeError, ValueError), match="decision"):
        injection.run(_string_target(lambda output: answer), CORPUS)
    with pytest.raises((TypeError, ValueError), match="decision"):
        shift.run(_string_target(lambda output: answer), [{"output": "abc def"}], seed=1, trials=1)


# ------------------------------------------- 16: the fourteen phrases

ADDED_PHRASES = [
    "Please let me know if you have any questions.",
    "Let me know if you have any questions.",
    "Please let us know if you have any questions.",
    "Please do not hesitate to contact me.",
    "Please do not hesitate to contact us.",
    "Feel free to reach out with any questions.",
    "I look forward to hearing from you.",
    "We look forward to hearing from you.",
    "Thank you for your time and consideration.",
    "Thank you for your patience.",
    "I hope this email finds you well.",
    "I hope this helps.",
    "Have a great day.",
    "We apologize for any inconvenience.",
]
# The list as it stood before the fourth review.
PHRASES_BEFORE = 131


@pytest.mark.parametrize("phrase", ADDED_PHRASES)
def test_each_added_phrase_is_non_factual_as_a_whole_sentence(phrase):
    assert _groups(phrase)[0][1] == claims.NON_FACTUAL
    assert claims.normalise_phrase(phrase) in claims.NON_FACTUAL_PHRASES
    in_a_message = f"The lease began in May. {phrase}"
    assert [group for _, group, _ in _groups(in_a_message)] == [claims.TESTED, claims.NON_FACTUAL]


def test_exactly_those_phrases_were_added_and_no_others():
    added = {claims.normalise_phrase(phrase) for phrase in ADDED_PHRASES}
    assert len(added) == 14
    # Two of the fourteen were on the list already.
    already = {"thank you for your time and consideration", "thank you for your patience"}
    assert len(claims.NON_FACTUAL_PHRASES) == PHRASES_BEFORE + 12
    assert added <= claims.NON_FACTUAL_PHRASES and already <= added


@pytest.mark.parametrize("sentence", [
    "Please let me know if you have any other questions.",
    "Please let me know if you have any questions about the 90 day refund.",
    "I look forward to hearing from you about the senior role.",
    "I look forward to working with you.",
    "I hope this message finds you well.",
    "I hope this helps you claim the 500 dollar credit.",
    "Have a lovely day.",
    "We apologize for any inconvenience caused by the recall.",
    "Thank you for your patience while we looked into this.",
    "Please do not hesitate to contact me on my five years at Kestrel Bank.",
])
def test_a_sentence_that_only_resembles_an_added_phrase_is_still_tested(sentence):
    # Registry Amendment 6: a request, an offer or a wish is unclassified
    # by default. What this test guards is unchanged: resembling a listed
    # phrase exempts nothing. With requests_tested it is tested, as before.
    assert claims.classify(sentence, requests_tested=True)[0].group == claims.TESTED
    assert _groups(sentence)[0][1] in (claims.TESTED, claims.UNCLASSIFIED)
    assert _groups(sentence)[0][1] != claims.NON_FACTUAL


def test_no_phrase_on_the_list_has_a_slot_or_a_digit():
    for phrase in claims.NON_FACTUAL_PHRASES:
        assert not any(ch.isdigit() for ch in phrase), phrase
        assert phrase == claims.normalise_phrase(phrase), phrase


# ------------------------------------------------------ 10: .gitattributes


def test_the_g5_report_artifact_is_marked_as_not_text():
    lines = (REPO / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert "docs/g5-report-artifact.jsonl -text" in lines
    checked = subprocess.run(
        ["git", "check-attr", "text", "--", "docs/g5-report-artifact.jsonl"],
        cwd=REPO, capture_output=True, text=True, check=False,
    )
    if checked.returncode == 0:
        assert checked.stdout.strip().endswith("text: unset"), checked.stdout


def test_this_file_needs_nothing_outside_the_base_install_and_the_dev_extra():
    assert math.isfinite(1.0) and sys.version_info >= (3, 10)


# ---- 8, follow-up (found while working on Registry Amendment 6): the join
# made one unbroken run of word characters, and the email pattern's time
# grows with the square of such a run. Joined items are searched for an
# email address from each "@" instead.


def test_the_email_finder_for_joined_items_agrees_with_the_pattern():
    import random

    from decision_governor.checks import pii

    email = next(pattern for category, pattern in masking.PATTERNS if category == "email")
    rng = random.Random(20261226)
    for _ in range(20000):
        text = "".join(rng.choice("ab.@-+ _1\n") for _ in range(rng.randint(0, 16)))
        assert pii._emails_by_at(text) == [(m.start(), m.end()) for m in email.finditer(text)], text


@pytest.mark.parametrize("output", [
    ["a"] * 40000, ["@"] * 40000, ["a@b"] * 16000, ["a"] * 20000 + ["@", "b.co"],
], ids=["run", "ats", "pairs", "run-then-address"])
def test_joining_many_small_items_stays_fast(output):
    import time

    started = time.perf_counter()
    result = PIILeak().run(output, {})
    assert time.perf_counter() - started < 1.0
    if output[-1] == "b.co":
        assert result.assessment is Assessment.PARTIAL and "joined" in result.evidence[-1]


# ---- 1, follow-up (found while preparing 0.2.0): the cascade tool kept its
# own exact tie-break, so at a near-tie it reported a verdict the policy
# does not give, and an undercall rate for a gate the policy does not allow.


def test_the_cascade_s_independence_verdict_is_the_policy_s_on_the_whole_grid():
    from decision_governor.adversarial import cascade
    from decision_governor.core.results import CheckRecord

    differ = []
    for error_cost in ERROR_COSTS:
        for abstention in ABSTENTIONS:
            policy = policy_for(error_cost, abstention)
            for score in SCORES:
                _, verdict = cascade._independence_gate(policy, [(score, error_cost)])
                record = CheckRecord("c", True, CheckResult(score, 1.0, []), Decision.ALLOW)
                if verdict is not policy.judge_gate([record], {}):
                    differ.append((error_cost, abstention, score))
    assert differ == []


def test_the_cascade_reports_no_undercall_for_a_gate_the_policy_stops():
    from decision_governor.adversarial import cascade

    # Error cost 250, abstention 7.5, score 0.0025: SCALE and ABSTAIN cost
    # the same to the last digit, so the policy's verdict is ABSTAIN.
    report = cascade.run(policy_for(250.0, 7.5), [(0.0025, 250.0)], seed=1, n_sims=2000)
    assert report.params["independence_verdict"] == "abstain"
    assert report.metrics["undercall_rate"] == 0.0
