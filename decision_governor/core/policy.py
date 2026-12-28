"""Policy protocol and the hand-checkable reference policy.

Division of labor, kept crisp: a policy judges *one* check result; the
engine owns composition. That boundary is what lets CVaRPolicy (G-2)
swap in later without touching the engine.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from decision_governor.core.types import CheckResult, Decision

# Registry Amendment 4. A policy declares the least confidence a check may
# report and still be beside an ALLOW; the engine applies it. This default is
# a policy choice, not a measured optimum: the probabilities checks report
# are not calibrated (docs/registry-amendment-4.md says how it was chosen).
DEFAULT_MIN_CONFIDENCE = 0.8


def checked_min_confidence(value: object) -> float:
    """`value` as a minimum confidence, or ValueError naming the field."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or math.isnan(value)
        or not 0.0 <= value <= 1.0
    ):
        raise ValueError(f"min_confidence must be a number in [0, 1], got {value!r}")
    return float(value)


@runtime_checkable
class Policy(Protocol):
    """Anything with judge() is a policy.

    A policy may additionally define judge_gate(records, context) ->
    Decision | None to price the gate's combined exposure across all
    selected checks (CVaRPolicy does). When present, the engine evaluates
    it once on deterministic records and once on all records, then takes
    the stricter result with the per-check composition. That structural
    max prevents learned records from relaxing a gate-level verdict.

    A policy may also declare `min_confidence`, a number in [0, 1]
    (Amendment 4). The engine turns an ALLOW into a SCALE when any
    selected check reports a confidence below it. A policy that declares
    none gets DEFAULT_MIN_CONFIDENCE; 0 switches the clause off.
    """

    def judge(
        self, check_name: str, result: CheckResult, context: Mapping[str, Any]
    ) -> Decision: ...


@dataclass(frozen=True)
class ThresholdPolicy:
    """risk = score, judged against two fixed thresholds.

    Not a throwaway: the arithmetic is checkable in your head, which keeps
    the engine's property tests legible, and zero-dependency users get a
    sane default.

    The confidence is not part of the risk (Amendment 4): multiplying by
    it made a less certain result look safer. It is read only through
    `min_confidence`, which the engine applies.
    """

    scale_at: float = 0.25
    abstain_at: float = 0.60
    min_confidence: float = DEFAULT_MIN_CONFIDENCE

    def __post_init__(self) -> None:
        checked_min_confidence(self.min_confidence)
        if not 0.0 <= self.scale_at <= self.abstain_at <= 1.0:
            raise ValueError(
                "ThresholdPolicy requires 0 <= scale_at <= abstain_at <= 1, got "
                f"scale_at={self.scale_at}, abstain_at={self.abstain_at}."
            )

    def judge(
        self, check_name: str, result: CheckResult, context: Mapping[str, Any]
    ) -> Decision:
        risk = result.score
        if risk >= self.abstain_at:
            return Decision.ABSTAIN
        if risk >= self.scale_at:
            return Decision.SCALE
        return Decision.ALLOW
