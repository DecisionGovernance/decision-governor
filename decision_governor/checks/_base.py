"""Check base plumbing: the conveniences every G-3 check leans on."""
from __future__ import annotations

import warnings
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
    anything else falls back to its str() form, with a warning.

    The str() of an object is not a reading of it: a check that relies on
    this fallback has not inspected the output and must not report it as
    assessed. Built-in checks use read_output() instead. A caller holding
    a response object should pass its text to the gate, not the object.
    """
    if isinstance(output, str):
        return output
    text = getattr(output, "text", None)
    if isinstance(text, str):
        return text
    warnings.warn(
        f"extract_text() fell back to str() for an output of type "
        f"{type(output).__name__}. That is not a reading of the object: a check "
        "using this text should return assessment='not_assessed', or use "
        "read_output().",
        UserWarning,
        stacklevel=2,
    )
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

# How many items (containers, keys and leaves, counting a shared one each
# time it is reached) the walk visits before it admits it stopped. Without
# it, a structure that reuses its own parts, such as node = [node, node]
# repeated 31 times, is within MAX_WALK_DEPTH and has two billion leaves.
MAX_WALK_ITEMS = 50_000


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
    parts     for structured data, the keys and leaves in the order the
              walk met them; `text` is these joined by line breaks. A check
              that looks for a pattern can ask whether one lies across two
              neighbours (pii_leak does). Empty otherwise.
    """

    text: str | None
    complete: bool
    reason: str
    fallback: str
    plain: bool
    parts: tuple[str, ...] = ()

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


def _over_budget_gap() -> str:
    return f"more than {MAX_WALK_ITEMS} items (the rest were not read)"


def _walk(
    node: Any, parts: list[str], seen: set[int], depth: int, gaps: list[str],
    budget: list[int],
) -> None:
    """Collect every key and scalar leaf of a nested structure as text.
    Anything not handled is recorded in `gaps`, never silently skipped.

    `budget` is a one-item list holding how many more items may be
    visited. When it runs out the walk stops everywhere at once and says
    so in `gaps`; what was collected before that is kept.
    """
    if budget[0] <= 0:
        gap = _over_budget_gap()
        if gap not in gaps:
            gaps.append(gap)
        budget[0] = -1
        return
    budget[0] -= 1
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
                _walk(key, parts, seen, depth + 1, gaps, budget)   # keys can hold PII too
                _walk(value, parts, seen, depth + 1, gaps, budget)
                if budget[0] < 0:
                    break
        else:
            for item in node:
                _walk(item, parts, seen, depth + 1, gaps, budget)
                if budget[0] < 0:
                    break
        seen.discard(id(node))
        return
    gaps.append(f"a value of type {type(node).__name__}")


def _declared_modality(output: Any, context: Mapping[str, Any]) -> str | None:
    """A modality stated by the output itself, else by the context."""
    declared = getattr(output, "modality", None)
    if isinstance(declared, str):
        return declared
    from_context = context.get("output_modality")
    return from_context if isinstance(from_context, str) else None


_STRUCTURES = (Mapping, list, tuple, AbstractSet)


def _walk_structure(output: Any) -> tuple[list[str], list[str], bool]:
    """(parts, gaps, within_budget) for a mapping, list, tuple or set."""
    parts: list[str] = []
    gaps: list[str] = []
    budget = [MAX_WALK_ITEMS]
    _walk(output, parts, set(), 0, gaps, budget)
    return parts, gaps, budget[0] >= 0


def read_output(output: Any, context: Mapping[str, Any]) -> Reading:
    """Decide what of `output` a deterministic text check can honestly read.

    Only two things can be read COMPLETELY (Amendment 3 and its follow-up):
    a string, and structured data (mappings, lists, tuples, sets) the
    walker gets all the way through, keys and nested values alike.

    - Anything that declares a non-text modality, on itself or through
      context["output_modality"], is not read at all. That includes a
      string or a str subclass: a base64 image is characters, not text.
    - An object with a `.text` attribute is searched, and the reading is
      INCOMPLETE: its other fields were not read.
    - Raw bytes and unknown objects are not read.

    Whatever was not read, the output's str() form is offered as
    `fallback`: an extra place to find hits, never proof of reading.
    The one exception is a structure with more than MAX_WALK_ITEMS items:
    its str() form is as large as the walk that was cut short, so it is
    not built, and `fallback` is empty.
    """
    walked: tuple[list[str], list[str], bool] | None = None
    if isinstance(output, str):
        fallback = output
    elif isinstance(output, _STRUCTURES):
        walked = _walk_structure(output)
        fallback = _safe_str(output) if walked[2] else ""
    else:
        fallback = _safe_str(output)
    declared = _declared_modality(output, context)
    if declared is not None and declared != "text":
        return Reading(
            None, False, f"output is declared as modality {declared!r}, which this check "
            "cannot read", fallback, False,
        )
    if isinstance(output, str):
        return Reading(output, True, "", "", True)
    if isinstance(output, (bytes, bytearray, memoryview)):
        return Reading(None, False, "raw bytes are not decoded or read", fallback, False)
    if walked is not None:
        parts, gaps, _ = walked
        if not parts:
            reason = "structured output held nothing readable"
            if gaps:
                reason += f" ({', '.join(sorted(set(gaps)))})"
            return Reading(None, False, reason, fallback, False)
        if gaps:
            return Reading(
                "\n".join(parts), False,
                f"structured output not fully read: {', '.join(sorted(set(gaps)))}",
                fallback, False, tuple(parts),
            )
        return Reading("\n".join(parts), True, "", fallback, False, tuple(parts))
    text = getattr(output, "text", None)
    if isinstance(text, str):
        return Reading(
            text, False,
            f"only the .text attribute of this {type(output).__name__} was read; its "
            "other fields were not (pass the text itself to have it fully assessed)",
            fallback, True,
        )
    return Reading(
        None, False,
        f"output of type {type(output).__name__} has no readable text", fallback, False,
    )


class CheckBase:
    """Mixin under the frozen Check protocol: name, deterministic flag,
    describe() for the audit bundle's model-pins section, skip() for
    output the check did not or could not inspect (not_assessed, which
    blocks ALLOW), and not_applicable() for the rare provable case."""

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
