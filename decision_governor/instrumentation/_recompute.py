"""Independent re-derivation of the decision path from stored data.

Deliberately does NOT import the Governor, the engine, or risk.cvar: a
verifier that shares the engine's code shares its bugs. The formulas
below are reimplemented from the recorded parameters (and from the
technical report's arithmetic) so a mismatch means the bundle and the
math disagree — not that two call sites of the same function agree with
themselves.

Scope: deterministic recomputation only. Model-backed (non-deterministic)
checks are re-verified FROM their stored CheckResults — the models are
not in the bundle, and the verify report says so.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

SEVERITY = {"allow": 0, "scale": 1, "abstain": 2}
_BY_SEVERITY = {0: "allow", 1: "scale", 2: "abstain"}

AGGREGATE_EXACT_LIMIT = 12

# Registry Amendment 3, reimplemented here from the amendment's text (not
# imported): ALLOW needs at least one deterministic check whose stored
# assessment is "assessed", and no check whose assessment is one of these.
UNASSESSED = ("partial", "not_assessed")

# Registry Amendment 4, reimplemented here from the amendment's text. Records
# of these versions were decided with risk as score times confidence and
# with no minimum confidence; they are recomputed that way for ever. Every
# later version uses the score alone and the stored minimum.
PRODUCT_RULE_VERSIONS = ("1.0", "1.1")


# Registry Amendment 5, reimplemented here from the amendment's text (not
# imported): two verdict costs within this relative distance are a tie, and
# a tie goes to the stricter verdict. Records of the current schema must
# hold that verdict. Records of the versions below were written by engines
# that compared the costs exactly, so at a near-tie an honest one may hold
# either tied verdict: both are accepted for them, and the report says so.
NEAR_TIE_REL_TOL = 1e-9
EITHER_TIED_VERDICT_VERSIONS = ("1.0", "1.1")


def has_assessment_data(record: Mapping[str, Any]) -> bool:
    """Schema 1.0 records carry no assessment field and are recomputed
    under the 1.0 rules. They are never read as assessed: the clause is
    simply not part of the rules they were decided under."""
    return record.get("schema_version") != "1.0"


def uses_score_alone(record: Mapping[str, Any]) -> bool:
    return record.get("schema_version") not in PRODUCT_RULE_VERSIONS


def low_confidence(record: Mapping[str, Any]) -> list[dict[str, Any]] | None:
    """Every check below the record's stored minimum, in the shape the
    record stores them. None for a record decided before there was a
    minimum, or whose minimum is not a usable number."""
    if not uses_score_alone(record):
        return None
    minimum = (record.get("risk") or {}).get("min_confidence")
    if isinstance(minimum, bool) or not isinstance(minimum, (int, float)):
        return None
    return [
        {"check": c["name"], "confidence": c["confidence"], "min_confidence": minimum}
        for c in record["checks"]
        if float(c["confidence"]) < float(minimum)
    ]


def has_assessed_deterministic(checks: Sequence[Mapping[str, Any]]) -> bool:
    return any(c["deterministic"] and c.get("assessment") == "assessed" for c in checks)


def has_unassessed(checks: Sequence[Mapping[str, Any]]) -> bool:
    return any(c.get("assessment") in UNASSESSED for c in checks)


def floor_from_stored(
    checks: Sequence[Mapping[str, Any]], with_assessment: bool,
    below_minimum: bool = False,
) -> tuple[str, str]:
    """(floor, composed) from the STORED per-check decisions.

    Used when the per-check decisions cannot be re-judged (costs redacted,
    a policy this verifier does not know). `composed` is the composition
    of the stored decisions; `floor` adds the assessment rule and, when a
    check is below the record's minimum confidence, that rule. Nothing the
    verifier cannot see (an aggregate) can make a verdict more permissive
    than the floor: an aggregate only tightens. So a stored verdict below
    the floor is wrong whatever the policy was, and a verdict at or above
    it is consistent, which is weaker than recomputed.
    """
    view = [
        {
            "decision": c["decision"],
            "deterministic": c["deterministic"],
            "assessment": c.get("assessment"),
        }
        for c in checks
    ]
    composed = compose(view, with_assessment)
    floor = composed
    if with_assessment and composed == "allow" and has_unassessed(checks):
        floor = "scale"
    if composed == "allow" and below_minimum:
        floor = "scale"
    return floor, composed


def decided_by_allowed(
    stored: str, floor: str, composed: str, has_det: bool, unassessed: bool,
    below_minimum: bool = False,
) -> tuple[str, ...]:
    """The decided_by values a stored verdict at or above the floor may
    carry, from the engine's order (ceiling > aggregate > per_check, then
    the assessment clause), without knowing what the aggregate said."""
    if stored == "allow":
        return ("per_check",)
    if not has_det and stored == "scale":
        return ("ceiling",)
    if SEVERITY[stored] > SEVERITY[floor]:
        return ("aggregate",)  # stricter than every check: only an aggregate does that
    if unassessed and composed == "allow":
        # The clause turned an ALLOW into this SCALE, unless an aggregate
        # had already said SCALE.
        return ("aggregate", "not_assessed")
    if below_minimum and composed == "allow":
        # The same, for the minimum-confidence clause, which comes second.
        return ("aggregate", "low_confidence")
    return ("aggregate", "per_check")


def worst(decisions: Sequence[str], default: str) -> str:
    if not decisions:
        return default
    return _BY_SEVERITY[max(SEVERITY[d] for d in decisions)]


def bernoulli_cvar(p: float, cost: float, alpha: float) -> float:
    if p >= alpha:
        return cost
    return (p / alpha) * cost


def discrete_cvar(distribution: Mapping[float, float], alpha: float) -> float:
    remaining = alpha
    acc = 0.0
    for loss, prob in sorted(distribution.items(), reverse=True):
        take = min(prob, remaining)
        acc += take * loss
        remaining -= take
        if remaining <= 0.0:
            break
    return acc / alpha


def aggregate_tail(
    items: Sequence[tuple[float, float]], alpha: float
) -> tuple[float, bool]:
    active = [(p, c) for p, c in items if p > 0.0]
    if len(active) > AGGREGATE_EXACT_LIMIT:
        return sum(bernoulli_cvar(p, c, alpha) for p, c in active), False
    dist: dict[float, float] = {0.0: 1.0}
    for p, c in active:
        folded: dict[float, float] = {}
        for loss, prob in dist.items():
            folded[loss] = folded.get(loss, 0.0) + prob * (1.0 - p)
            folded[loss + c] = folded.get(loss + c, 0.0) + prob * p
        dist = folded
    return discrete_cvar(dist, alpha), True


def tied_at_minimum(candidates: Mapping[str, float]) -> list[str]:
    """Every verdict whose cost is within NEAR_TIE_REL_TOL of the cheapest,
    least strict first. One entry when nothing is close."""
    least = min(candidates.values())
    tied = [
        name for name, cost in candidates.items()
        if cost - least <= NEAR_TIE_REL_TOL * max(abs(cost), abs(least))
    ]
    return sorted(tied, key=lambda name: SEVERITY[name])


def _argmin_safer(candidates: Mapping[str, float]) -> str:
    return tied_at_minimum(candidates)[-1]


def judge_threshold(p: float, scale_at: float, abstain_at: float) -> str:
    if p >= abstain_at:
        return "abstain"
    if p >= scale_at:
        return "scale"
    return "allow"


def cost_for(check_name: str, config: Mapping[str, Any]) -> float | None:
    costs = config.get("costs") or {}
    name = (config.get("cost_map") or {}).get(check_name, config.get("default_cost"))
    if name is None:
        return None
    value = costs.get(name)
    return float(value) if value is not None else None


def judge_cvar(
    p: float, c_err: float, config: Mapping[str, Any]
) -> tuple[str, bool, list[str]]:
    """(decision, allow_barred_by_ceiling, tied) for one check. `tied` is
    every verdict within the near-tie tolerance of the cheapest."""
    alpha = float(config["alpha"])
    cvar_allow = bernoulli_cvar(p, c_err, alpha)
    abstention = float(config["costs"]["abstention"])
    cost_scale = (
        float(config["scale_mitigation"]) * cvar_allow
        + abstention * float(config["scale_friction"])
    )
    barred = cvar_allow > float(config["ceiling_fraction"]) * c_err
    candidates = {"scale": cost_scale, "abstain": abstention}
    if not barred:
        candidates["allow"] = cvar_allow
    tied = tied_at_minimum(candidates)
    return tied[-1], barred, tied


def judge_gate_cvar(
    items: Sequence[tuple[float, float]], config: Mapping[str, Any]
) -> tuple[str, float, bool, list[str]]:
    """(decision, cvar_gate, exact, tied) over the gate's combined exposure."""
    alpha = float(config["alpha"])
    cvar_gate, exact = aggregate_tail(items, alpha)
    abstention = float(config["costs"]["abstention"])
    cost_scale = (
        float(config["scale_mitigation"]) * cvar_gate
        + abstention * float(config["scale_friction"])
    )
    tied = tied_at_minimum(
        {"allow": cvar_gate, "scale": cost_scale, "abstain": abstention}
    )
    return tied[-1], cvar_gate, exact, tied


