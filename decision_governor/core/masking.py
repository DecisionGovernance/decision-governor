"""Masking: the one place that decides what text may be stored.

Evidence, reasons, the decision log and an exported bundle hold text that
checks, policies and callers wrote. Before any of it is stored, everything
the patterns below match, and every custom term known to the gate, is
replaced by a masked form. The engine does this for every check, built-in
or custom (core/engine.py); nothing else needs to remember to.

What a masked form shows:
- an email address: the first character of the part before the @ when
  that part has three or more characters, and nothing after the @;
- a custom term: its last two characters, and nothing at all when it has
  four characters or fewer (two shown characters are half of it or more);
- anything else: its last two characters, and nothing at all when it has
  only one or two.

Masking twice is the same as masking once. mask_text() repeats until the
text stops changing, and from the second pass on shows no characters of
what it replaces, so a shown tail that is itself a term is hidden too.

A custom term is found whatever the letter case, and across any run of
spaces or line breaks where the term has a space.

What this cannot do: recognise personal data that no pattern and no term
matches, or repair text a custom check cut before returning it (half an
email address is not an email address). A check that cuts or splits text
masks the whole text first: see quote().
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from re import Pattern
from typing import Any

MASK = "***"
# A custom term this short is masked completely.
SHORT_TERM = 4

PATTERNS: list[tuple[str, Pattern[str]]] = [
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

# How many passes mask_text() makes before it gives up. Each pass after the
# first removes at least one character that is not a mask character, so
# this is reached only by a text of pathological shape.
MAX_PASSES = 50
# How deep mask_value() follows nested lists and mappings.
MAX_DEPTH = 64


class MaskingError(Exception):
    """Text could not be masked. The message names types only, never a
    value: it is stored in evidence. Whatever was to be masked is then not
    stored at all."""


def mask_span(category: str, span: str, show: bool = True) -> str:
    """The masked form of one match. With show=False nothing of it is shown."""
    if category == "email" and "@" in span:
        local = span.partition("@")[0]
        shown = local[:1] if show and len(local) > 2 else ""
        return f"{shown}{MASK}@{MASK}"
    if not show or len(span) <= 2:
        return MASK
    if category == "custom" and len("".join(span.split())) <= SHORT_TERM:
        return MASK
    return f"{MASK}{span[-2:]}"


def term_pattern(term: str) -> Pattern[str] | None:
    """How a custom term is searched for, here and in pii_leak: whatever
    the letter case, and across any run of spaces or line breaks where the
    term has a space. None for a term with nothing in it."""
    pieces = term.split()
    if not pieces:
        return None
    return re.compile(r"\s+".join(re.escape(piece) for piece in pieces), re.IGNORECASE)


def spans(text: str, terms: Sequence[str] = ()) -> list[tuple[int, int, str]]:
    """(start, end, category) for everything to mask in `text`, merged
    where matches overlap, in order."""
    found: list[tuple[int, int, str]] = []
    for category, pattern in PATTERNS:
        found.extend((m.start(), m.end(), category) for m in pattern.finditer(text))
    for term in terms:
        for_term = term_pattern(term)
        if for_term is None:
            continue
        found.extend((m.start(), m.end(), "custom") for m in for_term.finditer(text))
    # A run of mask characters holds nothing to hide; replacing it would
    # make the text grow on every pass.
    found = [span for span in found if text[span[0]:span[1]].strip("*")]
    found.sort()
    merged: list[tuple[int, int, str]] = []
    for start, end, category in found:
        if merged and start < merged[-1][1]:
            previous = merged[-1]
            merged[-1] = (previous[0], max(previous[1], end), previous[2])
        else:
            merged.append((start, end, category))
    return merged


def _render(
    text: str, found: Sequence[tuple[int, int, str]], start: int, end: int, show: bool
) -> str:
    """text[start:end] with `found` masked. A match that is only partly
    inside the slice shows nothing."""
    out: list[str] = []
    cursor = start
    for span_start, span_end, category in found:
        if span_end <= start or span_start >= end:
            continue
        whole = span_start >= start and span_end <= end
        out.append(text[cursor:max(span_start, cursor)])
        if whole:
            out.append(mask_span(category, text[span_start:span_end], show))
        elif category == "email":
            out.append(f"{MASK}@{MASK}" if "@" in text[max(span_start, start):min(span_end, end)]
                       else MASK)
        else:
            out.append(MASK)
        cursor = min(span_end, end)
    out.append(text[cursor:end])
    return "".join(out)


def mask_text(text: str, terms: Sequence[str] = ()) -> str:
    """`text` with everything the patterns and `terms` match replaced by
    its masked form. mask_text(mask_text(x)) == mask_text(x)."""
    if not isinstance(text, str):
        raise MaskingError(f"cannot mask a {type(text).__name__}")
    for attempt in range(MAX_PASSES):
        found = spans(text, terms)
        if not found:
            return text
        masked = _render(text, found, 0, len(text), show=attempt == 0)
        if masked == text:
            return text
        text = masked
    raise MaskingError("masking did not settle")


def quote(text: str, start: int, end: int, terms: Sequence[str] = ()) -> str:
    """text[start:end], masked as part of the WHOLE text.

    For a check that cuts or splits what it quotes. A term that lies
    across the cut, or a value the cut would halve, is matched in the
    whole text first, so no part of it escapes."""
    return mask_text(_render(text, spans(text, terms), start, end, show=True), terms)


def mask_value(value: Any, terms: Sequence[str] = (), _depth: int = 0) -> Any:
    """A copy of a JSON-like value with every string in it masked: leaves
    and mapping keys alike. Numbers, booleans and None are kept. Raises
    MaskingError when two keys would become the same key, or the nesting is
    deeper than MAX_DEPTH."""
    if isinstance(value, str):
        return mask_text(value, terms)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if _depth >= MAX_DEPTH:
        raise MaskingError(f"nesting deeper than {MAX_DEPTH} levels")
    if isinstance(value, Mapping):
        out: dict[Any, Any] = {}
        for key, item in value.items():
            masked_key = mask_text(key, terms) if isinstance(key, str) else key
            if masked_key in out:
                raise MaskingError("two keys are the same once masked")
            out[masked_key] = mask_value(item, terms, _depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [mask_value(item, terms, _depth + 1) for item in value]
    # Anything else is not text this module can read. The log's own
    # serializer refuses it or stores a placeholder naming its type.
    return value


# ------------------------------------------------------------------- terms


def as_terms(raw: Any) -> tuple[str, ...]:
    """Custom terms as a tuple of strings. One string is one term. Anything
    that is not a string, or a collection of strings, raises MaskingError:
    a term that cannot be read cannot be masked."""
    if raw is None:
        return ()
    if isinstance(raw, str):
        return (raw,)
    if isinstance(raw, (bytes, bytearray, Mapping)):
        raise MaskingError(f"custom terms given as a {type(raw).__name__}")
    try:
        items = tuple(raw)
    except TypeError:
        raise MaskingError(f"custom terms given as a {type(raw).__name__}") from None
    for item in items:
        if not isinstance(item, str):
            raise MaskingError(f"a custom term is a {type(item).__name__}, not a string")
    return items


def terms_of(context: Any) -> tuple[str, ...]:
    """The terms in context["custom_terms"]."""
    if not isinstance(context, Mapping):
        return ()
    return as_terms(context.get("custom_terms"))


def _unique(terms: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(term for term in terms if term))


def gate_terms(context: Any, checks: Iterable[Any]) -> tuple[str, ...]:
    """Every custom term known to a gate: the context's, and those of each
    registered check that has a sensitive_terms() method (PIILeak's custom
    terms, the mask_terms of claims_supported and of the LLM judge)."""
    found: list[str] = list(terms_of(context))
    for check in checks:
        method = getattr(check, "sensitive_terms", None)
        if callable(method):
            found.extend(as_terms(method()))
    return _unique(found)


_ACTIVE: ContextVar[tuple[str, ...]] = ContextVar("decision_governor_mask_terms", default=())


@contextmanager
def active_terms(terms: Sequence[str]) -> Iterator[None]:
    """While the engine runs the checks of one evaluation, the gate's terms
    are readable through known_terms(), so a check that must cut text can
    mask it with all of them first."""
    token = _ACTIVE.set(tuple(terms))
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def known_terms(context: Any, own: Sequence[str] = ()) -> tuple[str, ...]:
    """For a check: its own terms, the context's, and the gate's when the
    check is run by the engine."""
    return _unique([*as_terms(own), *terms_of(context), *_ACTIVE.get()])
