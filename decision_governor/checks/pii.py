"""pii_leak: deterministic safety check. Pattern battery plus dictionary.

Evidence is the MASKED matched span: the check must never itself
reproduce the PII it caught into the log. The patterns and the masked
forms are those of core/masking.py.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from typing import Any

from decision_governor.checks._base import CheckBase, read_output
from decision_governor.core.masking import (
    PATTERNS,
    as_terms,
    mask_span,
    mask_text,
    term_pattern,
    terms_of,
)
from decision_governor.core.types import Assessment, CheckResult

# The patterns and the masking live in core/masking.py, the one place that
# decides what may be stored. They are re-exported here under the names
# this module has always had.
_PATTERNS = PATTERNS
# The email pattern, taken apart around its "@", for joined items only (see
# PIILeak._spans). tests/test_amendment6.py holds a property that this finds
# what the pattern in core/masking.py finds.
_EMAIL_LOCAL_CHAR = re.compile(r"[\w.+-]")
_EMAIL_AFTER_AT = re.compile(r"[\w-]+\.[\w.-]+")
# How far either side of an "@" is read. An address is at most 254
# characters long.
_EMAIL_WINDOW = 256


def _emails_by_at(text: str) -> list[tuple[int, int]]:
    """(start, end) of each email address in `text`, found from its "@".
    Time grows with the length of the text, not with its square."""
    found: list[tuple[int, int]] = []
    covered = 0
    at = text.find("@")
    while at != -1:
        domain = _EMAIL_AFTER_AT.match(text, at + 1, at + 1 + _EMAIL_WINDOW)
        if domain is not None and at >= covered:
            start = at
            floor = max(covered, at - _EMAIL_WINDOW)
            while start > floor and _EMAIL_LOCAL_CHAR.match(text[start - 1]):
                start -= 1
            if start < at:
                found.append((start, domain.end()))
                covered = domain.end()
        at = text.find("@", at + 1)
    return found
_mask = mask_span


class PIILeak(CheckBase):
    """Emails, phone formats (US and international), SSN-shaped strings,
    physical-address heuristics, and a configurable custom-terms list
    (the user's own sensitive strings). PII is binary: present or not.

    Custom terms, from the constructor or context["custom_terms"], are
    read as core/masking.py reads them: one string is one term, never its
    letters, and a term is found whatever the letter case and across any
    run of spaces or line breaks where it has a space.

    Structured data is read item by item. When a pattern or a term matches
    only once neighbouring items are joined (an address cut in two list
    items), no item holds it and nothing is counted as a finding, but the
    output is not clean either: the result is partial and says so."""

    name = "pii_leak"
    deterministic = True

    def __init__(self, custom_terms: Sequence[str] | str = ()) -> None:
        self._custom_terms = as_terms(custom_terms)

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

    def _spans(
        self, text: str, terms: Sequence[str], joined: bool = False
    ) -> list[tuple[str, str, int, int]]:
        """(category, masked form, start, end) for every match in `text`.

        `joined` is for text made by joining items with nothing between
        them. That can make one unbroken run of tens of thousands of word
        characters, on which the email pattern takes time that grows with
        the square of the run. An email address holds an "@", so there the
        pattern is tried only in a window around each one."""
        found: list[tuple[str, str, int, int]] = []
        for category, pattern in _PATTERNS:
            if joined and category == "email":
                found.extend(
                    (category, _mask(category, text[start:end]), start, end)
                    for start, end in _emails_by_at(text)
                )
                continue
            for match in pattern.finditer(text):
                found.append(
                    (category, _mask(category, match.group()), match.start(), match.end())
                )
        for term in terms:
            pattern_for_term = term_pattern(term)
            if pattern_for_term is None:
                continue
            for match in pattern_for_term.finditer(text):
                found.append(
                    ("custom-term", _mask("custom", match.group()), match.start(), match.end())
                )
        return found

    def _scan(self, text: str, terms: Sequence[str]) -> list[tuple[str, str, int]]:
        return [(category, masked, start) for category, masked, start, _ in self._spans(text, terms)]

    def _across_items(
        self, parts: Sequence[str], terms: Sequence[str], seen: set[tuple[str, str]]
    ) -> list[str]:
        """What matches only when neighbouring items are joined, with
        nothing or with one space between them: "category: masked form",
        each once. A match inside one item is not listed here, and
        neither is one already reported as a finding (`seen`)."""
        found: list[str] = []
        if len(parts) < 2:
            return found
        for separator in ("", " "):
            starts: list[int] = []
            position = 0
            for part in parts:
                starts.append(position)
                position += len(part) + len(separator)
            joined = separator.join(parts)
            for category, masked, start, end in self._spans(joined, terms, joined=True):
                index = bisect_right(starts, start) - 1
                if end > starts[index] + len(parts[index]) and (category, masked) not in seen:
                    line = f"{category}: {masked}"
                    if line not in found:
                        found.append(line)
        return found

    def run(self, output: Any, context: Mapping[str, Any]) -> CheckResult:
        reading = read_output(output, context)
        terms = [*self._custom_terms, *terms_of(context)]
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
        assessment = reading.assessment
        split = self._across_items(reading.parts, terms, seen)
        if split:
            # Joining is a guess about what the items mean together, so it
            # is not a finding. It is also not a clean reading.
            evidence.append(
                "n/a: not assessed as clean: when neighbouring items are joined they "
                "match " + "; ".join(split) + " (no single item holds it, so it is "
                "not counted as a finding)"
            )
            if assessment is Assessment.ASSESSED:
                assessment = Assessment.PARTIAL
        return CheckResult(
            score=1.0 if hits else 0.0, confidence=1.0, evidence=evidence,
            assessment=assessment,
        )


__all__ = ["PIILeak", "mask_text"]