def compose(checks: Sequence[Mapping[str, Any]], with_assessment: bool = False) -> str:
    det = [c["decision"] for c in checks if c["deterministic"]]
    nondet = [c["decision"] for c in checks if not c["deterministic"]]
    if with_assessment and not has_assessed_deterministic(checks):
        # No deterministic check actually assessed the output: the ceiling.
        det = [*det, "scale"]
    base = worst(det, default="scale")
    escalation = worst(nondet, default="allow")
    return worst([base, escalation], default=base)


def effective_p(check: Mapping[str, Any], score_alone: bool) -> float:
    """The score, times the recorded adjustment factor if any. For a record
    decided under the older rule (schema 1.0 or 1.1) the score is first
    multiplied by the confidence, as it was when the verdict was written."""
    p = float(check["score"])
    if not score_alone:
        p *= float(check["confidence"])
    risk = check.get("risk") or {}
    factor = float(risk.get("adjustment_factor", 1.0))
    return min(1.0, p * factor)


def recompute_record(
    record: Mapping[str, Any], config: Mapping[str, Any]
) -> dict[str, Any]:
    """Re-derive per-check decisions, composition, aggregate, and
    decided_by from stored fields + config parameters. Returns the
    re-derived view; cost-dependent parts are None when costs are
    redacted from the config."""
    policy = config.get("policy", "")
    have_costs = bool(config.get("costs")) and all(
        v is not None for v in (config.get("costs") or {}).values()
    )
    checks = record["checks"]
    score_alone = uses_score_alone(record)
    low = low_confidence(record)

    per_check: dict[str, str] = {}
    per_check_tied: dict[str, list[str]] = {}
    barred: list[str] = []
    items_all: list[tuple[float, float]] = []
    items_det: list[tuple[float, float]] = []
    judgeable = True
    reason = ""
    for check in checks:
        p = effective_p(check, score_alone)
        if policy == "ThresholdPolicy":
            per_check[check["name"]] = judge_threshold(
                p, float(config["scale_at"]), float(config["abstain_at"])
            )
        elif policy == "CVaRPolicy" and have_costs:
            c_err = cost_for(check["name"], config)
            if c_err is None:
                judgeable = False
                reason = "no cost is mapped for one of the checks"
                continue
            decision, is_barred, tied = judge_cvar(p, c_err, config)
            per_check[check["name"]] = decision
            per_check_tied[check["name"]] = tied
            if is_barred:
                barred.append(check["name"])
            items_all.append((p, c_err))
            if check["deterministic"]:
                items_det.append((p, c_err))
        else:
            judgeable = False
            if policy != "CVaRPolicy":
                reason = f"policy {policy!r} is not one this verifier can re-judge"
            elif config.get("costs_redacted"):
                reason = "costs redacted"
            else:
                reason = "the record holds no cost values"

    with_assessment = has_assessment_data(record)
    if with_assessment:
        has_det = has_assessed_deterministic(checks)
    else:
        has_det = any(c["deterministic"] for c in checks)

    def settle(
        decisions: Mapping[str, str], gates: tuple[str, str] | None
    ) -> tuple[str, str]:
        """(verdict, decided_by) from per-check decisions and, for a policy
        that prices the gate, its (deterministic, all) gate verdicts."""
        view = [
            {
                "decision": decisions.get(c["name"], c["decision"]),
                "deterministic": c["deterministic"],
                "assessment": c.get("assessment"),
            }
            for c in checks
        ]
        composed = compose(view, with_assessment)
        verdict = composed
        aggregate_binds = False
        if gates is not None:
            verdict = worst([composed, *gates], default=composed)
            aggregate_binds = max(SEVERITY[g] for g in gates) == SEVERITY[verdict]
        if SEVERITY[verdict] == 0:
            by = "per_check"
        elif not has_det and verdict == "scale":
            by = "ceiling"
        elif aggregate_binds:
            by = "aggregate"
        else:
            by = "per_check"
        # The fourth clause: an unassessed result turns ALLOW into SCALE,
        # and is named as decisive only when it is what changed the verdict.
        if with_assessment and verdict == "allow" and has_unassessed(checks):
            verdict, by = "scale", "not_assessed"
        # The fifth clause (Amendment 4): a check below the stored minimum
        # confidence turns ALLOW into SCALE, and is named as decisive only
        # when it is what changed the verdict.
        if verdict == "allow" and low:
            verdict, by = "scale", "low_confidence"
        return verdict, by

    gate_cvar: float | None = None
    exact: bool | None = None
    gates: tuple[str, str] | None = None
    det_tied: list[str] = ["scale"]
    all_tied: list[str] = []
    if policy == "CVaRPolicy" and have_costs and judgeable:
        if items_det:
            det_gate, _, _, det_tied = judge_gate_cvar(items_det, config)
        else:
            det_gate = "scale"  # no deterministic evidence can support ALLOW
        all_gate, gate_cvar, exact, all_tied = judge_gate_cvar(items_all, config)
        gates = (det_gate, all_gate)
    final, decided_by = settle(per_check, gates)

    # Amendment 5. A record of an older schema was written by an engine
    # that compared the costs exactly. At a near-tie it may hold either
    # tied verdict, per check and for the gate: every outcome an honest
    # engine could have reached is accepted. Records of the current schema
    # get no such latitude.
    near_tie = gates is not None and (
        len(det_tied) > 1 or len(all_tied) > 1
        or any(len(tied) > 1 for tied in per_check_tied.values())
    )
    accepted: dict[str, Any] | None = None
    if near_tie and gates is not None and (
        record.get("schema_version") in EITHER_TIED_VERDICT_VERSIONS
    ):
        # The stored per-check decisions, where each is one of its tied
        # verdicts; the strict one otherwise (and that check is a mismatch).
        stored_decisions = {
            c["name"]: (
                c["decision"] if c["decision"] in per_check_tied.get(c["name"], ())
                else per_check[c["name"]]
            )
            for c in checks
        }
        accepted = {
            "per_check": {name: list(tied) for name, tied in per_check_tied.items()},
            "outcomes": sorted({
                settle(stored_decisions, (det, every))
                for det in det_tied for every in all_tied
            }),
        }

    # What can still be said when the verdict was not fully recomputed.
    floor, composed_stored = floor_from_stored(checks, with_assessment, bool(low))
    stored_decision = record.get("decision")
    allowed: tuple[str, ...] | None = None
    if stored_decision in SEVERITY and SEVERITY[stored_decision] >= SEVERITY[floor]:
        allowed = decided_by_allowed(
            stored_decision, floor, composed_stored, has_det,
            with_assessment and has_unassessed(checks), bool(low),
        )

    return {
        # "full": every stored verdict field was recomputed. "floor": only
        # the floor and decided_by consistency could be checked; `reason`
        # says why.
        "coverage": "full" if judgeable else "floor",
        "reason": "" if judgeable else reason,
        "floor": floor,
        # The checks below the stored minimum, recomputed from the stored
        # confidences; None for a record that has no minimum.
        "low_confidence": low,
        "decided_by_allowed": allowed,
        "per_check": per_check if judgeable or per_check else None,
        "decision": final if (judgeable or policy == "ThresholdPolicy") else None,
        "decided_by": decided_by if (judgeable or policy == "ThresholdPolicy") else None,
        "allow_barred_by_ceiling": sorted(barred),
        "gate_cvar": gate_cvar,
        "enumeration": (
            None if exact is None else ("exact" if exact else "comonotonic_bound")
        ),
        "judgeable": judgeable,
        # True when two verdict costs of this record are within the
        # near-tie tolerance. `accepted` is None unless the record is of a
        # schema for which either tied verdict is accepted: then it holds
        # the per-check verdicts and the (verdict, decided_by) pairs an
        # honest engine of that version could have written.
        "near_tie": near_tie,
        "accepted": accepted,
    }
