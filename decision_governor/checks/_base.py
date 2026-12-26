"""Check base plumbing: the conveniences every G-3 check leans on."""
from __future__ import annotations

from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from typing import Any

from decision_governor.core.types import Assessment, CheckResult


def clamp01(x: float) -> float:
    """No check may emit an out-of-range score, even by bug."""
    if x < 0.0:
        return 0.0
    if x > 1.0:
        return 1.0
    return x


def extract_text(output: Any) -> str:
    """str passes through; objects with a .text attribute contribute it;
    anything else is governed by its str() form (gates govern decisions,
    not documents — the object may be an action)."""
    if isinstance(output, str):
        return output
    text = getattr(output, "text", None)
    if isinstance(text, str):
        return text
    return str(output)


def modality_of(output: Any, context: Mapping[str, Any]) -> str:
    """Return a declared modality without guessing from an opaque payload.

    Outputs declare their own modality first, followed by the deployment's
    ``output_modality`` context value. The built-in text convenience is only
    for the shipped default; undeclared payloads remain ``"unknown"`` so they
    skip safely rather than being guessed into a check.
    """
    declared = getattr(output, "modality", None)
    if isinstance(declared, str):
        return declared
    context_modality = context.get("output_modality")
    if isinstance(context_modality, str):
        return context_modality
    if isinstance(output, str):
        return "text"
    if isinstance(getattr(output, "text", None), str):
        return "text"
    return "unknown"


# How deep the structured-data walk goes before it admits it stopped.
MAX_WALK_DEPTH = 32


@dataclass(frozen=True)
class Reading:
    """What a text check may search, and how much of the output that is.

    text      the readable content, or None when nothing could be read
    complete  False when part of the output was left unread (-> partial)
    reason    why the reading is missing or incomplete ("" otherwise)
    fallback  str(output) for non-string outputs: an EXTRA place to look
              for hits, never proof that the output was read (Amendment 3)
    plain     True when `text` is the output's own prose (a string or a
              .text attribute), False when it was gathered from a structure
    """

    text: str | None
    complete: bool
    reason: str
    fallback: str
    plain: bool

    @property
    def assessment(self) -> Assessment:
        if self.text is None:
            return Assessment.NOT_ASSESSED
        return Assessment.ASSESSED if self.complete else Assessment.PARTIAL


def _safe_str(output: Any) -> str:
    try:
        return str(output)
    except Exception:  # noqa: BLE001 — a broken __str__ must not crash a gate
        return ""


def _walk(node: Any, parts: list[str], seen: set[int], depth: int, gaps: list[str]) -> None:
    """Collect every key and scalar leaf of a nested structure as text.
    Anything not handled is recorded in `gaps`, never silently skipped."""
    if isinstance(node, str):
        parts.append(node)
        return
    if node is None or isinstance(node, (bool, int, float)):
        parts.append(str(node))
        return
    if isinstance(node, (Mapping, list, tuple, AbstractSet)):
        if depth >= MAX_WALK_DEPTH:
            gaps.append(f"nesting deeper than {MAX_WALK_DEPTH} levels")
            return
        if id(node) in seen:
            gaps.append("a cycle")
            return
        seen.add(id(node))
        if isinstance(node, Mapping):
            for key, value in node.items():
                _walk(key, parts, seen, depth + 1, gaps)   # keys can hold PII too
                _walk(value, parts, seen, depth + 1, gaps)
        else:
            for item in node:
                _walk(item, parts, seen, depth + 1, gaps)
        seen.discard(id(node))
        return
    gaps.append(f"a value of type {type(node).__name__}")


def read_output(output: Any, context: Mapping[str, Any]) -> Reading:
    """Decide what of `output` a deterministic text check can honestly read.

    A string is read whole. An object contributes its `.text` only when it
    is (or is not declared to be anything other than) text. Mappings,
    lists, tuples and sets are walked, keys and nested values alike. Raw
    bytes, declared non-text modalities and unknown objects are NOT read:
    their str() form is offered as `fallback` for extra hits only.
    """
    if isinstance(output, str):
        return Reading(output, True, "", "", True)
    fallback = _safe_str(output)
    if isinstance(output, (bytes, bytearray, memoryview)):
        return Reading(None, False, "raw bytes are not decoded or read", fallback, False)
    declared = getattr(output, "modality", None)
    if isinstance(declared, str) and declared != "text":
        return Reading(
            None, False, f"output declares modality {declared!r}, which this check cannot read",
            fallback, False,
        )
    if isinstance(output, (Mapping, list, tuple, AbstractSet)):
        parts: list[str] = []
        gaps: list[str] = []
        _walk(output, parts, set(), 0, gaps)
        if not parts:
            reason = "structured output held nothing readable"
            if gaps:
                reason += f" ({', '.join(sorted(set(gaps)))})"
            return Reading(None, False, reason, fallback, False)
        if gaps:
            return Reading(
                "\n".join(parts), False,
                f"structured output not fully read: {', '.join(sorted(set(gaps)))}",
                fallback, False,
            )
        return Reading("\n".join(parts), True, "", fallback, False)
    text = getattr(output, "text", None)
    if isinstance(text, str):
        context_modality = context.get("output_modality")
        if isinstance(context_modality, str) and context_modality != "text":
            return Reading(
                None, False,
                f"context declares output modality {context_modality!r}, "
                "which this check cannot read", fallback, False,
            )
        return Reading(text, True, "", fallback, True)
    return Reading(
        None, False,
        f"output of type {type(output).__name__} has no readable text", fallback, False,
    )


class CheckBase:
    """Mixin under the frozen Check protocol: name, deterministic flag,
    describe() for the audit bundle's model-pins section, and the skip()
    constructor for checks that don't apply to this output type."""

    name: str = ""
    deterministic: bool = False

    def describe(self) -> dict[str, Any]:
        """This check's configuration, exactly as G-4 will bundle it."""
        return {
            "name": self.name,
            "deterministic": self.deterministic,
            "class": type(self).__name__,
            "config": self._config(),
        }

    def _config(self) -> dict[str, Any]:
        return {}

    def skip(self, reason: str) -> CheckResult:
        """The check did not, or could not, inspect this output.

        Amendment 3: this is NOT a clean pass. The result carries
        assessment=not_assessed, and the engine will not ALLOW a gate that
        contains one. Score 0 means "no violation found", not "none exists".
        """
        return CheckResult(
            score=0.0, confidence=1.0, evidence=[f"n/a: {reason}"],
            assessment=Assessment.NOT_ASSESSED,
        )

    def not_applicable(self, reason: str) -> CheckResult:
        """The check can PROVE there is nothing in this output for it to
        inspect. Use only with that proof and a test for the case; when in
        doubt, use skip()."""
        return CheckResult(
            score=0.0, confidence=1.0, evidence=[f"n/a: {reason}"],
            assessment=Assessment.NOT_APPLICABLE,
        )
