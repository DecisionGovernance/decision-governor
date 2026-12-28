"""Two last fixes before 0.2.0.

1. Registering a second check under a name already in use replaced the
   first without a word, so a failing check could vanish and the gate
   return ALLOW. register() now refuses it (DuplicateCheck) unless the
   caller says replace=True. The same hole in the verifier, a record
   holding two entries of one name, is closed too.
2. A built-in check that cannot run because the optional model packages
   are not installed says so in fixed words, in its evidence and in the
   warning: which check, and the command that installs them.
"""
from __future__ import annotations

import inspect
import json
import sys
import warnings
from pathlib import Path

import pytest

import decision_governor
from decision_governor import (
    Assessment,
    CheckResult,
    Decision,
    Governor,
    GovernorError,
    ThresholdPolicy,
    gate,
)
from decision_governor.checks import (
    ClaimsSupported,
    PIILeak,
    StyleDrift,
    _models,
    register_default_checks,
)
from decision_governor.core import errors
from decision_governor.instrumentation import (
    SQLiteSink,
    canonical_bytes,
    export,
    sha256_hex,
    verify,
)
from decision_governor.instrumentation import audit as audit_module
from decision_governor.instrumentation.records import build_record
from decision_governor.integrations.llm_judge import LLMJudgeCheck, OpenAICompatibleProvider
from decision_governor.risk import CostStructure, CVaRPolicy

INSTALL = 'pip install "decision-governor[llm]"'


class Fixed:
    def __init__(self, name, deterministic=True, score=0.0):
        self.name = name
        self.deterministic = deterministic
        self._result = CheckResult(score, 1.0, [f"{name} said {score}"])

    def run(self, output, context):
        return self._result


# ------------------------------------------------- 1: one name, one check


def test_a_second_check_under_a_name_in_use_is_refused_and_the_first_stays():
    gov = Governor(policy=ThresholdPolicy())
    failing = Fixed("rules", score=1.0)
    gov.register(failing)
    assert gov.evaluate("x").decision is Decision.ABSTAIN
    # Before the fix this replaced the failing check, and the gate allowed.
    with pytest.raises(decision_governor.DuplicateCheck) as raised:
        gov.register(Fixed("rules", score=0.0))
    assert gov.evaluate("x").decision is Decision.ABSTAIN
    message = str(raised.value)
    assert "'rules'" in message and "replace=True" in message
    assert isinstance(raised.value, GovernorError)
    assert raised.value.name == "rules"


def test_registering_the_same_object_twice_is_harmless():
    gov = Governor(policy=ThresholdPolicy())
    check = Fixed("rules", score=1.0)
    gov.register(check)
    gov.register(check)
    verdict = gov.evaluate("x")
    assert verdict.decision is Decision.ABSTAIN and len(verdict.records) == 1


