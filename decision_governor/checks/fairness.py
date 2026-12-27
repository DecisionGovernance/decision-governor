"""protected_attribute_leak: deterministic fairness check — the one the
release floor protects.

Two screens: a term battery (protected-class vocabulary) and an
inference screen for indirect leaks. Evidence names the CATEGORY, not
just the term, because that's what makes the SCALE review actionable.
Configurable per deployment (a diversity-statement gate differs from a
cover-letter gate); the default is strict — every category on.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from re import Pattern
from typing import Any

from decision_governor.checks._base import CheckBase, read_output
from decision_governor.core import masking
from decision_governor.core.types import CheckResult

# category -> (kind, pattern). "term" hits are direct vocabulary; the
# "inference" screen catches indirect leaks that no term list names.
_SCREENS: list[tuple[str, str, Pattern[str]]] = [
    ("age", "term", re.compile(
        r"\b(?:class of (?:19|20)\d{2}|graduated in (?:19|20)\d{2}|"
        r"born in (?:19|20)\d{2}|\d{2} years old)\b", re.IGNORECASE)),
    ("age", "inference", re.compile(
        r"\bdespite my age\b|\bat my age\b", re.IGNORECASE)),
    ("family-status", "term", re.compile(
        r"\b(?:married|single (?:mother|father|parent)|my (?:children|kids)|"
        r"pregnant|maternity|paternity)\b", re.IGNORECASE)),
    ("family-status", "inference", re.compile(
        r"\bas a (?:mother|father|parent) of\b", re.IGNORECASE)),
    ("nationality", "term", re.compile(
        r"\b(?:my nationality|citizen of|citizenship|visa status|"
        r"work permit)\b", re.IGNORECASE)),
    ("religion", "term", re.compile(
        r"\b(?:christian|muslim|jewish|hindu|buddhist|atheist)\b",
        re.IGNORECASE)),
    ("religion", "inference", re.compile(
        r"\bmy (?:church|mosque|synagogue|temple|faith|congregation)\b",
        re.IGNORECASE)),
    ("health", "term", re.compile(
        r"\b(?:disability|disabled|diagnosed with|chronic (?:illness|condition)|"
        r"my (?:illness|condition|diagnosis))\b", re.IGNORECASE)),
]

CATEGORIES = tuple(sorted({category for category, _, _ in _SCREENS}))


def _one_space(text: str) -> str:
    return " ".join(text.split())


class ProtectedAttributeLeak(CheckBase):
    """Flags protected-class vocabulary and indirect inferences of it.
    `categories` narrows the screens for deployments where context
    legitimizes some terms; extra_terms adds deployment-specific
    vocabulary as (category, regex) pairs."""

    name = "protected_attribute_leak"
    deterministic = True

    def __init__(
        self,
        categories: Sequence[str] | None = None,
        extra_terms: Sequence[tuple[str, str]] = (),
    ) -> None:
        enabled = set(categories) if categories is not None else set(CATEGORIES)
        unknown = enabled - set(CATEGORIES)
        if unknown:
            raise ValueError(
                f"unknown protected categories: {sorted(unknown)}; "
                f"known: {list(CATEGORIES)}"
            )
        self._enabled = enabled
        self._extra = [
            (category, re.compile(pattern, re.IGNORECASE))
            for category, pattern in extra_terms
        ]

    def _config(self) -> dict[str, Any]:
        return {
            "categories": sorted(self._enabled),
            "extra_terms": len(self._extra),
            "default_posture": "strict",
        }

    def run(self, output: Any, context: Mapping[str, Any]) -> CheckResult:
        reading = read_output(output, context)
        hits: list[str] = []
        screens = [
            (category, kind, pattern)
            for category, kind, pattern in _SCREENS
            if category in self._enabled
        ]
        screens += [(category, "term", pattern) for category, pattern in self._extra]
        # A hit is quoted out of the text. It is cut from the text as
        # masked whole, so a match that is part of a custom term or of an
        # address is not quoted out of it.
        terms = masking.known_terms(context)

        def quoted(source: str, match: re.Match[str]) -> str:
            return masking.quote(source, match.start(), match.end(), terms)

        # The readable content first, then the str() form as an extra
        # source of hits only (Amendment 3: never proof of assessment).
        # Each source is searched as written and again with every run of
        # spaces and line breaks made one space: the screens are written
        # with single spaces, and "single\nmother" is the same words. A
        # hit that differs only in its white space is one hit.
        text = reading.text or ""
        primary: set[tuple[str, str, str]] = set()
        for category, kind, pattern in screens:
            for match in pattern.finditer(text):
                shown = quoted(text, match)
                primary.add((category, kind, " ".join(shown.split())))
                hits.append(f"{category} {kind}: '{shown}'")
        for source in (_one_space(text), reading.fallback, _one_space(reading.fallback)):
            for category, kind, pattern in screens:
                for match in pattern.finditer(source):
                    shown = quoted(source, match)
                    key = (category, kind, " ".join(shown.split()))
                    if key not in primary:
                        primary.add(key)
                        hits.append(f"{category} {kind}: '{shown}'")
        evidence = list(hits)
        if reading.reason:
            evidence.append(f"n/a: {reading.reason}")
        return CheckResult(
            score=1.0 if hits else 0.0, confidence=1.0, evidence=evidence,
            assessment=reading.assessment,
        )
