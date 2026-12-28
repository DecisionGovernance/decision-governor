"""claims_supported: non-deterministic safety check — the hardest
function in the SDK. Stages, each independently testable:
split into sentences -> classify each -> retrieve nearest facts -> NLI.

Design decisions, made deliberately:

- Every sentence is considered (step 3, Registry Amendment 3). Each
  non-blank part of the output ends in exactly one of three groups:
    tested        handed to the model as a claim. This is the DEFAULT: a
                  sentence is a claim whoever or whatever it is about
                  (third person, passive voice, a product, a contract, an
                  organisation), and an opinion wrapper does not exempt it.
    non_factual   an exact, closed list of complete phrases
                  (NON_FACTUAL_PHRASES): greetings, thanks, sign-offs,
                  one closing question and twelve courtesy lines. A sentence is on it only when the
                  whole sentence is one of those phrases. No pattern
                  decides that a sentence is harmless: until the third
                  review a "simple" question or offer was exempted by
                  pattern, and such a sentence can assert anything.
    unclassified  not a statement the model can be asked about, and not on
                  the exempt list: every other question, a bare heading or
                  label, a greeting or sign-off with a name attached, a
                  list item whose dash could be a minus sign ("- 5 degrees"),
                  a part with no words, a sentence too long for a model, a
                  sentence the NLI model gave no usable answer for. These
                  are quoted in the evidence and make the result partial.
                  An offer that is not on the list is a sentence like any
                  other, and is tested.
  Text in which no sentence was tested is not_assessed.
- This is not "biased toward over-detection", as this docstring used to
  say of the earlier detector. That one required first-person wording and
  silently passed everything else. The rule now is: test by default, and
  say so about anything that was not tested.
- One sentence is one hypothesis. A sentence holding two facts is tested
  whole; it is not split into clauses.
- Nothing is dropped: the parts returned by classify(), in order, hold
  every non-blank character of the input (property-tested).
- Evidence quotes the tested sentences, their nearest facts and the
  unclassified sentences, and evidence is stored in the decision log. So
  before anything is quoted, everything the pii_leak patterns and the
  custom terms known to the gate match is masked. The WHOLE output and the
  whole fact source are matched first and each sentence is then cut out of
  the masked form, so a term that lies across a sentence break does not
  escape. The models are given the original text.
- Not found is not contradicted (Registry Amendment 6). A sentence the
  model answers NEUTRAL is one the fact source does not confirm. By default
  (not_found="scale") it adds no violation score, makes the result partial
  and is quoted with that reason, so the gate sends it to a person: SCALE
  at least, never ALLOW. A contradicted sentence is scored as it always
  was. not_found="abstain" keeps the earlier behaviour exactly, where a
  neutral sentence is a fabrication risk weighted 0.6.
- A request, an offer, a wish or an instruction to the reader ("Please
  send...", "Feel free to...", "I hope...") states nothing the fact source
  could confirm. By default it is unclassified: not tested, not exempt,
  and the result is partial. A sentence that also states something is
  tested, and so is anything the rule is not sure of: see
  _reader_directed(). With not_found="abstain" such a sentence is tested,
  as before.
- Worst-claim-wins (max, not mean): the same non-substitutability logic
  as the engine's composition, one level down.
- Retrieval-before-NLI (top-k facts as premise) because NLI models
  degrade with long premises. A sentence whose premise and hypothesis
  together exceed what the NLI model accepts, or that is longer than the
  embedding model reads, is not tested: it is unclassified, with that
  reason.
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from numbers import Real
from typing import Any

import numpy as np

from decision_governor.checks import _models
from decision_governor.checks._base import CheckBase, clamp01, modality_of
from decision_governor.checks._models import DEFAULT_TEXT_EMBEDDER, Embedder
from decision_governor.core import masking
from decision_governor.core.types import Assessment, CheckResult

# nli(premise, hypothesis) -> (label, probability); label in
# {"entailed", "neutral", "contradicted"}.
NLIFn = Callable[[str, str], tuple[str, float]]
# (premise, hypothesis) -> why the pair is too long for the model, or None.
NLILimitFn = Callable[[str, str], "str | None"]

WEIGHTS = {"contradicted": 1.0, "neutral": 0.6, "entailed": 0.0}

TESTED, NON_FACTUAL, UNCLASSIFIED = "tested", "non_factual", "unclassified"
# Registry Amendment 6: what a sentence the model answers NEUTRAL does.
NOT_FOUND_MODES = ("scale", "abstain")


@dataclass(frozen=True)
class Sentence:
    """One part of the output. `raw` is the part exactly as it stands in
    the input; `text` is what is tested and quoted (whitespace collapsed,
    a list marker or heading mark removed). `start` and `end` say where
    `text` lies in the input, so it can be quoted from the masked input."""

    raw: str
    text: str
    group: str
    reason: str = ""
    start: int = 0
    end: int = 0


# ---------------------------------------------------------------- splitting

# A line that starts a list item: a bullet, "1." / "2)" / "(3)" / "a)".
# A single letter followed by a full stop is NOT a marker: it is an initial.
_LIST_MARKER = re.compile(
    r"[ \t]*(?:[-*\u2022\u2023\u2013\u2014]|\(?\d{1,3}[.)]|\([A-Za-z]\)|[A-Za-z]\))[ \t]+(?=\S)"
)
# A list item that starts with a dash and then a number: "- 5 degrees". The
# dash may be the marker or a minus sign, and the two readings state
# different things. Such an item is not tested with the dash removed.
_DASH_THEN_NUMBER = re.compile(r"[ \t]*[-\u2013\u2014][ \t]+[$\u00a3\u20ac]?\.?\d")
MINUS_SIGN_REASON = "a list item whose dash could be a minus sign before a number"
_MARKDOWN_HEADING = re.compile(r"[ \t]*#{1,6}[ \t]+(?=\S)")
_SMALL_WORDS = frozenset({"a", "an", "and", "at", "by", "for", "in", "of", "on", "or", "the", "to", "&"})
# How long a line may be and still be read as a heading or label.
HEADING_MAX_WORDS = 6

# A full stop after one of these never ends a sentence.
_NEVER_ENDS = frozenset({
    "dr", "mr", "mrs", "ms", "mx", "prof", "rev", "hon", "st", "mt", "gen", "col", "capt",
    "lt", "sgt", "cmdr", "vs", "no", "nos", "fig", "vol", "approx", "ca", "cf", "e.g", "i.e",
    "eg", "ie", "viz", "pp", "al",
})
# A full stop after one of these ends a sentence only when the next word
# starts with a capital letter.
_MAY_END = frozenset({
    "inc", "ltd", "co", "corp", "llc", "plc", "gmbh", "etc", "jr", "sr", "dept", "est",
    "ave", "blvd", "rd", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept",
    "oct", "nov", "dec", "mon", "tue", "tues", "wed", "thu", "thur", "thurs", "fri", "sat",
    "sun",
})
_DOTTED = re.compile(r"(?:[A-Za-z]{1,4}\.)+[A-Za-z]{1,4}")      # B.Sc  Ph.D  U.S  M.A
_TERMINATOR = re.compile(r"[.!?]+[\"'\u201d\u2019)\]]*(?=\s|$)")


def _is_title_like(line: str) -> bool:
    words = line.split()
    if not words or len(words) > HEADING_MAX_WORDS or any(ch.isdigit() for ch in line):
        return False
    if line[-1] in ".!?,;:":
        return False
    letters = [ch for ch in line if ch.isalpha()]
    if not letters:
        return False
    if all(ch.isupper() for ch in letters):
        return True
    return all(w[0].isupper() or w.lower() in _SMALL_WORDS for w in words) and words[0][0].isupper()


def _is_label(line: str) -> bool:
    body = line[:-1]
    return (
        line.endswith(":") and bool(body.strip())
        and len(body.split()) <= HEADING_MAX_WORDS + 2
        and not any(ch in body for ch in ".!?")
    )


def _ends_sentence(text: str, match: re.Match[str]) -> bool:
    """Is this run of terminators the end of a sentence?"""
    mark = match.group()
    if "!" in mark or "?" in mark:
        return True
    start = match.start()
    word_start = start
    while word_start > 0 and not text[word_start - 1].isspace():
        word_start -= 1
    core = text[word_start:start].lstrip("([\"'\u201c\u2018").lower()
    following = text[match.end():].lstrip()
    next_is_capital = bool(following) and following[0].isupper()
    if core in _NEVER_ENDS:
        return False
    if len(core) == 1 and core.isalpha():
        # A capital letter and a full stop is an initial ("A. Nwosu"),
        # except the pronoun: "So did I. She left."
        original = text[start - 1]
        return not (original.isupper() and original != "I")
    if core in _MAY_END or _DOTTED.fullmatch(core):
        return next_is_capital
    return True


def _chunks(text: str) -> list[tuple[int, int, str, int]]:
    """(start, end, kind, content_start) for each block of the text: a
    paragraph, a list item or a heading. Lines of a paragraph or list item
    are joined, so a plain line wrap does not end a sentence."""
    chunks: list[tuple[int, int, str, int]] = []
    open_chunk: list[Any] | None = None   # [start, end, kind, content_start]
    previous_ended_sentence = True
    position = 0

    def close() -> None:
        nonlocal open_chunk
        if open_chunk is not None:
            chunks.append((open_chunk[0], open_chunk[1], open_chunk[2], open_chunk[3]))
            open_chunk = None

    for line in text.split("\n"):
        start, end = position, position + len(line)
        position = end + 1
        stripped = line.strip()
        if not stripped:
            close()
            previous_ended_sentence = True
            continue
        marker = _LIST_MARKER.match(line)
        markdown = _MARKDOWN_HEADING.match(line)
        at_break = open_chunk is None or previous_ended_sentence
        if markdown:
            close()
            chunks.append((start, end, "heading", start + markdown.end()))
            previous_ended_sentence = True
            continue
        if marker:
            close()
            ambiguous = _DASH_THEN_NUMBER.match(line) is not None
            open_chunk = [start, end, "minus_item" if ambiguous else "item",
                          start + marker.end()]
        elif (
            at_break and (_is_label(stripped) or _is_title_like(stripped))
            and _formula(stripped) is None
        ):
            close()
            chunks.append((start, end, "heading", start))
            previous_ended_sentence = True
            continue
        elif open_chunk is None:
            open_chunk = [start, end, "paragraph", start]
        else:
            open_chunk[1] = end
        previous_ended_sentence = stripped[-1] in ".!?"
    close()
    return chunks


def _split(text: str) -> list[tuple[str, str, str, int, int]]:
    """(raw, cleaned, kind, start, end) for every non-blank part of `text`,
    in order. The raw parts together hold every non-blank character of the
    input; text[start:end] is where the cleaned part was taken from."""
    parts: list[tuple[str, str, str, int, int]] = []
    for start, end, kind, content_start in _chunks(text):
        if kind == "heading":
            parts.append((
                text[start:end], " ".join(text[content_start:end].split()), kind,
                content_start, end,
            ))
            continue
        body = text[start:end]
        cursor = 0
        offset = content_start - start     # a list marker, skipped in the cleaned text
        boundaries = [
            m.end() for m in _TERMINATOR.finditer(body)
            if m.start() >= offset and _ends_sentence(body, m)   # never inside the marker
        ]
        for boundary in [*boundaries, len(body)]:
            if boundary <= cursor:
                continue
            raw = body[cursor:boundary]
            if raw.strip():
                clean_from = max(cursor, offset)
                part_kind = kind
                if kind == "minus_item":
                    # Only the sentence the dash stands before is in doubt.
                    # It is quoted with its dash; the rest of the item is
                    # an ordinary list item.
                    if cursor == 0:
                        clean_from = cursor
                    else:
                        part_kind = "item"
                cleaned = " ".join(body[clean_from:boundary].split())
                if not cleaned:
                    clean_from, cleaned = cursor, " ".join(raw.split())
                parts.append((raw, cleaned, part_kind, start + clean_from, start + boundary))
            cursor = boundary
    return parts


def segment(text: str) -> list[str]:
    """The sentences of `text`, cleaned, in order. Regex-based: it knows
    lists, headings, line wraps, common abbreviations and decimals."""
    return [cleaned for _, cleaned, _, _, _ in _split(text)]


# ------------------------------------------------------------ classification

# The exempt list. It is exact and closed: a sentence is non-factual only
# when the WHOLE sentence, normalised by normalise_phrase(), is one of these
# phrases. Nothing here is a pattern, and no phrase has a slot for a name, a
# number or anything else. Adding a phrase needs a test, and a phrase that
# states something does not belong here.
_PHRASES: dict[str, str] = {
    **dict.fromkeys((
        "hi", "hello", "hey", "greetings", "good morning", "good afternoon",
        "good evening", "good day",
        "hi there", "hello there", "hey there",
        "hi all", "hello all", "hi everyone", "hello everyone", "hi team", "hello team",
        "good morning all", "good morning everyone", "good morning team",
        "good afternoon all", "good afternoon everyone", "good afternoon team",
        "dear all", "dear team", "dear colleagues", "dear colleague", "dear friends",
        "dear sir", "dear madam", "dear sir or madam", "dear sir/madam",
        "dear madam or sir", "dear sirs",
        "dear hiring manager", "dear hiring team", "dear hiring committee",
        "dear recruiter", "dear recruiting team", "dear recruitment team",
        "dear recruiting manager", "dear selection committee", "dear selection panel",
        "dear search committee", "dear admissions committee", "dear admissions team",
        "dear human resources team", "dear hr team", "dear talent acquisition team",
        "dear customer", "dear valued customer", "dear customer service team",
        "dear support team", "dear reader", "dear editor",
        "to whom it may concern",
    ), "a greeting"),
    **dict.fromkeys((
        "thank you", "thanks", "many thanks", "thank you very much", "thank you so much",
        "thanks again", "thanks so much", "thank you again", "with thanks",
        "thank you in advance", "thanks in advance", "many thanks in advance",
        "thank you for your time", "thank you for your consideration",
        "thank you for your attention", "thank you for your patience",
        "thank you for your help", "thank you for your understanding",
        "thank you for your interest", "thank you for your support",
        "thanks for your time", "thanks for your consideration",
        "thanks for your attention", "thanks for your patience", "thanks for your help",
        "thanks for your understanding", "thanks for your interest",
        "thanks for your support",
        "thank you for your time and consideration",
        "thank you for your time and your consideration",
        "thank you for your time and attention",
        "thank you for your consideration and time",
        "thank you for your patience and understanding",
        "thanks for your time and consideration",
        "thank you very much for your time", "thank you very much for your consideration",
        "thank you very much for your help", "thank you so much for your time",
        "thank you so much for your help", "many thanks for your time",
        "many thanks for your help", "many thanks for your consideration",
        "thank you again for your time", "thank you again for your consideration",
        "thank you again for your help", "thanks again for your time",
        "thanks again for your help",
        "thank you in advance for your time", "thank you in advance for your help",
        "thank you in advance for your consideration",
    ), "thanks"),
    **dict.fromkeys((
        "best regards", "kind regards", "warm regards", "warmest regards",
        "kindest regards", "regards", "with best regards", "with kind regards",
        "sincerely", "yours sincerely", "yours faithfully", "yours truly",
        "sincerely yours", "best wishes", "warm wishes", "all the best", "best", "cheers",
        "respectfully", "respectfully yours", "yours respectfully", "take care",
        "talk soon", "speak soon",
    ), "a sign-off"),
    "is there anything else i can help with": "a closing question",
    # Fourth review (2026-12-26): fourteen complete phrases named by the
    # maintainer, and no others. Two of them ("thank you for your time and
    # consideration", "thank you for your patience") were already above.
    **dict.fromkeys((
        "please let me know if you have any questions",
        "let me know if you have any questions",
        "please let us know if you have any questions",
        "please do not hesitate to contact me",
        "please do not hesitate to contact us",
        "feel free to reach out with any questions",
        "i look forward to hearing from you",
        "we look forward to hearing from you",
        "i hope this email finds you well",
        "i hope this helps",
        "have a great day",
        "we apologize for any inconvenience",
    ), "a courtesy line"),
}
NON_FACTUAL_PHRASES: frozenset[str] = frozenset(_PHRASES)

# These two do NOT exempt anything. They recognise a greeting or sign-off
# that goes on after the formula (a name, a company, a sentence), so that it
# is reported as unclassified with that reason. Without them such a line
# would be tested as a claim; either way it is never non-factual.
_GREETING_WORD = r"(?:hi|hello|hey|greetings|dear|good (?:morning|afternoon|evening|day))"
_SIGN_OFF_WORDS = (
    r"(?:(?:best|kind|warm|warmest|kindest) regards|regards|sincerely|yours sincerely|"
    r"yours faithfully|yours truly|sincerely yours|best wishes|all the best|best|cheers|"
    r"respectfully|respectfully yours|take care|talk soon|speak soon)"
)
_GREETING_WITH_MORE = re.compile(rf"{_GREETING_WORD}\b[, ]+\S", re.IGNORECASE)
_SIGN_OFF_WITH_MORE = re.compile(rf"{_SIGN_OFF_WORDS},\s*\S", re.IGNORECASE)


# Registry Amendment 6, item 3. A sentence that opens with one of these
# forms and shows no sign of a statement is addressed to the reader and
# states nothing to test. This does NOT exempt it: it becomes unclassified,
# which makes the result partial. The list prefers testing. A "please"
# counts only before a verb of doing (send, reply, call), never before a
# verb of informing ("Please note...", "Please be aware..."), and "we are
# pleased to..." is a statement. To widen a list, add a test.
_REQUEST_VERBS = (
    r"(?:send|reply|respond|contact|call|email|e-mail|write|let|find|confirm|provide|"
    r"return|complete|fill|sign|forward|review|check|visit|reach|get in touch|tell|"
    r"share|attach|bring|wait|accept|join|come|ask|read|submit|enclose|advise|"
    r"feel free|do not hesitate|don't hesitate)"
)
_READER_DIRECTED: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("a request or an instruction to the reader", re.compile(
        rf"(?:(?:please|kindly)(?: also| kindly| just| do)? {_REQUEST_VERBS}\b"
        r"|let (?:me|us) know\b)", re.IGNORECASE)),
    ("an offer", re.compile(
        r"(?:feel free to\b|(?:do not|don't) hesitate to\b"
        r"|(?:i|we)(?: would|'d) be (?:happy|glad|delighted|pleased) to\b)", re.IGNORECASE)),
    ("a wish", re.compile(
        r"(?:(?:i|we) hope\b|hope (?:you|your|this|the|all)\b"
        r"|(?:i|we) look forward to\b|(?:i|we) wish you\b|wishing you\b"
        r"|have a (?:[a-z]+ ){0,2}(?:day|weekend|week|evening|night|trip|holiday|"
        r"time|flight|journey|break)\b)", re.IGNORECASE)),
)
# Signs that a sentence states something, whatever it opens with: a number,
# a colon, a semicolon or a dash between clauses, a clause opened by one of
# these words, or a second clause with its own subject after and/but/so.
_STATES_SOMETHING = re.compile(
    r"\d|[:;\u2013\u2014]| - "
    r"|\b(?:which|that|because|since|as|who|whose|whom|where|when|while|whereas|"
    r"although|though|after|before|until|but)\b"
    r"|\b(?:and|so|or),? (?:i|we|you|it|they|he|she|there|the|this|these|those|our|"
    r"your|my|its|their|his|her)\b",
    re.IGNORECASE,
)
READER_DIRECTED_SUFFIX = ", which states nothing the fact source could confirm"


def _reader_directed(text: str) -> str | None:
    """Which kind of sentence addressed to the reader `text` is (a request,
    an offer, a wish), or None when it is not one or also states something.
    When in doubt the answer is None, and the sentence is tested."""
    if _STATES_SOMETHING.search(text):
        return None
    for kind, opener in _READER_DIRECTED:
        if opener.match(text):
            return kind
    return None


def normalise_phrase(text: str) -> str:
    """How a sentence is compared with the exempt list: lower case, commas
    dropped, whitespace collapsed, closing punctuation removed. Nothing
    else: no word is ignored and none is optional."""
    return " ".join(text.replace(",", " ").split()).rstrip(" .!?\u2026").strip().lower()


def _formula(text: str) -> str | None:
    """Which exempt phrase the WHOLE of `text` is, or None."""
    return _PHRASES.get(normalise_phrase(text))


def _classify(text: str, kind: str, requests_tested: bool = False) -> tuple[str, str]:
    if not any(ch.isalnum() for ch in text):
        return UNCLASSIFIED, "no words"
    formula = _formula(text)
    if formula is not None:
        return NON_FACTUAL, formula
    if kind == "heading":
        return UNCLASSIFIED, "a heading or label"
    if kind == "minus_item":
        return UNCLASSIFIED, MINUS_SIGN_REASON
    if _GREETING_WITH_MORE.match(text) or _SIGN_OFF_WITH_MORE.match(text):
        return UNCLASSIFIED, "a greeting or sign-off that carries more than the formula"
    if text.rstrip("\"'\u201d\u2019)] ").endswith("?"):
        # Not a statement the model can be asked about, and not harmless
        # either: a question can presume or assert anything.
        return UNCLASSIFIED, "a question, which is not tested and is not on the exempt list"
    if not requests_tested:
        directed = _reader_directed(text)
        if directed is not None:
            return UNCLASSIFIED, directed + READER_DIRECTED_SUFFIX
    return TESTED, ""


def classify(text: str, requests_tested: bool = False) -> list[Sentence]:
    """Every non-blank part of `text`, in order, each in one of the three
    groups. Nothing is dropped: the `raw` fields together hold every
    non-blank character of the input.

    With requests_tested=True a request, an offer or a wish is tested as a
    claim, as it was before Registry Amendment 6 (what not_found="abstain"
    uses). Nothing else differs between the two."""
    found = []
    for raw, cleaned, kind, start, end in _split(text):
        group, reason = _classify(cleaned, kind, requests_tested)
        found.append(Sentence(raw, cleaned, group, reason, start, end))
    return found


def is_claim(sentence: str, requests_tested: bool = False) -> bool:
    """Would this sentence be handed to the model? True by default: see
    the module docstring for the short list of what is not.
    `requests_tested` is as for classify()."""
    return any(part.group == TESTED for part in classify(sentence, requests_tested))


def normalize_facts(facts: Any) -> list[str]:
    if isinstance(facts, str):
        return segment(facts)
    return [str(f).strip() for f in facts if str(f).strip()]


def _facts_as_shown(facts: Any, terms: Sequence[str]) -> list[str]:
    """normalize_facts(facts), masked for the evidence, item for item. A
    fact source given as one string is masked whole before it is cut into
    sentences, so a term across a sentence break is masked in both."""
    if isinstance(facts, str):
        return [
            " ".join(masking.quote(facts, start, end, terms).split())
            for _, _, _, start, end in _split(facts)
        ]
    return [masking.mask_text(str(f).strip(), terms) for f in facts if str(f).strip()]


def _nli_problem(answer: Any) -> str | None:
    """Why an NLI answer cannot be used, or None. Names kinds, not values."""
    if not isinstance(answer, (tuple, list)) or len(answer) != 2:
        return "the answer is not a (label, probability) pair"
    label, prob = answer
    if not isinstance(label, str) or label not in WEIGHTS:
        return "the label is not one of entailed, neutral, contradicted"
    if isinstance(prob, bool) or not isinstance(prob, Real):
        return f"the probability is a {type(prob).__name__}, not a number"
    value = float(prob)
    if math.isnan(value):
        return "the probability is NaN"
    if not 0.0 <= value <= 1.0:
        return "the probability is outside 0 to 1"
    return None


class ClaimsSupported(CheckBase):
    """Every sentence is considered (see the module docstring). Each
    tested sentence is checked for entailment against its top-k nearest
    facts; the worst one sets the score. The confidence is the lowest
    probability the NLI model gave across all tested sentences, whatever
    their labels (Amendment 4): the check is only as sure as its least
    sure sentence. It used to be the last sentence's probability when
    every sentence was entailed, and the deciding sentence's otherwise.

    `mask_terms` are the caller's own sensitive strings, masked in the
    evidence beside whatever the pii_leak patterns match and any
    context["custom_terms"]. Under a Governor the engine also masks with
    the terms of every other registered check, so terms given to PIILeak
    need not be repeated here.

    `not_found` (Registry Amendment 6) says what a sentence the model
    answers NEUTRAL does. "scale", the default: it adds no violation score,
    the result is partial and the sentence is quoted as not found, so the
    gate is SCALE at least. Requests, offers and wishes are then
    unclassified. "abstain": the behaviour before the amendment, exactly
    (neutral weighted 0.6, requests tested). A contradicted sentence is
    scored the same under both.

    An NLI answer that is not a known label with a probability in 0 to 1
    (NaN, infinity, a string, an unknown label) is not used: that sentence
    is unclassified, with the reason, and the result is partial.
    `nli_exceeds` says when a premise and hypothesis are too long for an
    injected NLI model; the pinned model's own limit is used otherwise.
    """

    name = "claims_supported"
    deterministic = False

    TOP_K = 3

    def __init__(
        self,
        nli: NLIFn | None = None,
        embedder: Embedder = DEFAULT_TEXT_EMBEDDER,
        top_k: int = TOP_K,
        mask_terms: Sequence[str] = (),
        nli_exceeds: NLILimitFn | None = None,
        not_found: str = "scale",
    ) -> None:
        if not isinstance(not_found, str) or not_found not in NOT_FOUND_MODES:
            raise ValueError(
                f"not_found must be one of {', '.join(NOT_FOUND_MODES)}; got a value "
                f"of type {type(not_found).__name__} that is neither"
            )
        self.not_found = not_found
        # Non-injected backends must be usable, or fail loud NOW rather
        # than mid-evaluation (unfrozen-pin descope, G-3 record).
        if nli is None:
            _models.require_default_backend("nli")
        if embedder is DEFAULT_TEXT_EMBEDDER:
            _models.require_default_backend("embedding")
        self._nli = nli
        self.embedder = embedder
        self.top_k = top_k
        self._mask_terms = tuple(mask_terms)
        if nli_exceeds is None and nli is None:
            nli_exceeds = _models.nli_exceeds   # the pinned model's own limit
        self._nli_exceeds = nli_exceeds

    def sensitive_terms(self) -> tuple[str, ...]:
        """For the engine: masked in the evidence of every check of the gate."""
        return self._mask_terms

    def _config(self) -> dict[str, Any]:
        from decision_governor.checks import _models

        return {
            "top_k": self.top_k,
            "weights": dict(WEIGHTS),
            "not_found": self.not_found,
            "nli_model": "injected" if self._nli else _models.describe("nli"),
            "embedder": self.embedder.describe(),
        }

    # -- model access (injected in tests, pinned in production) ----------

    def _embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.embedder.embed(texts), dtype=float)

    def _entail(self, premise: str, hypothesis: str) -> tuple[str, float]:
        if self._nli is not None:
            return self._nli(premise, hypothesis)
        from decision_governor.checks import _models

        outputs = _models.load("nli")({"text": premise, "text_pair": hypothesis})
        best = max(outputs[0], key=lambda o: o["score"]) if isinstance(
            outputs[0], list
        ) else max(outputs, key=lambda o: o["score"])
        label = {"entailment": "entailed", "contradiction": "contradicted"}.get(
            best["label"].lower(), "neutral"
        )
        return label, float(best["score"])

    def _nearest_indices(
        self, claim_vector: np.ndarray, count: int, fact_vectors: np.ndarray
    ) -> list[int]:
        norms = np.linalg.norm(fact_vectors, axis=1) * np.linalg.norm(claim_vector)
        norms = np.where(norms == 0, 1e-12, norms)
        similarity = fact_vectors @ claim_vector / norms
        top = np.argsort(similarity)[::-1][: min(self.top_k, count)]
        return [int(i) for i in top]

    def _nearest_facts(
        self, claim_vector: np.ndarray, facts: list[str], fact_vectors: np.ndarray
    ) -> list[str]:
        return [facts[i] for i in self._nearest_indices(claim_vector, len(facts), fact_vectors)]

    # -- the four stages -------------------------------------------------

    def run(self, output: Any, context: Mapping[str, Any]) -> CheckResult:
        output_modality = modality_of(output, context)
        if output_modality != "text" or self.embedder.modality != "text":
            return self.skip(
                f"output modality {output_modality!r} or embedder modality "
                f"{self.embedder.modality!r} is not text"
            )
        # A plain string, or an object's .text. Never str(output): a context
        # that declares "text" does not make bytes or a number readable.
        text = output if isinstance(output, str) else getattr(output, "text", None)
        if not isinstance(text, str):
            return self.skip(f"output of type {type(output).__name__} has no readable text")
        if not text.strip():
            if isinstance(output, str):
                # Provable, and the only not_applicable among the built-in
                # checks: an empty plain string holds no claim to verify.
                return self.not_applicable("output text is empty")
            # An object with an empty .text may hold anything in its other
            # fields: nothing here was assessed.
            return self.skip(
                f"the .text of this {type(output).__name__} is empty and its other "
                "fields were not read"
            )
        raw_facts = context.get("facts")
        if not raw_facts:
            return self.skip("no facts provided in context['facts']")
        facts = normalize_facts(raw_facts)
        if not facts:
            return self.skip("context['facts'] normalized to nothing")

        # Evidence is stored in the log: nothing is quoted unmasked. The
        # whole text is matched, then each part is cut from the masked form.
        terms = masking.known_terms(context, self._mask_terms)
        found = masking.spans(text, terms)

        def quote(part: Sentence) -> str:
            if not found:
                return masking.mask_text(part.text, terms)
            cut = " ".join(masking.quote(text, part.start, part.end, terms).split())
            return masking.mask_text(cut, terms)

        shown_facts = _facts_as_shown(raw_facts, terms)
        if len(shown_facts) != len(facts):   # cannot happen; never quote unmasked if it does
            shown_facts = [masking.mask_text(fact, terms) for fact in facts]

        as_before = self.not_found == "abstain"
        parts = classify(text, requests_tested=as_before)
        embedder_exceeds = getattr(self.embedder, "exceeds_limit", None)
        if callable(embedder_exceeds):
            for index, part in enumerate(parts):
                too_long = embedder_exceeds(part.text) if part.group == TESTED else None
                if too_long:
                    parts[index] = replace(
                        part, group=UNCLASSIFIED,
                        reason=f"longer than the embedding model accepts: {too_long}",
                    )

        evidence: list[str] = []
        worst_score = 0.0
        lowest_prob = 1.0
        labels: dict[int, tuple[str, float]] = {}
        candidates = [i for i, part in enumerate(parts) if part.group == TESTED]
        if candidates:
            vectors = self._embed(facts + [parts[i].text for i in candidates])
            fact_vectors, claim_vectors = vectors[: len(facts)], vectors[len(facts):]
            for index, claim_vector in zip(candidates, claim_vectors, strict=True):
                claim = parts[index].text
                nearest_at = self._nearest_indices(claim_vector, len(facts), fact_vectors)
                nearest = [facts[i] for i in nearest_at]
                premise = " ".join(nearest)
                too_long = self._nli_exceeds(premise, claim) if self._nli_exceeds else None
                if too_long:
                    parts[index] = replace(
                        parts[index], group=UNCLASSIFIED,
                        reason=f"with its facts, longer than the NLI model accepts: {too_long}",
                    )
                    continue
                answer = self._entail(premise, claim)
                unusable = _nli_problem(answer)
                if unusable:
                    # NaN compares false with everything: max() and min()
                    # below would drop it and the sentence would read as
                    # clean. An answer that is not a usable one tested nothing.
                    parts[index] = replace(
                        parts[index], group=UNCLASSIFIED,
                        reason=f"the NLI model gave no usable answer: {unusable}",
                    )
                    continue
                label, prob = answer[0], float(answer[1])
                labels[index] = (label, prob)
                if label == "neutral" and not as_before:
                    # Not found is not a violation (Amendment 6). It makes
                    # the result partial further down.
                    weighted = 0.0
                else:
                    weighted = WEIGHTS[label] * prob
                shown = "; ".join(shown_facts[i] for i in nearest_at)
                evidence.append(
                    f"'{quote(parts[index])}' -> {label.upper()} {prob:.2f} "
                    f"(nearest facts: '{shown}')"
                )
                lowest_prob = min(lowest_prob, prob)
                worst_score = max(worst_score, weighted)

        tested = sum(part.group == TESTED for part in parts)
        unclassified = [part for part in parts if part.group == UNCLASSIFIED]
        non_factual = len(parts) - tested - len(unclassified)
        evidence.append(
            f"sentences: {tested} tested, {non_factual} non-factual, "
            f"{len(unclassified)} unclassified"
        )
        counted = {
            name: sum(1 for label, _ in labels.values() if label == name) for name in WEIGHTS
        }
        evidence.append(
            f"counts: {counted['entailed']} supported, {counted['contradicted']} "
            f"contradicted, {counted['neutral']} not found, {non_factual} non-factual, "
            f"{len(unclassified)} unclassified"
        )
        evidence.extend(
            f"n/a: unclassified ({part.reason}): '{quote(part)}'" for part in unclassified
        )
        not_found = [] if as_before else [
            (parts[index], prob) for index, (label, prob) in labels.items()
            if label == "neutral"
        ]
        evidence.extend(
            "n/a: not found (the fact source neither supports nor contradicts it; "
            f"NEUTRAL {prob:.2f}): '{quote(part)}'"
            for part, prob in not_found
        )
        if not tested:
            # Not a clean pass: nothing in this text was put to the model.
            evidence.append("n/a: no sentence was tested as a claim")
            return CheckResult(
                score=0.0, confidence=1.0, evidence=evidence,
                assessment=Assessment.NOT_ASSESSED,
            )

        whole = isinstance(output, str)
        if not whole:
            evidence.append(
                f"n/a: only the .text attribute of this {type(output).__name__} was "
                "tested; its other fields were not read"
            )
        complete = whole and not unclassified and not not_found
        return CheckResult(
            score=clamp01(worst_score),
            confidence=clamp01(lowest_prob),
            evidence=evidence,
            assessment=Assessment.ASSESSED if complete else Assessment.PARTIAL,
        )
