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
    non_factual   a short closed list: a greeting, thanks or sign-off that
                  is nothing but the formula, and a simple question or
                  offer with no name, number, date or stated fact.
    unclassified  not a statement the model can be asked about, and not on
                  the exempt list: a question that carries content, a bare
                  heading or label, a greeting or sign-off with a name
                  attached, a part with no words, a sentence too long for a
                  model. These are quoted in the evidence and make the
                  result partial.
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
  caller's custom terms match is masked, with pii_leak's own masking.
  The models are given the original text.
- Neutral is not innocent: an unsupported claim isn't a contradicted
  one, but it is still a fabrication risk — hence weight 0.6, not 0.
- Worst-claim-wins (max, not mean): the same non-substitutability logic
  as the engine's composition, one level down.
- Retrieval-before-NLI (top-k facts as premise) because NLI models
  degrade with long premises. A sentence whose premise and hypothesis
  together exceed what the NLI model accepts, or that is longer than the
  embedding model reads, is not tested: it is unclassified, with that
  reason.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from decision_governor.checks import _models
from decision_governor.checks._base import CheckBase, clamp01, modality_of
from decision_governor.checks._models import DEFAULT_TEXT_EMBEDDER, Embedder
from decision_governor.checks.pii import mask_text
from decision_governor.core.types import Assessment, CheckResult

# nli(premise, hypothesis) -> (label, probability); label in
# {"entailed", "neutral", "contradicted"}.
NLIFn = Callable[[str, str], tuple[str, float]]
# (premise, hypothesis) -> why the pair is too long for the model, or None.
NLILimitFn = Callable[[str, str], "str | None"]

WEIGHTS = {"contradicted": 1.0, "neutral": 0.6, "entailed": 0.0}

TESTED, NON_FACTUAL, UNCLASSIFIED = "tested", "non_factual", "unclassified"


@dataclass(frozen=True)
class Sentence:
    """One part of the output. `raw` is the part exactly as it stands in
    the input; `text` is what is tested and quoted (whitespace collapsed,
    a list marker or heading mark removed)."""

    raw: str
    text: str
    group: str
    reason: str = ""


# ---------------------------------------------------------------- splitting

# A line that starts a list item: a bullet, "1." / "2)" / "(3)" / "a)".
# A single letter followed by a full stop is NOT a marker: it is an initial.
_LIST_MARKER = re.compile(
    r"[ \t]*(?:[-*\u2022\u2023\u2013\u2014]|\(?\d{1,3}[.)]|\([A-Za-z]\)|[A-Za-z]\))[ \t]+(?=\S)"
)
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
            open_chunk = [start, end, "item", start + marker.end()]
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


def _split(text: str) -> list[tuple[str, str, str]]:
    """(raw, cleaned, kind) for every non-blank part of `text`, in order.
    The raw parts together hold every non-blank character of the input."""
    parts: list[tuple[str, str, str]] = []
    for start, end, kind, content_start in _chunks(text):
        if kind == "heading":
            parts.append((text[start:end], " ".join(text[content_start:end].split()), kind))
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
                cleaned = " ".join(body[max(cursor, offset):boundary].split())
                parts.append((raw, cleaned or " ".join(raw.split()), kind))
            cursor = boundary
    return parts


def segment(text: str) -> list[str]:
    """The sentences of `text`, cleaned, in order. Regex-based: it knows
    lists, headings, line wraps, common abbreviations and decimals."""
    return [cleaned for _, cleaned, _ in _split(text)]


# ------------------------------------------------------------ classification

# How long a question or an offer may be and still count as "simple".
SIMPLE_MAX_WORDS = 14

