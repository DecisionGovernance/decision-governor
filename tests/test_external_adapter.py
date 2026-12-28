"""Contract test for a caller that brings its own results.

Some callers do not use the built-in checks at all. They compute check
results elsewhere (another service, another language, a rules engine),
wrap each one in a small object that satisfies the Check protocol, and give
Governor a policy of their own. This file fixes what such a caller can rely
on in 0.2.0:

- ALLOW needs at least one deterministic check that passed and was
  assessed.
- A non-deterministic pass beside it is fine. Non-deterministic passes
  alone never give ALLOW.
- Any unassessed or partial result, and any confidence below 0.8, blocks
  ALLOW whatever else passed.
- A failure is never softened by anything beside it.

TABLE is plain data on purpose: the same table was run on the v0.1.0 tag
to list what changed for such a caller (docs/upgrading-to-0.2.md, "If you
feed your own results to Governor").
"""
from __future__ import annotations

import pytest

from decision_governor import Assessment, CheckResult, Decision, Governor

PASS, FAIL = 0.0, 1.0

# Each check: (name, deterministic, score, confidence, assessment, evidence).
# evidence is a list, or ("tuple", ...) for a tuple given by the caller.
# Each row: (id, checks, expected verdict, expected decided_by).
TABLE = [
    # ---- all pass
    ("all_pass_two_deterministic",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("schema", True, PASS, 1.0, "assessed", ["ok"])],
     "allow", "per_check"),
    ("deterministic_pass_beside_non_deterministic_pass",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("model", False, PASS, 1.0, "assessed", ["ok"])],
     "allow", "per_check"),
    # ---- one failure
    ("one_deterministic_failure",
     [("rules", True, FAIL, 1.0, "assessed", ["rule 7 broken"]),
      ("schema", True, PASS, 1.0, "assessed", ["ok"])],
     "abstain", "per_check"),
    ("one_non_deterministic_failure",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("model", False, FAIL, 1.0, "assessed", ["model objects"])],
     "abstain", "per_check"),
    # ---- only non-deterministic passes
    ("only_non_deterministic_passes",
     [("model", False, PASS, 1.0, "assessed", ["ok"]),
      ("model_two", False, PASS, 1.0, "assessed", ["ok"])],
     "scale", "ceiling"),
    ("one_non_deterministic_pass_alone",
     [("model", False, PASS, 1.0, "assessed", ["ok"])],
     "scale", "ceiling"),
    # ---- a mix
    ("mix_with_a_deterministic_failure",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("schema", True, FAIL, 1.0, "assessed", ["field missing"]),
      ("model", False, PASS, 1.0, "assessed", ["ok"])],
     "abstain", "per_check"),
    ("mix_with_a_non_deterministic_failure",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("model", False, PASS, 1.0, "assessed", ["ok"]),
      ("model_two", False, FAIL, 1.0, "assessed", ["model objects"])],
     "abstain", "per_check"),
    # ---- an unassessed result
    ("deterministic_unassessed_beside_a_pass",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("schema", True, PASS, 1.0, "not_assessed", ["n/a: input was an image"])],
     "scale", "not_assessed"),
    ("non_deterministic_unassessed_beside_a_pass",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("model", False, PASS, 1.0, "not_assessed", ["n/a: service was down"])],
     "scale", "not_assessed"),
    ("only_an_unassessed_deterministic_result",
     [("rules", True, PASS, 1.0, "not_assessed", ["n/a: nothing read"])],
     "scale", "ceiling"),
    ("unassessed_beside_a_failure",
     [("rules", True, FAIL, 1.0, "assessed", ["rule 7 broken"]),
      ("schema", True, PASS, 1.0, "not_assessed", ["n/a: nothing read"])],
     "abstain", "per_check"),
    # ---- a partial result
    ("deterministic_partial_beside_a_pass",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("schema", True, PASS, 1.0, "partial", ["n/a: half the fields read"])],
     "scale", "not_assessed"),
    ("non_deterministic_partial_beside_a_pass",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("model", False, PASS, 1.0, "partial", ["n/a: first page only"])],
     "scale", "not_assessed"),
    # ---- evidence as a list and as a tuple
    ("evidence_as_a_list",
     [("rules", True, PASS, 1.0, "assessed", ["first line", "second line"])],
     "allow", "per_check"),
    ("evidence_as_a_tuple",
     [("rules", True, PASS, 1.0, "assessed", ("tuple", "first line", "second line"))],
     "scale", "ceiling"),
    ("evidence_as_a_tuple_beside_a_pass",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("schema", True, PASS, 1.0, "assessed", ("tuple", "first line"))],
     "scale", "not_assessed"),
    # ---- confidence at 1.0, 0.8 and 0.79
    ("confidence_1_0",
     [("rules", True, PASS, 1.0, "assessed", ["ok"])],
     "allow", "per_check"),
    ("confidence_0_8",
     [("rules", True, PASS, 0.8, "assessed", ["ok"])],
     "allow", "per_check"),
    ("confidence_0_79",
     [("rules", True, PASS, 0.79, "assessed", ["ok"])],
     "scale", "low_confidence"),
    ("non_deterministic_confidence_0_8_beside_a_pass",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("model", False, PASS, 0.8, "assessed", ["ok"])],
     "allow", "per_check"),
    ("non_deterministic_confidence_0_79_beside_a_pass",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("model", False, PASS, 0.79, "assessed", ["ok"])],
     "scale", "low_confidence"),
    ("confidence_0_79_on_a_failure",
     [("rules", True, FAIL, 0.79, "assessed", ["rule 7 broken"])],
     "abstain", "per_check"),
    ("unassessed_and_confidence_0_79_together",
     [("rules", True, PASS, 1.0, "assessed", ["ok"]),
      ("schema", True, PASS, 0.79, "partial", ["n/a: half the fields read"])],
     "scale", "not_assessed"),
]


