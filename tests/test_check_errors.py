"""A check that raises, or that returns something that is not a
CheckResult, must not crash the evaluation and must not pass.

It is recorded as score 0, confidence 0, not_assessed, with the exception
type (or the returned type) and nothing else: an exception message can hold
private data. The gate is SCALE at least. A model file that does not match
its hash is an integrity failure and always propagates. A check that hangs
is not covered: the library has no timeout.
"""
from __future__ import annotations

import json
import warnings

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decision_governor import (
    Assessment,
    CheckResult,
    Decision,
    Governor,
    ThresholdPolicy,
    gate,
)
from decision_governor.checks import PIILeak, _models
from decision_governor.core import errors
from decision_governor.instrumentation import LogWriteError, SQLiteSink, export, snapshot, verify
from decision_governor.risk import CostStructure, CVaRPolicy, UnmappedCheck

EMAIL = "ada.lovelace@example.com"
TERM = "Project Nightjar"
SECRET = f"could not parse the record for {EMAIL} in {TERM}"
SEVERITY = {Decision.ALLOW: 0, Decision.SCALE: 1, Decision.ABSTAIN: 2}


class Fixed:
    def __init__(self, name, deterministic, score=0.0, confidence=1.0,
                 assessment=Assessment.ASSESSED):
        self.name = name
        self.deterministic = deterministic
        self._result = CheckResult(score, confidence, ["fixture"], assessment)

    def run(self, output, context):
        return self._result


class Raises:
    def __init__(self, error, name="broken", deterministic=True):
        self.name = name
        self.deterministic = deterministic
        self._error = error

    def run(self, output, context):
        raise self._error


class Returns:
    def __init__(self, value, name="broken", deterministic=True):
        self.name = name
        self.deterministic = deterministic
        self._value = value

    def run(self, output, context):
        return self._value


class BadScore:
    """Builds a CheckResult with a score the frozen type refuses."""

    name = "broken"
    deterministic = True

    def __init__(self, score):
        self._score = score

    def run(self, output, context):
        return CheckResult(score=self._score, confidence=1.0)


def cvar():
    return CVaRPolicy(
        alpha=0.05, costs=CostStructure(err=100.0, abstention=3.0), default_cost="err"
    )


POLICIES = [("threshold", ThresholdPolicy), ("cvar", cvar)]


def gov_of(*checks, policy=None, log=None):
    gov = Governor(policy=policy, log=log)
    for check in checks:
        gov.register(check)
    return gov


