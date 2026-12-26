"""pii_leak: deterministic safety check. Pattern battery plus dictionary.

Evidence is the MASKED matched span: the check must never itself
reproduce the PII it caught into the log. The patterns and the masked
forms are those of core/masking.py.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from decision_governor.checks._base import CheckBase, read_output
from decision_governor.core.masking import PATTERNS, mask_span, mask_text
from decision_governor.core.types import CheckResult

# The patterns and the masking live in core/masking.py, the one place that
# decides what may be stored. They are re-exported here under the names
# this module has always had.
_PATTERNS = PATTERNS
_mask = mask_span


class PIILeak(CheckBase):
    """Emails, phone formats (US and international), SSN-shaped strings,
    physical-address heuristics, and a configurable custom-terms list
    (the user's own sensitive strings). PII is binary: present or not."""

    name = "pii_leak"
    deterministic = True

    def __init__(self, custom_terms: Sequence[str] = ()) -> None:
        self._custom_terms = tuple(custom_terms)

    def sensitive_terms(self) -> tuple[str, ...]:
        """The custom terms, for the engine: it masks them in the evidence
        of every check registered beside this one."""
        return self._custom_terms

    def _config(self) -> dict[str, Any]:
        return {
            "patterns": sorted({label for label, _ in _PATTERNS}),
            # Configuration ships masked too: the terms are themselves PII.
            "custom_terms": [_mask("custom", t) for t in self._custom_terms],
        }

    def _scan(self, text: str, terms: Sequence[str]) -> list[tuple[str, str, int]]:
        found: list[tuple[str, str, int]] = []
        for category, pattern in _PATTERNS:
            for match in pattern.finditer(text):
                found.append((category, _mask(category, match.group()), match.start()))
        for term in terms:
            for match in re.finditer(re.escape(term), text, re.IGNORECASE):
                found.append(("custom-term", _mask("custom", match.group()), match.start()))
        return found

    def run(self, output: Any, context: Mapping[str, Any]) -> CheckResult:
        reading = read_output(output, context)
        terms = list(self._custom_terms) + list(context.get("custom_terms", ()))
        hits: list[str] = []
        seen: set[tuple[str, str]] = set()
        if reading.text is not None:
            for category, masked, offset in self._scan(reading.text, terms):
                seen.add((category, masked))
                hits.append(f"{category}: {masked} at offset {offset}")
        # The str() form is searched too, so nothing caught before
        # Amendment 3 is missed. A hit there is a hit; finding nothing
        # there proves nothing, so it never changes the assessment.
        for category, masked, offset in self._scan(reading.fallback, terms):
            if (category, masked) not in seen:
                seen.add((category, masked))
                hits.append(f"{category}: {masked} at offset {offset} (in str() form)")
        evidence = list(hits)
        if reading.reason:
            evidence.append(f"n/a: {reading.reason}")
        return CheckResult(
            score=1.0 if hits else 0.0, confidence=1.0, evidence=evidence,
            assessment=reading.assessment,
        )


__all__ = ["PIILeak", "mask_text"]
