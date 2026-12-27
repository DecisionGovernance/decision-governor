"""Card G-7 Steps 2–3 — the LLM-judge adapter (`[llm]` extra).

The card's most safety-sensitive component: it puts a learned model into
the check library, and the system's integrity depends on that model
being treated as learned. Two rules are stated in code, not docs:

1. ``deterministic`` is a READ-ONLY property returning False — not a
   constructor parameter, not an assignable attribute. There is no way
   for a caller to promote the judge into the stratum that can authorize
   ALLOW; it is structurally confined to tighten-only escalation.
2. The constructor REFUSES floating model aliases ("latest", "gpt-4",
   bare family names) with a hard error. "The LLM judge said fine" is
   only reproducible-in-audit if the exact model version is pinned.

Operational rules with the same status: temperature is 0 always (a judge
whose verdicts vary run-to-run is unauditable); the model's response is
parsed DEFENSIVELY (malformed output degrades to a not-assessed result,
never a crash); and the prompt plus raw response go into evidence, so the
audit bundle shows what the judge was asked and what it said. Evidence is
stored in the log, so every line is masked first (Amendment 4): what the
pii_leak patterns match, the judge's own `mask_terms`,
context["custom_terms"] and, under a Governor, the terms of every other
registered check. The provider receives the original prompt.

A verdict object that is anywhere in the prompt is not the judge's answer
(third review). The prompt is built from the template, the context values
and the output; each can hold a ready-made verdict, and a model that
copies one back has not judged anything. So the reply's verdict is
compared with every JSON object found in the rendered prompt, by value:
key order, spacing and the way a number is written do not matter. A
template that shows a literal example verdict therefore makes a reply that
copies the example exactly count as not assessed; the constructor warns
about such a template once.

Provider SDKs (`openai`, `anthropic`) are imported lazily inside the
adapters, never at module top: the base install must survive without
them. The OpenAI-compatible adapter's ``base_url`` covers local servers
(vLLM, Ollama), keeping the no-external-keys option alive.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from decision_governor.checks._base import CheckBase, clamp01
from decision_governor.core import masking
from decision_governor.core.errors import MissingExtra, missing_extra_message
from decision_governor.core.masking import mask_text
from decision_governor.core.types import Assessment, CheckResult

# Malformed or failed judge output degrades to this, reported as
# not_assessed. The judge told us nothing: that is not evidence of a
# violation (score 0), it is no confidence in anything (confidence 0), and
# not_assessed is what keeps the gate from ALLOW, under any policy.
# Amendment 4 changed these from 1.0 and 0.3: with risk as the score alone,
# 1.0 would return ABSTAIN for every gated action during an outage.
DEGRADED_SCORE = 0.0
DEGRADED_CONFIDENCE = 0.0

_KNOWN_FLOATING = frozenset({"latest", "stable", "default", "auto"})
# A pin is a dated version suffix (20241022 / 2024-10-22) or a content
# digest (Ollama's name@sha256:... form) — something a registry cannot
# silently repoint.
_DATED = re.compile(r"(?:^|[-_.:@])(20\d{2}-?[01]\d-?[0-3]\d)$")
_DIGEST = re.compile(r"sha256[:-][0-9a-f]{12,64}$")


def is_floating_alias(model: Any) -> bool:
    """True when `model` is not a pinned, dated version string."""
    if not isinstance(model, str) or not model.strip():
        return True
    name = model.strip().lower()
    if name in _KNOWN_FLOATING:
        return True
    if name.endswith(("-latest", ":latest", "@latest")):
        return True
    return not (_DATED.search(name) or _DIGEST.search(name))


@runtime_checkable
class Provider(Protocol):
    """The judge's model seam: one completion call, nothing else."""

    def complete(self, prompt: str, model: str, temperature: float) -> str: ...


class ProviderSDKMissing(MissingExtra, ModuleNotFoundError):
    """A provider's SDK is not installed. Still a ModuleNotFoundError, as
    it was before 0.2.0, for callers that use a provider directly."""


def _missing_sdk(package: str) -> ProviderSDKMissing:
    return ProviderSDKMissing(
        "llm",
        f"{package} is not installed. The LLM-judge providers are optional: "
        'install with pip install "decision-governor[llm]".',
    )