class Supplied:
    """The caller's wrapper: it returns a result computed somewhere else."""

    def __init__(self, name, deterministic, score, confidence, assessment, evidence):
        self.name = name
        self.deterministic = deterministic
        if isinstance(evidence, tuple):
            evidence = tuple(evidence[1:])          # the caller really gives a tuple
        self._result = CheckResult(score, confidence, evidence, Assessment(assessment))

    def run(self, output, context):
        return self._result


class PassFailPolicy:
    """The caller's own policy: a result passes or fails. It declares no
    minimum confidence, so the engine applies its default."""

    def judge(self, name, result, context):
        return Decision.ABSTAIN if result.score >= 0.5 else Decision.ALLOW


def evaluate(checks):
    gov = Governor(policy=PassFailPolicy())
    for spec in checks:
        gov.register(Supplied(*spec))
    return gov.evaluate({"any": "payload the checks were computed from"}, {"gate": "adapter"})


def by_the_stated_rule(checks) -> str:
    """The verdict the contract promises, worked out without the engine."""
    if any(score >= 0.5 for _, _, score, _, _, _ in checks):
        return "abstain"
    blocked = any(
        assessment in ("partial", "not_assessed") or isinstance(evidence, tuple)
        or confidence < 0.8
        for _, _, _, confidence, assessment, evidence in checks
    )
    has_assessed_deterministic_pass = any(
        deterministic and assessment == "assessed" and not isinstance(evidence, tuple)
        for _, deterministic, _, _, assessment, evidence in checks
    )
    return "allow" if has_assessed_deterministic_pass and not blocked else "scale"


ROWS = [pytest.param(*row, id=row[0]) for row in TABLE]


@pytest.mark.parametrize("name, checks, verdict, decided_by", ROWS)
def test_the_table_row_gives_its_verdict(name, checks, verdict, decided_by):
    result = evaluate(checks)
    assert result.decision.value == verdict
    assert result.decided_by == decided_by
    assert result.min_confidence == 0.8        # the engine's default, for a policy that has none


@pytest.mark.parametrize("name, checks, verdict, decided_by", ROWS)
def test_the_table_agrees_with_the_stated_rule(name, checks, verdict, decided_by):
    assert by_the_stated_rule(checks) == verdict


def test_the_table_covers_every_case_it_is_meant_to():
    ids = [row[0] for row in TABLE]
    assert len(ids) == len(set(ids)) == 24
    verdicts = {row[2] for row in TABLE}
    assert verdicts == {"allow", "scale", "abstain"}
    assert {row[3] for row in TABLE} == {"per_check", "ceiling", "not_assessed", "low_confidence"}
    confidences = {spec[3] for row in TABLE for spec in row[1]}
    assert confidences == {1.0, 0.8, 0.79}
    assert any(isinstance(spec[5], tuple) for row in TABLE for spec in row[1])


def test_allow_always_has_an_assessed_deterministic_pass_and_nothing_blocking():
    for name, checks, verdict, _ in TABLE:
        if verdict != "allow":
            continue
        assert any(det and a == "assessed" and s < 0.5 for _, det, s, _, a, _ in checks), name
        assert all(a == "assessed" and c >= 0.8 and s < 0.5 for _, _, s, c, a, _ in checks), name


def test_non_deterministic_passes_alone_never_give_allow():
    for count in (1, 2, 5):
        checks = [(f"model_{i}", False, PASS, 1.0, "assessed", ["ok"]) for i in range(count)]
        result = evaluate(checks)
        assert result.decision is Decision.SCALE and result.decided_by == "ceiling"


@pytest.mark.parametrize("blocker", [
    ("x", True, PASS, 1.0, "not_assessed", ["n/a"]),
    ("x", False, PASS, 1.0, "not_assessed", ["n/a"]),
    ("x", True, PASS, 1.0, "partial", ["n/a"]),
    ("x", False, PASS, 1.0, "partial", ["n/a"]),
    ("x", True, PASS, 0.79, "assessed", ["ok"]),
    ("x", False, PASS, 0.79, "assessed", ["ok"]),
    ("x", True, PASS, 0.0, "assessed", ["ok"]),
    ("x", True, PASS, 1.0, "assessed", ("tuple", "a line")),
])
@pytest.mark.parametrize("others", [1, 3, 8])
def test_one_blocking_result_blocks_allow_whatever_else_passed(blocker, others):
    passing = [(f"rules_{i}", True, PASS, 1.0, "assessed", ["ok"]) for i in range(others)]
    assert evaluate(passing).decision is Decision.ALLOW
    assert evaluate([*passing, blocker]).decision is Decision.SCALE