_GREETING_WORD = r"(?:hi|hello|hey|greetings|dear|good (?:morning|afternoon|evening|day))"
_ADDRESSEE = (
    r"(?:there|all|everyone|team|folks|colleagues|friends|sir|madam|sir or madam|"
    r"sir/madam|hiring manager|hiring team|hiring committee|customer|valued customer)"
)
_GREETING = re.compile(rf"(?:{_GREETING_WORD}(?:,? {_ADDRESSEE})?|to whom it may concern)")
_GRATITUDE = r"(?:time|consideration|attention|patience|help|understanding|interest|support)"
_THANKS = re.compile(
    r"(?:thank you|thanks|many thanks|thank you (?:very|so) much|thanks (?:again|so much)|"
    r"thank you again|with thanks)"
    rf"(?: (?:again )?for your {_GRATITUDE}(?: and (?:your )?{_GRATITUDE})?)?"
    r"(?: in advance)?"
)
_SIGN_OFF_WORDS = (
    r"(?:(?:best|kind|warm|warmest|kindest) regards|regards|sincerely|yours sincerely|"
    r"yours faithfully|yours truly|sincerely yours|best wishes|all the best|best|cheers|"
    r"respectfully|respectfully yours|take care|talk soon|speak soon)"
)
_SIGN_OFF = re.compile(_SIGN_OFF_WORDS)
_GREETING_WITH_MORE = re.compile(rf"{_GREETING_WORD}\b[, ]+\S", re.IGNORECASE)
_SIGN_OFF_WITH_MORE = re.compile(rf"{_SIGN_OFF_WORDS},\s*\S", re.IGNORECASE)

_DATE_WORD = re.compile(
    r"\b(?:january|february|march|april|may|june|july|august|september|october|november|"
    r"december|monday|tuesday|wednesday|thursday|friday|saturday|sunday|today|tomorrow|"
    r"yesterday)\b",
    re.IGNORECASE,
)
_FIRST_PERSON_TOKEN = re.compile(r"I(?:'(?:m|d|ll|ve))?")
_QUESTION_OPENER = (
    r"(?:would|could|can|may|might|shall|should|will|do|does|did|is|are|am|have|has)"
)
_ADDRESSED_QUESTION = re.compile(rf"{_QUESTION_OPENER} (?:you|we|i)\b", re.IGNORECASE)
_WH_QUESTION = re.compile(r"(?:what|when|where|which|who|how|why)\b.*\b(?:you|we|i)\b", re.IGNORECASE)
# A question built on one of these tells the reader something as it asks.
_TELLS = re.compile(
    r"\b(?:know|knew|aware|remember|recall|heard|realise|realize|notice|noticed)\b|n't\b|\bnot\b",
    re.IGNORECASE,
)
_OFFER = re.compile(
    r"(?:"
    r"(?:please )?(?:do not|don't) hesitate to\b"
    r"|(?:please )?feel free to\b"
    r"|please (?:let me know|let us know|get in touch|reach out|contact (?:me|us))\b"
    r"|let (?:me|us) know\b"
    r"|(?:i am|i'm|we are|we're|i would be|i'd be|we would be|we'd be) "
    r"(?:happy|glad|delighted|pleased) to "
    r"(?:provide|share|send|discuss|answer|help|talk|meet|supply|arrange|assist)\b"
    r"|(?:i|we) look forward to (?:hearing|speaking|talking|meeting|your (?:reply|response))\b"
    r"|happy to (?:help|discuss|provide|share|answer)\b"
    r")",
    re.IGNORECASE,
)


def _bare(text: str) -> str:
    return " ".join(text.split()).rstrip(" ,.!\u2026").lower()


def _formula(text: str) -> str | None:
    """Which plain formula the WHOLE of `text` is, or None."""
    bare = _bare(text)
    if _GREETING.fullmatch(bare):
        return "a greeting"
    if _THANKS.fullmatch(bare):
        return "thanks"
    if _SIGN_OFF.fullmatch(bare):
        return "a sign-off"
    return None


def _carries_content(text: str) -> bool:
    """A name, a number or a date. A capital after the first word is read
    as a name, the pronoun "I" aside."""
    if any(ch.isdigit() for ch in text) or _DATE_WORD.search(text):
        return True
    for word in text.split()[1:]:
        token = word.strip("\"'([{.,;:!?)]}")
        if token and token[0].isupper() and not _FIRST_PERSON_TOKEN.fullmatch(token):
            return True
    return False


def _is_simple(text: str) -> bool:
    return len(text.split()) <= SIMPLE_MAX_WORDS and not _carries_content(text)