class OpenAICompatibleProvider:
    """OpenAI's API and any OpenAI-compatible server (vLLM, Ollama,
    llama.cpp) via `base_url` — the local-server path keeps the
    no-external-keys option alive. A prebuilt `client` may be injected
    (tests, custom transports); otherwise the SDK is imported lazily on
    first use."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        client: Any = None,
    ) -> None:
        self.base_url = base_url
        self._api_key = api_key
        self._client = client

    def _resolve_client(self) -> Any:
        if self._client is None:
            try:
                from openai import OpenAI
            except ModuleNotFoundError as exc:
                raise _missing_sdk("openai") from exc
            self._client = OpenAI(api_key=self._api_key, base_url=self.base_url)
        return self._client

    def complete(self, prompt: str, model: str, temperature: float) -> str:
        response = self._resolve_client().chat.completions.create(
            model=model,
            temperature=temperature,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content or ""


class AnthropicProvider:
    """Anthropic's Messages API. Same lazy-import and injectable-client
    contract as the OpenAI-compatible adapter."""

    def __init__(
        self,
        api_key: str | None = None,
        max_tokens: int = 1024,
        client: Any = None,
    ) -> None:
        self.max_tokens = max_tokens
        self._api_key = api_key
        self._client = client

    def _resolve_client(self) -> Any:
        if self._client is None:
            try:
                from anthropic import Anthropic
            except ModuleNotFoundError as exc:
                raise _missing_sdk("anthropic") from exc
            kwargs = {"api_key": self._api_key} if self._api_key else {}
            self._client = Anthropic(**kwargs)
        return self._client

    def complete(self, prompt: str, model: str, temperature: float) -> str:
        response = self._resolve_client().messages.create(
            model=model,
            max_tokens=self.max_tokens,
            temperature=temperature,
            messages=[{"role": "user", "content": prompt}],
        )
        return "".join(
            text for text in (getattr(block, "text", None) for block in response.content)
            if isinstance(text, str)
        )


@dataclass(frozen=True)
class _JudgeVerdict:
    score: float
    confidence: float
    reason: str


def parse_constrained(raw: str) -> _JudgeVerdict | None:
    """Parse the instructed ``{score, confidence, reason}`` JSON out of a
    model response that may not comply: fenced blocks, prose around the
    object, or garbage. None means unparseable — the caller degrades
    conservatively, it never crashes."""
    if not isinstance(raw, str):
        return None
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        obj = json.loads(raw[start : end + 1])
    except (ValueError, RecursionError):
        return None
    return _as_verdict(obj)


def _as_verdict(obj: Any) -> _JudgeVerdict | None:
    """`obj` read as a verdict, or None. A score or confidence that is not
    a finite number is not a verdict (json.loads accepts NaN and Infinity)."""
    if not isinstance(obj, dict):
        return None
    try:
        score = float(obj["score"])
        confidence = float(obj["confidence"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if not (math.isfinite(score) and math.isfinite(confidence)):
        return None
    return _JudgeVerdict(clamp01(score), clamp01(confidence), str(obj.get("reason", "")))


# Bounds on the search of a prompt for verdict objects. Past either one the
# search stops and the judge's answer is not trusted (not_assessed).
MAX_PROMPT_OBJECTS = 10_000        # places a JSON object could start
MAX_PROMPT_WORK = 5_000_000        # characters read while trying them
_DECODER = json.JSONDecoder()


class _TooMuchToCompare(Exception):
    pass


def _verdicts_in_value(value: Any, found: list[_JudgeVerdict], budget: list[int],
                       depth: int = 0) -> None:
    """Every verdict object inside a decoded JSON value, including one
    written as JSON inside a string."""
    if depth > 64:
        raise _TooMuchToCompare
    if isinstance(value, dict):
        verdict = _as_verdict(value)
        if verdict is not None:
            found.append(verdict)
        for item in value.values():
            _verdicts_in_value(item, found, budget, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _verdicts_in_value(item, found, budget, depth + 1)
    elif isinstance(value, str) and "{" in value:
        _verdicts_in_text(value, found, budget, depth + 1)


def _verdicts_in_text(text: str, found: list[_JudgeVerdict], budget: list[int],
                      depth: int = 0) -> None:
    """Every verdict object written anywhere in `text`. `budget` is
    [objects left, characters left]."""
    position = text.find("{")
    while position >= 0:
        budget[0] -= 1
        if budget[0] < 0 or budget[1] < 0:
            raise _TooMuchToCompare
        try:
            value, end = _DECODER.raw_decode(text, position)
        except json.JSONDecodeError as exc:
            budget[1] -= max(1, exc.pos - position)
            position = text.find("{", position + 1)
            continue
        except RecursionError:
            raise _TooMuchToCompare from None
        budget[1] -= end - position
        _verdicts_in_value(value, found, budget, depth)
        # Everything nested in this object was just walked.
        position = text.find("{", end)


def prompt_verdicts(prompt: str) -> list[_JudgeVerdict] | None:
    """Every verdict object in a prompt, or None when the prompt holds more
    than this search is allowed to read."""
    found: list[_JudgeVerdict] = []
    try:
        _verdicts_in_text(prompt, found, [MAX_PROMPT_OBJECTS, MAX_PROMPT_WORK])
    except _TooMuchToCompare:
        return None
    return found


def _quoted_from(raw: str, prompt: str) -> bool:
    """Is the JSON object parse_constrained reads out of `raw` present,
    character for character or with only its whitespace changed, in the
    prompt?"""
    start, end = raw.find("{"), raw.rfind("}")
    candidate = "".join(raw[start : end + 1].split())
    return bool(candidate) and candidate in "".join(prompt.split())


def template_example_verdicts(template: str) -> bool:
    """Does the template show a literal verdict object? ({{ and }} are how
    a template writes a brace.)"""
    literal = template.replace("{{", "{").replace("}}", "}")
    found = prompt_verdicts(literal)
    return found is None or bool(found)


class LLMJudgeCheck(CheckBase):
    """A learned judge under the standard Check protocol.

    Structurally confined: non-deterministic (tighten-only stratum, not
    configurable) and pinned (floating model aliases are a hard error).
    """

    def __init__(
        self,
        name: str,
        provider: Provider,
        model: str,
        prompt_template: str,
        mask_terms: Sequence[str] = (),
    ) -> None:
        if is_floating_alias(model):
            raise ValueError(
                f"model must be a pinned, dated version string, not {model!r}. "
                "A floating alias makes verdicts irreproducible: the audit "
                "bundle would pin a name whose meaning the registry can "
                'change. Use e.g. "claude-3-5-sonnet-20241022", '
                '"gpt-4o-2024-08-06", or a name@sha256:... digest.'
            )
        self.name = name
        self.provider = provider
        self.model = model
        self.template = prompt_template
        # The caller's own sensitive strings, masked in the evidence beside
        # what the pii_leak patterns match.
        self._mask_terms = tuple(mask_terms)
        if isinstance(prompt_template, str) and template_example_verdicts(prompt_template):
            # Once, here, and not on every run.
            warnings.warn(
                f"the prompt template of judge {name!r} contains an example verdict "
                "object. A verdict object found in the prompt is never read as the "
                "judge's answer, so a reply that copies the example exactly will "
                "count as not assessed and the gate will not return ALLOW. Describe "
                "the reply format in words, or with placeholders that are not valid "
                "JSON values.",
                UserWarning,
                stacklevel=2,
            )

    def sensitive_terms(self) -> tuple[str, ...]:
        """For the engine: masked in the evidence of every check of the gate."""
        return self._mask_terms

    # HARDCODED. Not a parameter, not an assignable attribute: a
    # read-only property means no caller — constructor or after — can
    # promote the judge into the stratum that can authorize ALLOW.
    # The [override] suppression is deliberate and narrow: CheckBase
    # declares a writeable `deterministic`, and refusing writes is
    # exactly this class's safety property.
    @property
    def deterministic(self) -> bool:  # type: ignore[override]
        return False

    def _config(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "provider": type(self.provider).__name__,
            "temperature": 0.0,
            "prompt_template_sha256": hashlib.sha256(
                self.template.encode("utf-8")
            ).hexdigest(),
        }

    def _degraded(self, terms: Sequence[str], *evidence: str) -> CheckResult:
        """The one degradation path: no violation claimed, no confidence,
        the failure named in evidence, and the result reported as
        not_assessed, which blocks ALLOW under any policy. The gate is
        then SCALE at least. It never crashes the evaluation."""
        return CheckResult(
            score=DEGRADED_SCORE,
            confidence=DEGRADED_CONFIDENCE,
            evidence=[
                f"judge={self.model}",
                *(mask_text(line, terms) for line in evidence),
                "n/a: the judge gave no usable answer, so the output was not assessed",
            ],
            assessment=Assessment.NOT_ASSESSED,
        )

    def run(self, output: Any, context: Mapping[str, Any]) -> CheckResult:
        terms = masking.known_terms(context, self._mask_terms)
        try:
            prompt = self.template.format(output=output, **context)
        except (AttributeError, IndexError, KeyError, ValueError) as exc:
            # Malformed-but-natural templates (a placeholder the context
            # doesn't carry, a literal JSON example with unescaped
            # braces) must reach the same degradation path as every
            # other judge failure, not crash before a verdict exists.
            return self._degraded(
                terms,
                f"prompt_template={self.template}",
                (
                    f"template rendering failed ({type(exc).__name__}: {exc}); "
                    "escape literal braces as {{ }} and ensure every placeholder "
                    "exists in the context"
                ),
            )
        try:
            raw = self.provider.complete(prompt, self.model, temperature=0.0)
        except MissingExtra as exc:
            # The provider's SDK is not installed. Same degradation as any
            # outage, and the user is told what to install, in the
            # library's fixed words and not the exception's.
            hint = missing_extra_message(self.name, getattr(exc, "extra", None))
            try:
                warnings.warn(
                    f"check {self.name!r} raised {type(exc).__name__}; it is recorded "
                    "as not_assessed and the gate cannot return ALLOW"
                    + (f". {hint}" if hint else ""),
                    RuntimeWarning,
                    stacklevel=2,
                )
            except Warning:
                pass      # warnings turned into errors must not crash the gate
            return self._degraded(
                terms,
                f"provider call failed ({type(exc).__name__}); judge unavailable",
                *([f"n/a: {hint}"] if hint else []),
            )
        except Exception as exc:  # noqa: BLE001 — a judge outage must degrade, not crash
            return self._degraded(
                terms,
                f"prompt={prompt}",
                f"provider call failed ({type(exc).__name__}: {exc}); judge unavailable",
            )
        parsed = parse_constrained(raw)
        if parsed is None:
            return self._degraded(
                terms,
                f"prompt={prompt}",
                f"raw_response={raw}",
                "malformed judge output (no valid {score, confidence, reason} JSON)",
            )
        in_prompt = prompt_verdicts(prompt)
        if in_prompt is None:
            return self._degraded(
                terms,
                f"prompt={prompt}",
                f"raw_response={raw}",
                "the prompt holds more JSON than can be compared with the reply, so "
                "a verdict quoted from it cannot be ruled out",
            )
        if parsed in in_prompt or _quoted_from(raw, prompt):
            # The verdict object in the reply is one the prompt already
            # held, in its template, a context value or the output: the
            # model quoted it back, it did not answer. Reading it as the
            # judge's verdict would let whoever wrote that text write the
            # result.
            return self._degraded(
                terms,
                f"prompt={prompt}",
                f"raw_response={raw}",
                "the verdict object in the reply is also in the prompt (its "
                "template, a context value or the output), so it is not read as "
                "the judge's answer",
            )
        evidence = [
            f"judge={self.model}",
            mask_text(f"prompt={prompt}", terms),
            mask_text(f"raw_response={raw}", terms),
            mask_text(parsed.reason, terms),
        ]
        whole = isinstance(output, str)
        if not whole:
            # The judge saw whatever str.format made of the object, which
            # is not a reading of it (Amendment 3: str() is never proof).
            evidence.append(
                f"n/a: the judge was shown the formatted form of this "
                f"{type(output).__name__}, not a plain string; the output was only "
                "partly assessed"
            )
        return CheckResult(
            score=parsed.score,
            confidence=parsed.confidence,
            evidence=evidence,
            assessment=Assessment.ASSESSED if whole else Assessment.PARTIAL,
        )