def test_replacing_is_explicit():
    gov = Governor(policy=ThresholdPolicy())
    gov.register(Fixed("rules", score=1.0))
    gov.register(Fixed("rules", score=0.0), replace=True)
    assert gov.evaluate("x").decision is Decision.ALLOW
    # replace is keyword-only: a stray positional argument cannot switch it on.
    parameter = inspect.signature(Governor.register).parameters["replace"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY and parameter.default is False
    with pytest.raises(TypeError):
        gov.register(Fixed("rules"), True)


def test_replace_true_on_a_new_name_just_registers():
    gov = Governor(policy=ThresholdPolicy())
    gov.register(Fixed("rules"), replace=True)
    assert gov.evaluate("x").decision is Decision.ALLOW


def test_the_error_names_classes_and_never_a_value():
    class Secretive(Fixed):
        def __repr__(self):
            return "SECRET-REPR"

    gov = Governor(policy=ThresholdPolicy())
    gov.register(Secretive("rules"))
    with pytest.raises(decision_governor.DuplicateCheck) as raised:
        gov.register(Fixed("rules"))
    assert "SECRET-REPR" not in str(raised.value)
    assert "Secretive" in str(raised.value) and "Fixed" in str(raised.value)


def test_default_checks_no_longer_replace_a_check_you_configured():
    gov = Governor(policy=ThresholdPolicy())
    gov.register(PIILeak(custom_terms=["Nightjar"]))
    # Before the fix this swapped in a PIILeak with no custom terms, and
    # the term went through.
    with pytest.raises(decision_governor.DuplicateCheck):
        register_default_checks(gov)
    assert gov.evaluate("Project Nightjar ships").decision is Decision.ABSTAIN


def test_default_checks_register_once_on_an_empty_governor():
    gov = Governor(policy=ThresholdPolicy())
    register_default_checks(gov)
    assert gov.evaluate("A clean sentence.").decision is Decision.ALLOW
    with pytest.raises(decision_governor.DuplicateCheck):
        register_default_checks(gov)                 # new objects, same names


def test_two_judges_under_one_name_are_refused():
    class Provider:
        def complete(self, prompt, model, temperature):
            return '{"violation": false, "confidence": 1.0, "reason": "ok"}'

    gov = Governor(policy=ThresholdPolicy())
    gov.register(LLMJudgeCheck("judge", Provider(), "model-2026-01-01", "Judge: {output}"))
    with pytest.raises(decision_governor.DuplicateCheck):
        gov.register(LLMJudgeCheck("judge", Provider(), "model-2026-01-01", "Other: {output}"))


def test_a_name_listed_twice_for_a_gate_runs_the_check_once():
    gov = Governor(policy=ThresholdPolicy())
    gov.register(Fixed("rules", score=1.0))
    gov.register(Fixed("schema"))

    @gate(gov, checks=["rules", "rules", "schema"])
    def produce():
        return "x"

    result = produce()
    assert result.decision is Decision.ABSTAIN
    assert sorted(record.name for record in result.verdict.records) == ["rules", "schema"]


def test_a_failed_registration_changes_nothing():
    gov = Governor(policy=ThresholdPolicy())
    first = Fixed("rules", score=1.0)
    gov.register(first)
    gov.register(Fixed("schema"))
    with pytest.raises(decision_governor.DuplicateCheck):
        gov.register(Fixed("rules"))
    assert gov._registry["rules"] is first and sorted(gov._registry) == ["rules", "schema"]


# --------------------------- 1, the verifier: two entries under one name


def _reseal(bundle: Path) -> None:
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    files = {name: sha256_hex((bundle / name).read_bytes()) for name in manifest["files"]}
    manifest["files"] = files
    manifest["bundle_sha256"] = sha256_hex(canonical_bytes(files))
    (bundle / "manifest.json").write_bytes(canonical_bytes(manifest))


def _record(policy, *checks):
    gov = Governor(policy=policy)
    for check in checks:
        gov.register(check)
    context = {"gate": "g"}
    return build_record(gov.evaluate("x", context), policy, context, "final-fixes", {})


@pytest.mark.parametrize("policy", [
    ThresholdPolicy,
    lambda: CVaRPolicy(alpha=0.05, costs=CostStructure(err=100.0, abstention=3.0),
                       default_cost="err"),
], ids=["threshold", "cvar"])
def test_verify_fails_a_record_with_two_entries_under_one_name(tmp_path, policy):
    """What the registry bug looked like from the verifier's side. An entry
    with a failing score is given the name of a passing entry and its
    decision is rewritten to match. The verifier looked decisions up by
    name, so both entries took the passing one's, and the bundle passed."""
    good = _record(policy(), Fixed("rules", score=0.0), Fixed("schema", score=0.0))
    assert good["decision"] == "allow"
    bundle = audit_module._write_bundle([good], tmp_path / "bundle", "1.2", False)
    assert verify(bundle).status == "PASS"

    edited = json.loads(json.dumps(good))
    hidden = edited["checks"][0]                       # sorted: "rules" then "schema"
    hidden["score"] = 1.0                              # a failing result...
    hidden["name"] = "schema"                          # ...under the passing check's name
    edited["checks"] = [hidden, edited["checks"][1]]   # the passing entry comes last
    (bundle / "records.jsonl").write_bytes(canonical_bytes(edited) + b"\n")
    (bundle / "pins.json").write_bytes(canonical_bytes(
        {"schema": edited["checks"][0].get("describe", {})}))
    _reseal(bundle)
    result = verify(bundle)
    assert result.status == "FAIL", result.report
    assert any("two entries" in problem and "'schema'" in problem for problem in result.problems)


def test_the_engine_never_writes_two_entries_under_one_name():
    record = _record(ThresholdPolicy(), Fixed("a"), Fixed("b"), Fixed("c"))
    names = [check["name"] for check in record["checks"]]
    assert len(names) == len(set(names)) == 3


# ------------------------------------- 2: the optional packages are missing


class _Embedder:
    modality = "text"

    def embed(self, items):
        import numpy as np

        return np.ones((len(items), 4))

    def describe(self):
        return {"repo": "tests/stub", "revision": "stub", "sha256": "stub", "modality": "text"}


@pytest.fixture()
def no_model_packages(monkeypatch):
    """The packages of the llm extra cannot be imported, as on a base
    install, and nothing is left in the model cache."""
    monkeypatch.setattr(_models, "_cache", {})
    for package in ("huggingface_hub", "sentence_transformers", "transformers",
                    "openai", "anthropic"):
        monkeypatch.setitem(sys.modules, package, None)


def _evaluate(check, output, context):
    gov = Governor(policy=ThresholdPolicy())
    gov.register(PIILeak())
    gov.register(check)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        verdict = gov.evaluate(output, context)
    (record,) = [r for r in verdict.records if r.name == check.name]
    return verdict, record, [str(w.message) for w in caught if w.category is RuntimeWarning]


def _expected(name: str) -> str:
    return (f"check '{name}' cannot run: the optional model packages are not installed. "
            f"Install them with: {INSTALL}")


def test_claims_supported_without_the_extra_says_what_to_install(no_model_packages):
    verdict, record, warned = _evaluate(
        ClaimsSupported(), "The lease began in May.", {"facts": ["The lease began in May."]})
    assert verdict.decision is Decision.SCALE
    assert record.result.assessment is Assessment.NOT_ASSESSED
    assert record.result.evidence == [
        "n/a: check raised ModelDepsMissing; the output was not assessed",
        "n/a: " + _expected("claims_supported"),
    ]
    assert any(_expected("claims_supported") in message for message in warned), warned
    assert any(_expected("claims_supported") in line for line in verdict.reasons)


def test_style_drift_without_the_extra_says_what_to_install(no_model_packages):
    refs = ["one sample text", "two sample text", "three sample text", "four", "five"]
    verdict, record, warned = _evaluate(StyleDrift(), "A new text.", {"style_refs": refs})
    assert verdict.decision is Decision.SCALE
    assert "n/a: " + _expected("style_drift") in record.result.evidence
    assert any(_expected("style_drift") in message for message in warned), warned


def test_the_llm_judge_without_its_sdk_says_what_to_install(no_model_packages):
    judge = LLMJudgeCheck("tone_judge", OpenAICompatibleProvider(), "model-2026-01-01",
                          "Judge this: {output}")
    verdict, record, warned = _evaluate(judge, "A sentence.", {})
    assert verdict.decision is Decision.SCALE
    assert record.result.assessment is Assessment.NOT_ASSESSED
    assert "n/a: " + _expected("tone_judge") in record.result.evidence
    assert any(_expected("tone_judge") in message for message in warned), warned


def test_the_message_is_the_library_s_own_words_never_the_exception_s(no_model_packages):
    class Custom:
        name, deterministic = "custom", False

        def run(self, output, context):
            raise errors.MissingExtra("llm", "SECRET-PATH C:/private/models and a key")

    verdict, record, warned = _evaluate(Custom(), "x", {})
    text = " ".join(record.result.evidence) + " ".join(warned) + " ".join(verdict.reasons)
    assert "SECRET-PATH" not in text and "private" not in text
    assert _expected("custom") in text
    assert verdict.decision is Decision.SCALE


def test_the_real_message_of_the_library_s_own_error_is_not_copied_either(no_model_packages):
    # ModelDepsMissing's message names the model repository and the missing
    # package. Neither is in the evidence: only the fixed sentence is.
    _, record, _ = _evaluate(
        ClaimsSupported(), "The lease began in May.", {"facts": ["The lease began in May."]})
    stored = " ".join(record.result.evidence)
    assert "huggingface_hub" not in stored and "MiniLM" not in stored
    assert "requires" not in stored


def test_an_extra_the_library_does_not_know_gets_no_command():
    assert errors.missing_extra_message("c", "llm") == _expected("c")
    assert errors.missing_extra_message("c", "something-else") is None
    assert errors.missing_extra_message("c", 'llm"]; rm -rf /') is None

    class Custom:
        name, deterministic = "custom", True

        def run(self, output, context):
            raise errors.MissingExtra("something-else", "x")

    _, record, _ = _evaluate(Custom(), "x", {})
    assert record.result.evidence == [
        "n/a: check raised MissingExtra; the output was not assessed"]


def test_any_other_failure_is_recorded_as_before():
    class Broken:
        name, deterministic = "broken", True

        def run(self, output, context):
            raise RuntimeError(INSTALL)                # looks like the hint; is not one

    _, record, warned = _evaluate(Broken(), "x", {})
    assert record.result.evidence == [
        "n/a: check raised RuntimeError; the output was not assessed"]
    assert all(INSTALL not in message for message in warned)


def test_the_message_is_stored_in_the_log_and_a_bundle_and_verifies(tmp_path, no_model_packages):
    gov = Governor(policy=ThresholdPolicy(), log=SQLiteSink(tmp_path / "log.db"))
    gov.register(PIILeak())
    gov.register(ClaimsSupported())
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        verdict = gov.evaluate("The lease began in May.", {"gate": "g", "facts": ["A fact."]})
    assert verdict.decision is Decision.SCALE
    (record,) = gov.log.query()
    stored = next(c for c in record["checks"] if c["name"] == "claims_supported")
    assert "n/a: " + _expected("claims_supported") in stored["evidence"]
    bundle = export(gov.log, tmp_path / "out")
    assert INSTALL in (bundle / "records.jsonl").read_text(encoding="utf-8").replace('\\"', '"')
    assert verify(bundle).status == "PASS"


def test_with_warnings_as_errors_the_gate_still_returns_scale(no_model_packages):
    gov = Governor(policy=ThresholdPolicy())
    gov.register(PIILeak())
    gov.register(ClaimsSupported())
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        verdict = gov.evaluate("The lease began in May.", {"facts": ["A fact."]})
    assert verdict.decision is Decision.SCALE


def test_model_deps_missing_is_a_missing_extra_and_not_an_integrity_failure():
    assert issubclass(_models.ModelDepsMissing, errors.MissingExtra)
    assert not issubclass(errors.MissingExtra, errors.IntegrityFailure)
    assert _models.ModelDepsMissing("nli", "transformers").extra == "llm"