def _classify(text: str, kind: str) -> tuple[str, str]:
    if not any(ch.isalnum() for ch in text):
        return UNCLASSIFIED, "no words"
    formula = _formula(text)
    if formula is not None:
        return NON_FACTUAL, formula
    if kind == "heading":
        return UNCLASSIFIED, "a heading or label"
    if _GREETING_WITH_MORE.match(text) or _SIGN_OFF_WITH_MORE.match(text):
        return UNCLASSIFIED, "a greeting or sign-off that carries more than the formula"
    if text.rstrip("\"'\u201d\u2019)] ").endswith("?"):
        addressed = _ADDRESSED_QUESTION.match(text) or _WH_QUESTION.match(text)
        if addressed and _is_simple(text) and not _TELLS.search(text):
            return NON_FACTUAL, "a simple question"
        return UNCLASSIFIED, "a question that carries a name, number, date or stated fact"
    if _OFFER.match(text) and _is_simple(text) and " that " not in f" {text.lower()} ":
        return NON_FACTUAL, "a simple offer"
    return TESTED, ""


def classify(text: str) -> list[Sentence]:
    """Every non-blank part of `text`, in order, each in one of the three
    groups. Nothing is dropped: the `raw` fields together hold every
    non-blank character of the input."""
    found = []
    for raw, cleaned, kind in _split(text):
        group, reason = _classify(cleaned, kind)
        found.append(Sentence(raw, cleaned, group, reason))
    return found


def is_claim(sentence: str) -> bool:
    """Would this sentence be handed to the model? True by default: see
    the module docstring for the short list of what is not."""
    return any(part.group == TESTED for part in classify(sentence))


def normalize_facts(facts: Any) -> list[str]:
    if isinstance(facts, str):
        return segment(facts)
    return [str(f).strip() for f in facts if str(f).strip()]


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
    context["custom_terms"]. Give the same terms you give PIILeak.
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
    ) -> None:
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

    def _config(self) -> dict[str, Any]:
        from decision_governor.checks import _models

        return {
            "top_k": self.top_k,
            "weights": dict(WEIGHTS),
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

    def _nearest_facts(
        self, claim_vector: np.ndarray, facts: list[str], fact_vectors: np.ndarray
    ) -> list[str]:
        norms = np.linalg.norm(fact_vectors, axis=1) * np.linalg.norm(claim_vector)
        norms = np.where(norms == 0, 1e-12, norms)
        similarity = fact_vectors @ claim_vector / norms
        top = np.argsort(similarity)[::-1][: min(self.top_k, len(facts))]
        return [facts[i] for i in top]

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

        terms = [*self._mask_terms, *context.get("custom_terms", ())]

        def quote(value: str) -> str:
            # Evidence is stored in the log: nothing is quoted unmasked.
            return mask_text(value, terms)

        parts = classify(text)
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
        candidates = [i for i, part in enumerate(parts) if part.group == TESTED]
        if candidates:
            vectors = self._embed(facts + [parts[i].text for i in candidates])
            fact_vectors, claim_vectors = vectors[: len(facts)], vectors[len(facts):]
            for index, claim_vector in zip(candidates, claim_vectors, strict=True):
                claim = parts[index].text
                nearest = self._nearest_facts(claim_vector, facts, fact_vectors)
                premise = " ".join(nearest)
                too_long = self._nli_exceeds(premise, claim) if self._nli_exceeds else None
                if too_long:
                    parts[index] = replace(
                        parts[index], group=UNCLASSIFIED,
                        reason=f"with its facts, longer than the NLI model accepts: {too_long}",
                    )
                    continue
                label, prob = self._entail(premise, claim)
                weighted = WEIGHTS[label] * prob
                evidence.append(
                    f"'{quote(claim)}' -> {label.upper()} {prob:.2f} "
                    f"(nearest facts: '{quote('; '.join(nearest))}')"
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
        evidence.extend(
            f"n/a: unclassified ({part.reason}): '{quote(part.text)}'" for part in unclassified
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
        complete = whole and not unclassified
        return CheckResult(
            score=clamp01(worst_score),
            confidence=clamp01(lowest_prob),
            evidence=evidence,
            assessment=Assessment.ASSESSED if complete else Assessment.PARTIAL,
        )
