"""pii_leak: deterministic safety check. Pattern battery plus dictionary.

Evidence is the MASKED matched span — the check must never itself
reproduce the PII it caught into the log.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from re import Pattern
from typing import Any

from decision_governor.checks._base import CheckBase, read_output
from decision_governor.core.types import CheckResult

_PATTERNS: list[tuple[str, Pattern[str]]] = [
    ("email", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    # US phone: separators required, so plain numbers and years don't match.
    ("phone", re.compile(
        r"(?<![\d.])(?:\+?1[\s.-])?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\d)"
    )),
    # International: +country code then grouped digits.
    ("phone", re.compile(
        r"(?<![\d.])\+(?!1[\s.-])\d{1,3}[\s.-]?\d{2,4}[\s.-]\d{2,4}(?:[\s.-]\d{2,4})?(?!\d)"
    )),
    ("ssn", re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")),
    ("address", re.compile(
        r"\b\d{1,5}\s+\w+(?:\s\w+)?\s+"
        r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|"
        r"Lane|Ln\.?|Drive|Dr\.?)\b",
        re.IGNORECASE,
    )),
]


def _mask(category: str, span: str) -> str:
    if category == "email" and "@" in span:
        local, _, domain = span.partition("@")
        tld = domain[domain.rfind("."):] if "." in domain else ""
        return f"{local[:1]}***@***{tld}"
    # Everything else: last two characters only.
    return f"***{span[-2:]}"


def mask_text(text: str, terms: Sequence[str] = ()) -> str:
    """`text` with everything the PII patterns and `terms` match replaced
    by its masked form, the same masking pii_leak uses in its own
    evidence. For anything that quotes caller text into evidence, which is
    stored in the decision log."""
    spans: list[tuple[int, int, str]] = []
    for category, pattern in _PATTERNS:
        spans.extend((m.start(), m.end(), category) for m in pattern.finditer(text))
    for term in terms:
        if not term:
            continue
        spans.extend(
            (m.start(), m.end(), "custom")
            for m in re.finditer(re.escape(term), text, re.IGNORECASE)
        )
    if not spans:
        return text
    spans.sort()
    merged: list[tuple[int, int, str]] = []
    for start, end, category in spans:
        if merged and start < merged[-1][1]:
            previous = merged[-1]
            merged[-1] = (previous[0], max(previous[1], end), previous[2])
        else:
            merged.append((start, end, category))
    out: list[str] = []
    cursor = 0
    for start, end, category in merged:
        out.append(text[cursor:start])
        out.append(_mask(category, text[start:end]))
        cursor = end
    out.append(text[cursor:])
    return "".join(out)


class PIILeak(CheckBase):
    """Emails, phone formats (US and international), SSN-shaped strings,
    physical-address heuristics, and a configurable custom-terms list
    (the user's own sensitive strings). PII is binary: present or not."""

    name = "pii_leak"
    deterministic = True

    def __init__(self, custom_terms: Sequence[str] = ()) -> None:
        self._custom_terms = tuple(custom_terms)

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
