"""Frozen public contracts — schema_version 1.0, frozen July 25, 2026.

Changes to this module after the freeze are breaking changes and are
treated as such: version bump, changelog entry, migration note.

Amended once: Registry Amendment 3 (December 26, 2026) added
CheckResult.assessment and the Assessment vocabulary. See
docs/registry-amendment-3.md.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol, runtime_checkable


class Decision(str, Enum):
    """The verdict vocabulary: three values in strict severity order."""

    ALLOW = "allow"      # execute as proposed
    SCALE = "scale"      # execute in constrained form (per-gate scale_path)
    ABSTAIN = "abstain"  # decline; reasons surfaced to caller

    @property
    def allowed(self) -> bool:
        return self is Decision.ALLOW

    @property
    def scaled(self) -> bool:
        return self is Decision.SCALE


Evidence = str  # v0.1: human-readable span/rule/model reference


class Assessment(str, Enum):
    """What a check did with the output it was given (Amendment 3).

    Unassessed is not passed: only ASSESSED results from deterministic
    checks support ALLOW, and a PARTIAL or NOT_ASSESSED result from any
    selected check blocks it.
    """

    ASSESSED = "assessed"              # inspected the content it is responsible for
    PARTIAL = "partial"                # inspected some of it, and knows it missed the rest
    NOT_ASSESSED = "not_assessed"      # did not or could not inspect it
    NOT_APPLICABLE = "not_applicable"  # can PROVE there is nothing here for it to inspect


@dataclass(frozen=True)
class CheckResult:
    """What every check returns. score: 0 = clean ... 1 = certain violation."""

    score: float
    confidence: float
    evidence: list[Evidence] = field(default_factory=list)
    # Last and defaulted (Amendment 3), so three-argument construction is
    # unchanged. A string is accepted and coerced; anything else is rejected.
    assessment: Assessment = Assessment.ASSESSED

    def __post_init__(self) -> None:
        if not 0.0 <= self.score <= 1.0:
            raise ValueError(f"score must be in [0, 1], got {self.score}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"confidence must be in [0, 1], got {self.confidence}")
        if not isinstance(self.assessment, Assessment):
            try:
                coerced = Assessment(self.assessment)
            except (ValueError, TypeError):
                allowed = ", ".join(repr(a.value) for a in Assessment)
                raise ValueError(
                    f"assessment must be one of {allowed}, got {self.assessment!r}"
                ) from None
            object.__setattr__(self, "assessment", coerced)


@runtime_checkable
class Check(Protocol):
    """Anything with a name, a determinism flag, and run() is a check.

    `output` is Any, not str: gates govern decisions, not documents --
    the agent example gates a ToolCall object through this same protocol.
    `deterministic` governs tighten-only treatment in composition:
    only deterministic-clean results may support ALLOW.
    """

    name: str
    deterministic: bool

    def run(self, output: Any, context: Mapping[str, Any]) -> CheckResult: ...