def test_the_reasons_name_what_blocked_allow():
    reasons = {row[0]: evaluate(row[1]).reasons for row in TABLE}
    assert reasons["all_pass_two_deterministic"] == []
    assert reasons["one_deterministic_failure"] == [
        "rules -> abstain (score=1.000, confidence=1.000): rule 7 broken"]
    assert reasons["deterministic_unassessed_beside_a_pass"] == [
        "schema -> not_assessed: n/a: input was an image"]
    assert reasons["deterministic_partial_beside_a_pass"] == [
        "schema -> partial: n/a: half the fields read"]
    assert reasons["confidence_0_79"] == [
        "rules -> low_confidence: confidence 0.790 is below the minimum 0.800"]
    assert reasons["confidence_0_8"] == []
    # A tuple is not stored: the reason names the type and nothing else.
    (line,) = reasons["evidence_as_a_tuple_beside_a_pass"]
    assert line.startswith("schema -> not_assessed: ") and "tuple" in line
    assert "first line" not in line
    # Known limit: with no assessed deterministic check and nothing else to
    # say, a SCALE decided by the ceiling carries no reason line.
    assert reasons["only_non_deterministic_passes"] == []


def test_list_evidence_is_stored_and_tuple_evidence_is_not():
    listed = evaluate(TABLE[14][1])
    assert TABLE[14][0] == "evidence_as_a_list"
    assert listed.records[0].result.evidence == ["first line", "second line"]
    tupled = evaluate(TABLE[15][1])
    assert TABLE[15][0] == "evidence_as_a_tuple"
    (record,) = tupled.records
    assert record.result.assessment is Assessment.NOT_ASSESSED
    assert record.result.score == PASS                 # the score is kept
    assert all("first line" not in line for line in record.result.evidence)


def test_a_policy_that_answers_with_strings_gets_the_same_table():
    class StringPolicy:
        def judge(self, name, result, context):
            return "abstain" if result.score >= 0.5 else "allow"

    for name, checks, verdict, decided_by in TABLE:
        gov = Governor(policy=StringPolicy())
        for spec in checks:
            gov.register(Supplied(*spec))
        result = gov.evaluate("x", {})
        assert (result.decision.value, result.decided_by) == (verdict, decided_by), name


# What the same table gave on the v0.1.0 tag, recorded on 2026-12-26 by
# running it there in a temporary worktree. v0.1.0's CheckResult had no
# assessment field, so those rows were run without one.
DIFFERENT_IN_0_1_0 = {
    "deterministic_unassessed_beside_a_pass": "allow",
    "non_deterministic_unassessed_beside_a_pass": "allow",
    "only_an_unassessed_deterministic_result": "allow",
    "unassessed_beside_a_failure": "abstain",          # same verdict, one reason line fewer
    "deterministic_partial_beside_a_pass": "allow",
    "non_deterministic_partial_beside_a_pass": "allow",
    "evidence_as_a_tuple": "allow",
    "evidence_as_a_tuple_beside_a_pass": "allow",
    "confidence_0_79": "allow",
    "non_deterministic_confidence_0_79_beside_a_pass": "allow",
    "unassessed_and_confidence_0_79_together": "allow",
}


def test_every_difference_from_0_1_0_is_stricter_and_is_in_the_upgrade_guide():
    from pathlib import Path

    now = {row[0]: row[2] for row in TABLE}
    order = {"allow": 0, "scale": 1, "abstain": 2}
    assert set(DIFFERENT_IN_0_1_0) <= set(now)
    for name, before in DIFFERENT_IN_0_1_0.items():
        assert order[now[name]] >= order[before], name      # never looser than 0.1.0
    changed_verdict = [n for n, before in DIFFERENT_IN_0_1_0.items() if now[n] != before]
    assert len(changed_verdict) == 10 and all(now[n] == "scale" for n in changed_verdict)
    guide = (Path(__file__).resolve().parent.parent / "docs" / "upgrading-to-0.2.md").read_text(
        encoding="utf-8")
    section = guide.split("## 5. If you feed your own results to Governor", 1)[1].split("\n## ", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("| ") and "0.1.0" not in line
            and not line.startswith("|---")]
    assert len(rows) == len(DIFFERENT_IN_0_1_0) == 11
    assert sum("| ALLOW | SCALE" in line for line in rows) == 10
    assert sum("| ABSTAIN | ABSTAIN |" in line for line in rows) == 1
    for needle in ("list of strings", "0.79", "low_confidence", "not_assessed", "partial",
                   "tuple", "Thirteen cases"):
        assert needle in section, needle