def evaluate(*checks, policy=None, log=None, output="x"):
    """Evaluate with the warning this path emits kept out of the test log."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return gov_of(*checks, policy=policy, log=log).evaluate(output, {"gate": "g"})


def broken_record(verdict):
    return next(r for r in verdict.records if r.name == "broken")


# ------------------------------------------------------ a check that raises


@pytest.mark.parametrize("policy_name, make_policy", POLICIES, ids=[p[0] for p in POLICIES])
def test_a_raising_check_alone_gives_scale_by_the_ceiling(policy_name, make_policy):
    verdict = evaluate(Raises(RuntimeError(SECRET)), policy=make_policy())
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "ceiling"
    result = broken_record(verdict).result
    assert (result.score, result.confidence) == (0.0, 0.0)
    assert result.assessment is Assessment.NOT_ASSESSED
    assert result.evidence == [
        "n/a: check raised RuntimeError; the output was not assessed"
    ]


@pytest.mark.parametrize("policy_name, make_policy", POLICIES, ids=[p[0] for p in POLICIES])
@pytest.mark.parametrize("deterministic", [True, False])
def test_a_raising_check_beside_a_clean_deterministic_check_gives_scale(
    policy_name, make_policy, deterministic
):
    verdict = evaluate(
        Fixed("clean", True), Raises(ValueError(SECRET), deterministic=deterministic),
        policy=make_policy(),
    )
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "not_assessed"
    assert any(line.startswith("broken -> not_assessed: n/a: check raised ValueError")
               for line in verdict.reasons)


@pytest.mark.parametrize("policy_name, make_policy", POLICIES, ids=[p[0] for p in POLICIES])
def test_a_stricter_result_from_another_check_still_wins(policy_name, make_policy):
    verdict = evaluate(
        Fixed("violation", True, 1.0), Raises(RuntimeError(SECRET)), policy=make_policy()
    )
    assert verdict.decision is Decision.ABSTAIN
    real = evaluate(PIILeak(), Raises(RuntimeError("x")), policy=make_policy(),
                    output=f"Write to {EMAIL}.")
    assert real.decision is Decision.ABSTAIN


@pytest.mark.parametrize("error", [
    RuntimeError(SECRET), KeyError(SECRET), ZeroDivisionError(SECRET),
    RecursionError(SECRET), MemoryError(SECRET), AssertionError(SECRET),
    _models.ModelDepsMissing("nli", "torch"), _models.PinNotFrozen("nli"),
    ModuleNotFoundError(SECRET), TimeoutError(SECRET),
], ids=lambda e: type(e).__name__)
def test_every_ordinary_exception_is_recorded_by_type_and_never_allows(error):
    verdict = evaluate(Fixed("clean", True), Raises(error))
    assert verdict.decision is Decision.SCALE
    expected = [f"n/a: check raised {type(error).__name__}; the output was not assessed"]
    if isinstance(error, _models.ModelDepsMissing):
        # Since 0.2.0 a missing optional extra adds one fixed line saying
        # what to install. It is the library's own sentence: nothing of the
        # exception's message ("nli", "torch") is in it.
        expected.append(
            "n/a: check 'broken' cannot run: the optional model packages are not "
            'installed. Install them with: pip install "decision-governor[llm]"'
        )
        assert "torch" not in " ".join(broken_record(verdict).result.evidence)
    assert broken_record(verdict).result.evidence == expected


def test_the_message_reaches_neither_the_verdict_the_log_nor_a_bundle(tmp_path):
    db = tmp_path / "log.db"
    sink = SQLiteSink(db)
    verdict = evaluate(Fixed("clean", True), Raises(RuntimeError(SECRET)), log=sink)
    shown = repr(verdict) + "\n".join(verdict.reasons)
    logged = json.dumps(list(sink.query()))
    bundle = export(sink, tmp_path / "bundle")
    exported = "".join(
        path.read_text(encoding="utf-8") for path in sorted(bundle.iterdir()) if path.is_file()
    )
    assert "check raised RuntimeError" in logged and "check raised RuntimeError" in exported
    for secret in (EMAIL, TERM, "ada.lovelace", "Nightjar", "could not parse"):
        assert secret not in shown, secret
        assert secret not in logged, secret
        assert secret not in exported, secret
        assert secret.encode() not in db.read_bytes(), secret
    result = verify(bundle)
    assert result.passed, result.report


def test_the_warning_names_the_check_and_the_type_and_not_the_message():
    with pytest.warns(RuntimeWarning) as caught:
        gov_of(Fixed("clean", True), Raises(RuntimeError(SECRET))).evaluate("x", {})
    (warning,) = caught
    text = str(warning.message)
    assert "broken" in text and "RuntimeError" in text
    assert EMAIL not in text and TERM not in text and "could not parse" not in text


@pytest.mark.parametrize("make_check", [
    lambda: Raises(RuntimeError(SECRET)),
    lambda: Returns(None),
    lambda: BadScore(float("nan")),
], ids=["raises", "returns_none", "invalid_score"])
@pytest.mark.parametrize("policy_name, make_policy", POLICIES, ids=[p[0] for p in POLICIES])
def test_with_warnings_turned_into_errors_the_evaluation_still_does_not_allow(
    make_check, policy_name, make_policy
):
    # python -W error. The evaluation neither crashes nor passes.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        verdict = gov_of(Fixed("clean", True), make_check(), policy=make_policy()).evaluate(
            "x", {})
    assert verdict.decision is Decision.SCALE
    assert broken_record(verdict).result.assessment is Assessment.NOT_ASSESSED


@pytest.mark.parametrize("error", [KeyboardInterrupt(), SystemExit(3), GeneratorExit()],
                         ids=lambda e: type(e).__name__)
def test_interrupts_and_exits_still_propagate(error):
    gov = gov_of(Fixed("clean", True), Raises(error))
    with pytest.raises(type(error)):
        gov.evaluate("x", {})

    @gate(gov)
    def produce():
        return "x"

    with pytest.raises(type(error)):
        produce()


# ------------------------------------------------- integrity failures propagate


class StricterPinError(_models.PinVerificationError):
    pass


def pin_error(kind=_models.PinVerificationError):
    return kind("nli", "expected-digest", "actual-digest")


@pytest.mark.parametrize("kind", [_models.PinVerificationError, StricterPinError],
                         ids=["PinVerificationError", "subclass"])
def test_a_model_file_that_fails_its_hash_propagates_out_of_evaluate(kind):
    assert issubclass(kind, errors.IntegrityFailure)
    gov = gov_of(Fixed("clean", True), Raises(pin_error(kind)))
    with pytest.raises(kind):
        gov.evaluate("x", {})


@pytest.mark.parametrize("kind", [_models.PinVerificationError, StricterPinError],
                         ids=["PinVerificationError", "subclass"])
def test_a_model_file_that_fails_its_hash_propagates_out_of_gate(kind):
    gov = gov_of(Fixed("clean", True), Raises(pin_error(kind)))

    @gate(gov)
    def produce():
        return "x"

    with pytest.raises(kind):
        produce()


def test_a_pin_failure_writes_no_record(tmp_path):
    sink = SQLiteSink(tmp_path / "log.db")
    gov = gov_of(Fixed("clean", True), Raises(pin_error()), log=sink)
    with pytest.raises(_models.PinVerificationError):
        gov.evaluate("x", {})
    assert list(sink.query()) == []


def test_a_missing_model_dependency_is_an_outage_not_an_integrity_failure():
    assert not issubclass(_models.ModelDepsMissing, errors.IntegrityFailure)
    assert not issubclass(_models.PinNotFrozen, errors.IntegrityFailure)


# --------------------------------------- a check that returns something else


@pytest.mark.parametrize("value, type_name", [
    (None, "NoneType"),
    ({"score": 0.0, "confidence": 1.0, "evidence": [SECRET]}, "dict"),
    ((0.0, 1.0, [SECRET]), "tuple"),
    (0.0, "float"),
    (SECRET, "str"),
    (True, "bool"),
], ids=["None", "dict", "tuple", "float", "str", "bool"])
@pytest.mark.parametrize("policy_name, make_policy", POLICIES, ids=[p[0] for p in POLICIES])
def test_a_check_that_returns_no_check_result_is_not_assessed(
    value, type_name, policy_name, make_policy, tmp_path
):
    sink = SQLiteSink(tmp_path / "log.db")
    verdict = evaluate(Fixed("clean", True), Returns(value), policy=make_policy(), log=sink)
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "not_assessed"
    result = broken_record(verdict).result
    assert (result.score, result.confidence) == (0.0, 0.0)
    assert result.assessment is Assessment.NOT_ASSESSED
    assert result.evidence == [
        f"n/a: check returned {type_name}, not a CheckResult; the output was not assessed"
    ]
    logged = json.dumps(list(sink.query()))
    assert EMAIL not in logged and TERM not in logged


def test_a_bad_return_alone_is_scale_by_the_ceiling_and_a_stricter_check_still_wins():
    alone = evaluate(Returns(None))
    assert alone.decision is Decision.SCALE and alone.decided_by == "ceiling"
    beside = evaluate(Fixed("violation", True, 1.0), Returns(None))
    assert beside.decision is Decision.ABSTAIN


# ----------------------------------------------- an invalid score inside run


@pytest.mark.parametrize("score", [float("nan"), -0.1, 1.5, float("inf")],
                         ids=["nan", "negative", "above_1", "inf"])
@pytest.mark.parametrize("policy_name, make_policy", POLICIES, ids=[p[0] for p in POLICIES])
def test_a_check_raising_for_an_invalid_score_gives_scale_at_least_never_allow(
    score, policy_name, make_policy
):
    verdict = evaluate(Fixed("clean", True), BadScore(score), policy=make_policy())
    assert verdict.decision is Decision.SCALE
    assert broken_record(verdict).result.evidence == [
        "n/a: check raised ValueError; the output was not assessed"
    ]
    alone = evaluate(BadScore(score), policy=make_policy())
    assert alone.decision is not Decision.ALLOW


# ------------------------------------------------------------ through @gate


def test_gate_returns_the_output_with_a_scale_verdict_after_the_function_ran():
    ran = []
    gov = gov_of(Fixed("clean", True), Raises(RuntimeError(SECRET)))

    @gate(gov, scale_path="human_review")
    def produce(topic):
        ran.append(topic)
        return f"about {topic}"

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        result = produce(topic="orders")
    assert ran == ["orders"]            # the function runs before any check
    assert result.output == "about orders"
    assert result.decision is Decision.SCALE and result.scale_path == "human_review"
    assert EMAIL not in " ".join(result.reasons)


def test_an_exception_from_the_gated_function_itself_still_propagates():
    gov = gov_of(Fixed("clean", True))

    @gate(gov)
    def produce():
        raise LookupError("the function failed, not a check")

    with pytest.raises(LookupError):
        produce()


# ------------------------------------------- what is not wrapped still raises


def test_a_policy_error_and_a_log_error_still_raise(tmp_path):
    unmapped = CVaRPolicy(alpha=0.05, costs=CostStructure(err=100.0, abstention=3.0))
    with pytest.raises(UnmappedCheck):
        gov_of(Fixed("clean", True), policy=unmapped).evaluate("x", {})

    class FullDisk:
        def write(self, record):
            raise OSError("disk full")

        def read(self, record_id):
            return None

        def query(self, **kwargs):
            return []

    with pytest.raises(LogWriteError):
        gov_of(Fixed("clean", True), log=FullDisk()).evaluate("x", {})


# ---------------------------------------------------------------- property

specs = st.lists(
    st.tuples(st.booleans(), st.floats(0.0, 1.0, allow_nan=False),
              st.floats(0.0, 1.0, allow_nan=False), st.sampled_from(list(Assessment))),
    min_size=1, max_size=5,
)
failure = st.sampled_from(["raises", "none", "dict", "bad_score"])


def _broken(kind, name, deterministic):
    if kind == "raises":
        return Raises(RuntimeError("x"), name, deterministic)
    if kind == "none":
        return Returns(None, name, deterministic)
    if kind == "dict":
        return Returns({}, name, deterministic)
    return Raises(ValueError("score"), name, deterministic)


@settings(max_examples=300, deadline=None)
@given(specs=specs, data=st.data(), kind=failure,
       policy=st.sampled_from(["threshold", "cvar"]))
def test_making_any_one_check_fail_never_gives_allow_and_never_loosens(
    specs, data, kind, policy
):
    index = data.draw(st.integers(0, len(specs) - 1))
    make_policy = dict(POLICIES)[policy]

    def build(broken):
        checks = []
        for i, (det, score, conf, assessment) in enumerate(specs):
            name = f"c{i}"
            if broken and i == index:
                check = _broken(kind, name, det)
            else:
                check = Fixed(name, det, score, conf, assessment)
            checks.append(check)
        return evaluate(*checks, policy=make_policy())

    after = build(True)
    assert after.decision is not Decision.ALLOW
    # The other checks' judgments are untouched: nothing they said is lost.
    others_before = [r.decision for i, r in enumerate(build(False).records) if i != index]
    others_after = [r.decision for i, r in enumerate(after.records) if i != index]
    assert others_after == others_before
    assert SEVERITY[after.decision] >= max(
        [SEVERITY[d] for d in others_after], default=0
    )


# ------------------------------------------------------- monitor snapshot()


class Outage:
    name = "judge"
    deterministic = False

    def run(self, output, context):
        return CheckResult(0.0, 0.0, ["n/a: no answer"], Assessment.NOT_ASSESSED)


def test_snapshot_counts_not_assessed_partial_and_low_confidence_per_check(tmp_path):
    sink = SQLiteSink(tmp_path / "log.db")
    for _ in range(4):
        evaluate(Fixed("clean", True), Outage(), log=sink)
    for _ in range(2):
        evaluate(Fixed("clean", True),
                 Fixed("reader", False, 0.0, 1.0, Assessment.PARTIAL), log=sink)
    for _ in range(3):
        evaluate(Fixed("clean", True), Fixed("unsure", False, 0.0, 0.5), log=sink)
    evaluate(Fixed("clean", True), Raises(RuntimeError(SECRET)), log=sink)
    evaluate(Fixed("clean", True), log=sink)

    report = snapshot(sink.query())
    assert report.total == 11
    assert report.per_check_not_assessed == {"judge": 4, "broken": 1}
    assert report.per_check_partial == {"reader": 2}
    assert report.per_check_low_confidence == {"judge": 4, "unsure": 3, "broken": 1}
    # The policy judged every one of these ALLOW, so the older count is empty:
    # this is what hid a judge outage.
    assert report.per_check_triggers == {}
    assert report.lines[-1].startswith("gate g: constrained")
    assert report.lines[1:-1] == [
        "check broken: 1 not assessed, 0 partial, 1 below the minimum confidence",
        "check judge: 4 not assessed, 0 partial, 4 below the minimum confidence",
        "check reader: 0 not assessed, 2 partial, 0 below the minimum confidence",
        "check unsure: 0 not assessed, 0 partial, 3 below the minimum confidence",
    ]


def test_snapshot_on_older_records_counts_nothing_it_cannot_see():
    old = {
        "decision": "allow", "gate": "g", "schema_version": "1.0",
        "checks": [{"name": "det", "decision": "allow", "score": 0.0, "confidence": 0.1}],
        "risk": {},
    }
    report = snapshot([old, old])
    assert report.per_check_not_assessed == {}
    assert report.per_check_partial == {}
    assert report.per_check_low_confidence == {}
    assert len(report.lines) == 2      # the totals and the gate: no new line
    empty = snapshot([])
    assert empty.per_check_not_assessed == {} and empty.per_check_low_confidence == {}
