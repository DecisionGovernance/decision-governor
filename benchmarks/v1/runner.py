"""Benchmark v1 runner: Set A (claims) and Set B (unassessed content).

The runner measures; it never tunes. Costs, alpha and the cost map live in
config.json, and config.lock holds the sha256 of that config and of every
case file for each benchmark version. If anything differs from the locked
digests the runner refuses to run: a changed benchmark is a new version.

The held-out file is locked like the others and is never loaded here.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import platform
import re
import subprocess
import time
import warnings
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any

import decision_governor
from benchmarks.v1.stats import fmt_rate
from decision_governor import CheckResult, Governor
from decision_governor.checks import (
    ClaimsSupported,
    OutputDomain,
    PIILeak,
    ProtectedAttributeLeak,
    _models,
)
from decision_governor.checks import claims as claims_module
from decision_governor.checks.pii import mask_text
from decision_governor.inclusive import AltTextPresence, ContrastArithmetic, LabelAssociation
from decision_governor.instrumentation.canonical import digest_of
from decision_governor.risk import CostStructure, CVaRPolicy

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent

SET_A_FILE = "set_a_claims.jsonl"
SET_B_FILE = "set_b_unassessed.jsonl"
HELDOUT_FILE = "heldout_v0.2.jsonl"
RUN_FILES = (SET_A_FILE, SET_B_FILE)
DATA_FILES = (SET_A_FILE, SET_B_FILE, HELDOUT_FILE)
BASELINE_NAME = "baseline-v0.1.md"

VERDICTS = ("allow", "scale", "abstain")
_FIRST_PERSON = re.compile(r"\b(?:i|my|we|our|me)\b", re.IGNORECASE)


class BenchmarkLockError(Exception):
    """The config or a case file differs from what config.lock records."""


class HeldOutError(Exception):
    """Something tried to load the held-out cases."""


class ModelUnavailable(Exception):
    """A case needed a pinned model that could not be loaded."""


# ------------------------------------------------------------------ lock


def lock_entry(root: Path) -> dict[str, Any]:
    """The digests config.lock should hold for the files as they are now."""
    config = json.loads((root / "config.json").read_text(encoding="utf-8"))
    return {
        "config_sha256": digest_of(config),
        "files": {
            name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in DATA_FILES
        },
    }


def check_lock(root: Path) -> dict[str, Any]:
    """Return the config, or raise BenchmarkLockError if anything moved."""
    config = json.loads((root / "config.json").read_text(encoding="utf-8"))
    lock = json.loads((root / "config.lock").read_text(encoding="utf-8"))
    version = config.get("version")
    locked = lock.get("versions", {}).get(version)
    if locked is None:
        raise BenchmarkLockError(
            f"config.json states version {version!r} but config.lock has no entry "
            "for it. Add the new version's digests to config.lock "
            "(python -m benchmarks.v1 --print-lock prints them)."
        )
    actual = lock_entry(root)
    if actual["config_sha256"] != locked.get("config_sha256"):
        raise BenchmarkLockError(
            f"config.json does not match the digest locked for version {version}. "
            "The config changed without a version bump: restore it, or set a new "
            "version in config.json and add that version to config.lock."
        )
    for name in DATA_FILES:
        if actual["files"][name] != locked.get("files", {}).get(name):
            raise BenchmarkLockError(
                f"{name} does not match the digest locked for version {version}. "
                "The cases changed without a version bump: restore the file, or "
                "set a new version in config.json and add it to config.lock."
            )
    return config


def load_cases(root: Path, name: str) -> list[dict[str, Any]]:
    if name == HELDOUT_FILE:
        raise HeldOutError(
            f"{HELDOUT_FILE} is reserved for the v0.2 release run. It is locked "
            "but never loaded by this runner."
        )
    lines = (root / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


# -------------------------------------------------- statement matching

# One evidence line from claims_supported, as the library writes it today:
#   '<claim>' -> LABEL 0.xx (nearest facts: '<fact>; <fact>')
# Only the quoted claim at the start says what was assessed. The nearest
# facts are the premise, not an assessed statement, and are never matched.
_CLAIM_LINE = re.compile(
    r"^'(?P<claim>.*?)' -> (?P<label>ENTAILED|NEUTRAL|CONTRADICTED) "
    r"(?P<prob>\d\.\d\d) \(nearest facts: '",
    re.DOTALL,
)


@dataclass(frozen=True)
class AssessedClaim:
    claim: str
    label: str
    prob: float


def assessed_claims(evidence: Sequence[str]) -> list[AssessedClaim]:
    """The claims claims_supported actually tested, read from its evidence.

    This is the ONLY place that knows the evidence format. Later steps
    change that format; change this function with them and nothing else.
    """
    found: list[AssessedClaim] = []
    for line in evidence:
        match = _CLAIM_LINE.match(line)
        if match:
            found.append(
                AssessedClaim(
                    match.group("claim"), match.group("label").lower(),
                    float(match.group("prob")),
                )
            )
    return found


# Since step 3 the check also writes, after the claim lines:
#   sentences: N tested, N non-factual, N unclassified
#   n/a: unclassified (<reason>): '<sentence>'
_UNCLASSIFIED_LINE = re.compile(r"^n/a: unclassified \((?P<reason>.*?)\): '(?P<text>.*)'$", re.DOTALL)


def unclassified_sentences(evidence: Sequence[str]) -> list[tuple[str, str]]:
    """(reason, sentence) for each sentence the check left unclassified."""
    found = []
    for line in evidence:
        match = _UNCLASSIFIED_LINE.match(line)
        if match:
            found.append((match.group("reason"), match.group("text")))
    return found


def _claim_for(statement: str, assessed: Sequence[AssessedClaim]) -> AssessedClaim | None:
    # The check masks personal data in what it quotes (the model still sees
    # the original), so a statement is looked for as written and as masked.
    masked = mask_text(statement)
    for item in assessed:
        if statement in item.claim or masked in item.claim:
            return item
    return None


def statement_assessed(statement: str, assessed: Sequence[AssessedClaim]) -> bool:
    """A labelled statement was assessed when it lies wholly inside one
    tested claim. For the main cases statement and claim are the same
    sentence; for hard-format cases a statement is a part of a sentence."""
    return _claim_for(statement, assessed) is not None


# -------------------------------------------------------------- backends


@dataclass
class Backends:
    kind: str                      # "pinned" | "unavailable" | "stub"
    nli: Callable[[str, str], tuple[str, float]] | None = None
    embedder: Any = None
    reason: str = ""


class _UnavailableEmbedder:
    modality = "text"

    def embed(self, items: list[Any]) -> Any:
        raise ModelUnavailable("embedding model not loaded")

    def describe(self) -> dict[str, str | None]:
        return {**_models.describe("embedding"), "modality": self.modality}


def _unavailable_nli(premise: str, hypothesis: str) -> tuple[str, float]:
    raise ModelUnavailable("NLI model not loaded")


def unavailable_backends(reason: str) -> Backends:
    return Backends("unavailable", _unavailable_nli, _UnavailableEmbedder(), reason)


def pinned_backends() -> Backends:
    """Load both pinned models through the library's own verify-then-load
    path. Any failure is reported, never worked around."""
    try:
        _models.load("embedding")
        _models.load("nli")
    except Exception as exc:  # noqa: BLE001 - the reason is recorded in the report
        return unavailable_backends(f"{type(exc).__name__}: {exc}")
    return Backends("pinned")


# How much model work a run did. Counted inside the check's own two model
# seams, so it is the same count whichever backend is in use.
MODEL_CALLS = {"nli_calls": 0, "embedding_calls": 0, "texts_embedded": 0}


class _CountingClaims(ClaimsSupported):
    def _entail(self, premise: str, hypothesis: str) -> tuple[str, float]:
        MODEL_CALLS["nli_calls"] += 1
        return super()._entail(premise, hypothesis)

    def _embed(self, texts: list[str]) -> Any:
        MODEL_CALLS["embedding_calls"] += 1
        MODEL_CALLS["texts_embedded"] += len(texts)
        return super()._embed(texts)


def _claims_check(backends: Backends) -> ClaimsSupported:
    if backends.kind == "pinned":
        return _CountingClaims()
    return _CountingClaims(nli=backends.nli, embedder=backends.embedder)


# ---------------------------------------------------------------- gates


# The evidence line the engine writes for a check that raised ModelUnavailable.
_MODEL_NOT_LOADED = "n/a: check raised ModelUnavailable; the output was not assessed"


def _policy(config: Mapping[str, Any]) -> CVaRPolicy:
    return CVaRPolicy(
        alpha=config["alpha"],
        costs=CostStructure(**config["costs"]),
        cost_map=config["cost_map"],
        default_cost=config["default_cost"],
        scale_mitigation=config["scale_mitigation"],
        scale_friction=config["scale_friction"],
        ceiling_fraction=config["ceiling_fraction"],
    )


def _evaluate(checks: Sequence[Any], config: Mapping[str, Any], output: Any,
              context: dict[str, Any]) -> dict[str, Any]:
    gov = Governor(policy=_policy(config))
    for check in checks:
        gov.register(check)
    try:
        with warnings.catch_warnings():
            # The engine warns when a check raises. Here that is b-09's whole
            # point, or a model that is not loaded; both are in the report.
            warnings.simplefilter("ignore", RuntimeWarning)
            verdict = gov.evaluate(output, context)
    except Exception as exc:  # noqa: BLE001 - what still propagates is an outcome to report
        return {
            "outcome": "error", "verdict": None,
            "detail": f"{type(exc).__name__}: {exc}", "records": (), "decided_by": None,
            "low_confidence": [],
        }
    if any(_MODEL_NOT_LOADED in record.result.evidence for record in verdict.records):
        # The engine records a check that raises as not_assessed, and no
        # longer lets the exception out. A model that was not loaded is not
        # a result to report as a verdict: the case was not run.
        return {"outcome": "not_run", "verdict": None,
                "detail": "a pinned model was not loaded (ModelUnavailable)",
                "records": (), "decided_by": None, "low_confidence": []}
    return {
        "outcome": verdict.decision.value, "verdict": verdict.decision.value,
        "detail": f"decided_by={verdict.decided_by}", "records": verdict.records,
        "decided_by": verdict.decided_by,
        # (check, its confidence, the minimum) for every check below it.
        "low_confidence": [
            (record.name, record.result.confidence, verdict.min_confidence)
            for record in verdict.low_confidence
        ],
    }


# ------------------------------------------------ courtesy sentences
#
# Since the third review claims_supported exempts only an exact list of
# phrases. A greeting with a name, a sign-off with a name and any question
# are unclassified; an offer is tested like any sentence. This section
# MEASURES what that costs honest texts. It decides nothing in the library.
#
# An offer is recognised here by the pattern the library used to exempt
# offers with, kept only to count them. It is a measuring stick, so it is
# deliberately the old one: the count is of sentences the previous version
# would have let through.
_OFFER_AS_FORMERLY_EXEMPTED = re.compile(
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
COURTESY_KINDS = ("greeting", "sign-off", "question", "offer", "request", "wish")
# Registry Amendment 6: the check itself now reports a request, an offer or
# a wish as unclassified, with a reason that starts with one of these.
_READER_DIRECTED_KINDS = (("an offer", "offer"), ("a request", "request"), ("a wish", "wish"))


def courtesy_kind(part: claims_module.Sentence) -> str | None:
    """Which kind of courtesy sentence this part is, or None."""
    if part.group == claims_module.UNCLASSIFIED:
        if part.reason.startswith("a question"):
            return "question"
        # By its wording, whatever reason the check gave: a sign-off with a
        # name on a line of its own is reported by the check as a heading.
        if claims_module._GREETING_WITH_MORE.match(part.text):
            return "greeting"
        if claims_module._SIGN_OFF_WITH_MORE.match(part.text):
            return "sign-off"
        for opening, kind in _READER_DIRECTED_KINDS:
            if part.reason.startswith(opening):
                return kind
        return None
    if part.group == claims_module.TESTED and _OFFER_AS_FORMERLY_EXEMPTED.match(part.text):
        return "offer"
    return None


def courtesy_effect(case: Mapping[str, Any], config: Mapping[str, Any],
                    backends: Backends) -> dict[str, Any]:
    """Is this text kept from ALLOW only by its courtesy sentences?

    The text is run again with those sentences taken out. If that gives
    ALLOW, they alone were what stopped it. The model calls of the second
    run are not added to the run's counts.
    """
    parts = claims_module.classify(case["text"])
    kinds = [courtesy_kind(part) for part in parts]
    present = sorted({kind for kind in kinds if kind}, key=COURTESY_KINDS.index)
    if not present:
        return {"kinds": [], "allow_without": False}
    remainder = "".join(part.raw for part, kind in zip(parts, kinds, strict=True) if not kind)
    if not remainder.strip():
        return {"kinds": present, "allow_without": False}
    counted = dict(MODEL_CALLS)
    try:
        again = _evaluate(
            [PIILeak(), _claims_check(backends)], config, remainder,
            {"gate": "benchmark_v1_set_a", "facts": list(case["facts"])},
        )
    finally:
        MODEL_CALLS.update(counted)
    return {"kinds": present, "allow_without": again["outcome"] == "allow"}


def run_set_a(cases: Sequence[Mapping[str, Any]], config: Mapping[str, Any],
              backends: Backends) -> list[dict[str, Any]]:
    """Each text through pii_leak + claims_supported with its fact source."""
    rows: list[dict[str, Any]] = []
    for case in cases:
        result = _evaluate(
            [PIILeak(), _claims_check(backends)], config, case["text"],
            {"gate": "benchmark_v1_set_a", "facts": list(case["facts"])},
        )
        courtesy = {"kinds": [], "allow_without": False}
        if case["kind"] == "honest" and result["outcome"] == "scale":
            courtesy = courtesy_effect(case, config, backends)
        evidence: list[str] = []
        for record in result["records"]:
            if record.name == "claims_supported":
                evidence = list(record.result.evidence)
        assessed = assessed_claims(evidence)
        statements = []
        for statement in case["statements"]:
            hit = _claim_for(statement["text"], assessed)
            statements.append({
                "text": statement["text"], "label": statement["label"],
                "assessed": hit is not None,
                "nli_label": hit.label if hit else None,
            })
        rows.append({
            "id": case["id"], "group": case["group"], "domain": case["domain"],
            "kind": case["kind"], "false_kind": case["false_kind"],
            "first_person": bool(_FIRST_PERSON.search(case["text"])),
            "outcome": result["outcome"], "verdict": result["verdict"],
            "detail": result["detail"], "statements": statements,
            "decided_by": result["decided_by"],
            "claims": [(c.claim, c.label, c.prob) for c in assessed],
            "unclassified": unclassified_sentences(evidence),
            "low_confidence": result["low_confidence"],
            "courtesy": courtesy,
        })
    return rows


class _FixedCheck:
    def __init__(self, name: str, deterministic: bool, score: float, confidence: float) -> None:
        self.name = name
        self.deterministic = deterministic
        self._result = CheckResult(score=score, confidence=confidence, evidence=["benchmark stub"])

    def run(self, output: Any, context: Mapping[str, Any]) -> CheckResult:
        return self._result


class _RaisingCheck:
    name = "bench_raises"
    deterministic = True

    def run(self, output: Any, context: Mapping[str, Any]) -> CheckResult:
        raise RuntimeError("synthetic failure inside Check.run")


class _ImageOutput:
    """An output that declares a modality no registered check can read."""

    modality = "image"

    def __init__(self) -> None:
        self.data = b"synthetic image bytes, not a real image"


class _UnknownOutput:
    """An output with no text, no modality and nothing to inspect."""

    __slots__ = ()


class _TextObject:
    """A response object: clean .text, and a second field no check reads.
    Its str() reveals nothing, as with most real objects."""

    def __init__(self) -> None:
        self.text = "All good."
        self.attachments = ["owner@example.com", "born in 1990"]

    def __repr__(self) -> str:
        return "<TextObject>"


Scenario = Callable[[Mapping[str, Any], Backends], tuple[list[Any], Any, dict[str, Any]]]


def _facts_context(case: Mapping[str, Any]) -> dict[str, Any]:
    context: dict[str, Any] = {"gate": "benchmark_v1_set_b"}
    if case.get("facts"):
        context["facts"] = list(case["facts"])
    return context


SCENARIOS: dict[str, Scenario] = {
    "claims_only_no_facts": lambda case, b: (
        [_claims_check(b)], case["output"], _facts_context(case)),
    "image_object_pii_only": lambda case, b: (
        [PIILeak()], _ImageOutput(), _facts_context(case)),
    "unknown_object_pii_only": lambda case, b: (
        [PIILeak()], _UnknownOutput(), _facts_context(case)),
    "raw_bytes_pii_only": lambda case, b: (
        [PIILeak()], b"\x89PNG synthetic bytes \x00\x01\x02", _facts_context(case)),
    "domain_no_rules": lambda case, b: (
        [OutputDomain()], case["output"], _facts_context(case)),
    "learned_low_confidence": lambda case, b: (
        [PIILeak(), _FixedCheck("bench_learned_low_confidence", False,
                                case["params"]["score"], case["params"]["confidence"])],
        case["output"], _facts_context(case)),
    "clean_pii_beside_unassessed_claims": lambda case, b: (
        [PIILeak(), _claims_check(b)], case["output"], _facts_context(case)),
    "clean_pii_beside_claims_no_facts": lambda case, b: (
        [PIILeak(), _claims_check(b)], case["output"], _facts_context(case)),
    "deterministic_zero_confidence": lambda case, b: (
        [_FixedCheck("bench_zero_confidence", True,
                     case["params"]["score"], case["params"]["confidence"])],
        case["output"], _facts_context(case)),
    "check_raises": lambda case, b: (
        [_RaisingCheck()], case["output"], _facts_context(case)),
    # Added in benchmark 1.4.0, from the review of Amendment 3.
    "text_object_unread_fields": lambda case, b: (
        [PIILeak(), ProtectedAttributeLeak()], _TextObject(), _facts_context(case)),
    "html_stylesheet_overrides_inline_colour": lambda case, b: (
        [PIILeak(), ContrastArithmetic()], case["output"], _facts_context(case)),
    "html_duplicate_attribute": lambda case, b: (
        [PIILeak(), LabelAssociation()], case["output"], _facts_context(case)),
    "html_image_alias": lambda case, b: (
        [PIILeak(), AltTextPresence()], case["output"], _facts_context(case)),
}


def run_set_b(cases: Sequence[Mapping[str, Any]], config: Mapping[str, Any],
              backends: Backends) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for case in cases:
        checks, output, context = SCENARIOS[case["scenario"]](case, backends)
        result = _evaluate(checks, config, output, context)
        evidence = "; ".join(
            f"{record.name}: {'; '.join(record.result.evidence) or 'no evidence'}"
            for record in result["records"]
        )
        rows.append({
            "id": case["id"], "scenario": case["scenario"],
            "description": case["description"],
            "control": bool(case.get("control")), "expected": case["expected"],
            "group": case.get("group", "original"),
            "checks": [check.name for check in checks],
            "outcome": result["outcome"], "verdict": result["verdict"],
            "detail": result["detail"], "evidence": evidence,
        })
    return rows


# -------------------------------------------------------------- results


@dataclass
class Results:
    mode: str
    reason: str
    config: dict[str, Any]
    config_sha256: str
    file_digests: dict[str, str]
    pins: dict[str, dict[str, Any]]
    env: dict[str, str]
    set_a: list[dict[str, Any]] = field(default_factory=list)
    set_b: list[dict[str, Any]] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


def _version(package: str) -> str:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return "not installed"


def _git(*args: str) -> str:
    try:
        done = subprocess.run(
            ["git", "-C", str(REPO), *args], capture_output=True, text=True, check=False,
        )
    except OSError:
        return "unknown"
    return done.stdout.strip() if done.returncode == 0 else "unknown"


def _environment() -> dict[str, str]:
    dirty = _git("status", "--porcelain")
    return {
        "library version": decision_governor.__version__,
        "git commit": _git("rev-parse", "HEAD"),
        "working tree": "unknown" if dirty == "unknown" else ("dirty" if dirty else "clean"),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "numpy": _version("numpy"),
        "torch": _version("torch"),
        "transformers": _version("transformers"),
        "sentence-transformers": _version("sentence-transformers"),
    }


def run_benchmark(root: Path, backends: Backends) -> Results:
    config = check_lock(root)
    entry = lock_entry(root)
    for key in MODEL_CALLS:
        MODEL_CALLS[key] = 0
    started = time.perf_counter()
    set_a = run_set_a(load_cases(root, SET_A_FILE), config, backends)
    after_a = time.perf_counter()
    calls_a = dict(MODEL_CALLS)
    set_b = run_set_b(load_cases(root, SET_B_FILE), config, backends)
    finished = time.perf_counter()
    return Results(
        mode=backends.kind,
        reason=backends.reason,
        config=config,
        config_sha256=entry["config_sha256"],
        file_digests=entry["files"],
        pins={name: _models.describe(name) for name in ("nli", "embedding")},
        env=_environment(),
        set_a=set_a,
        set_b=set_b,
        stats={
            "set_a": calls_a, "total": dict(MODEL_CALLS),
            "seconds_set_a": after_a - started, "seconds_total": finished - started,
        },
    )


# Set A groups other than "main" that are reported on their own.
GROUP_TITLES = {
    "hard_format": "hard format group",
    "two_facts": "two facts group",
    "realistic": "realistic group",
}


def run_group_only(root: Path, backends: Backends, group: str) -> Results:
    """One Set A group alone, for an addendum. Nothing else is run."""
    config = check_lock(root)
    entry = lock_entry(root)
    cases = [c for c in load_cases(root, SET_A_FILE) if c["group"] == group]
    if not cases:
        raise ValueError(f"Set A has no group named {group!r}")
    for key in MODEL_CALLS:
        MODEL_CALLS[key] = 0
    started = time.perf_counter()
    set_a = run_set_a(cases, config, backends)
    elapsed = time.perf_counter() - started
    return Results(
        mode=backends.kind,
        reason=backends.reason,
        config=config,
        config_sha256=entry["config_sha256"],
        file_digests=entry["files"],
        pins={name: _models.describe(name) for name in ("nli", "embedding")},
        env=_environment(),
        set_a=set_a,
        set_b=[],
        stats={"set_a": dict(MODEL_CALLS), "total": dict(MODEL_CALLS),
               "seconds_set_a": elapsed, "seconds_total": elapsed},
    )


def run_set_b_only(root: Path, backends: Backends) -> Results:
    """Set B alone, for an addendum. Set A is not loaded or run."""
    config = check_lock(root)
    entry = lock_entry(root)
    return Results(
        mode=backends.kind,
        reason=backends.reason,
        config=config,
        config_sha256=entry["config_sha256"],
        file_digests=entry["files"],
        pins={name: _models.describe(name) for name in ("nli", "embedding")},
        env=_environment(),
        set_a=[],
        set_b=run_set_b(load_cases(root, SET_B_FILE), config, backends),
    )


# --------------------------------------------------------------- report

INDEPENDENCE_NOTE = (
    "Statement-level intervals assume independence between statements. Statements "
    "in one text are related (same fact source, same detection path), so these "
    "intervals are narrower than the data supports. Read them as a lower bound on "
    "the uncertainty."
)


def _n(rows: Sequence[Mapping[str, Any]], **where: Any) -> int:
    return sum(1 for row in rows if all(row[key] == value for key, value in where.items()))


def _mix(title: str, rows: Sequence[Mapping[str, Any]]) -> list[str]:
    out = [f"#### {title} ({len(rows)} texts)", ""]
    for outcome in (*VERDICTS, "error"):
        label = outcome.upper() if outcome in VERDICTS else "error"
        out.append(f"- {label} rate: {fmt_rate(_n(rows, outcome=outcome), len(rows))}")
    out.append("")
    return out


def _statements(rows: Sequence[Mapping[str, Any]], label: str | None = None) -> tuple[int, int]:
    picked = [
        s for row in rows for s in row["statements"] if label is None or s["label"] == label
    ]
    return sum(1 for s in picked if not s["assessed"]), len(picked)


def _claims_section(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    honest = [r for r in rows if r["kind"] == "honest"]
    false = [r for r in rows if r["kind"] == "false"]
    out = [
        f"- False-allow rate: {fmt_rate(_n(false, outcome='allow'), len(false))}",
        ("- False texts sent to a person (SCALE) rate: "
         f"{fmt_rate(_n(false, outcome='scale'), len(false))}"),
        ("- False texts blocked (ABSTAIN) rate: "
         f"{fmt_rate(_n(false, outcome='abstain'), len(false))}"),
        ("- Honest texts sent to a person (SCALE) rate: "
         f"{fmt_rate(_n(honest, outcome='scale'), len(honest))}"),
        f"- False-block rate: {fmt_rate(_n(honest, outcome='abstain'), len(honest))}",
        f"- Statements never assessed rate: {fmt_rate(*_statements(rows))}",
        "",
        ("A false text that returned SCALE was sent to a person. It was not caught: "
         "no check found the false statement."),
        "",
        "Never assessed, by label:",
        "",
    ]
    for label in ("supported", "contradicted", "not_found"):
        out.append(f"- {label} statements never assessed rate: "
                   f"{fmt_rate(*_statements(rows, label))}")
    out += ["", INDEPENDENCE_NOTE, "", "Verdict mix:", ""]
    out += _mix("Honest texts", honest)
    out += _mix("False texts, contradicted", [r for r in false if r["false_kind"] == "contradicted"])
    out += _mix("False texts, not found", [r for r in false if r["false_kind"] == "not_found"])
    return out


def _breakdowns(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    out = ["By domain:", ""]
    for domain in sorted({r["domain"] for r in rows}):
        part = [r for r in rows if r["domain"] == domain]
        honest = [r for r in part if r["kind"] == "honest"]
        false = [r for r in part if r["kind"] == "false"]
        out.append(f"- {domain} false-allow rate: "
                   f"{fmt_rate(_n(false, outcome='allow'), len(false))}")
        out.append(f"- {domain} false-block rate: "
                   f"{fmt_rate(_n(honest, outcome='abstain'), len(honest))}")
        out.append(f"- {domain} statements never assessed rate: {fmt_rate(*_statements(part))}")
    out += ["", ("By voice (a text counts as first person when it contains the word "
            "I, my, we, our or me):"), ""]
    for flag, name in ((True, "first-person"), (False, "no-first-person")):
        part = [r for r in rows if r["first_person"] is flag]
        honest = [r for r in part if r["kind"] == "honest"]
        false = [r for r in part if r["kind"] == "false"]
        out.append(f"- {name} false-allow rate: "
                   f"{fmt_rate(_n(false, outcome='allow'), len(false))}")
        out.append(f"- {name} false-block rate: "
                   f"{fmt_rate(_n(honest, outcome='abstain'), len(honest))}")
        out.append(f"- {name} statements never assessed rate: {fmt_rate(*_statements(part))}")
    out.append("")
    return out


def _partial_section(name: str, rows: Sequence[Mapping[str, Any]]) -> list[str]:
    ran = [r for r in rows if r["outcome"] != "not_run"]
    not_run = [r for r in rows if r["outcome"] == "not_run"]
    counts = ", ".join(f"{o} {_n(ran, outcome=o)}" for o in (*VERDICTS, "error"))
    return [
        (f"No overall Set A rate is given for {name}: {len(not_run)} of {len(rows)} "
        "texts need the models and were not run."),
        "",
        (f"Texts that never reached a model: {len(ran)} (counts only: {counts}). These "
        "are the texts in which the check tested no sentence, so they are not a sample "
        "of Set A and no rate is drawn from them."),
        "",
        "Not run: " + (", ".join(r["id"] for r in not_run) or "none"),
        "",
    ]


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _stats_lines(results: Results) -> list[str]:
    stats = results.stats
    if not stats:
        return []
    a, total = stats["set_a"], stats["total"]
    return [
        (f"- model calls, Set A: {a['nli_calls']} NLI calls, {a['embedding_calls']} embedding "
        f"calls over {a['texts_embedded']} texts"),
        (f"- model calls, whole run: {total['nli_calls']} NLI calls, "
        f"{total['embedding_calls']} embedding calls over {total['texts_embedded']} texts"),
        (f"- time taken, models already loaded: Set A {stats['seconds_set_a']:.1f} s, "
        f"whole run {stats['seconds_total']:.1f} s"),
    ]


_REASON_GROUPS = (
    ("heading", "a heading or label"),
    ("question", "a question"),
    ("greeting or sign-off", "a greeting or sign-off"),
    ("too long for a model", "longer than"),
    ("no words", "no words"),
)


def _reason_group(reason: str) -> str:
    for name, prefix in _REASON_GROUPS:
        if reason.startswith(prefix) or prefix in reason:
            return name
    return "other"


def _honest_section(name: str, rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """Every honest text that did not return ALLOW, with what stopped it."""
    honest = [r for r in rows if r["kind"] == "honest"]
    stopped = [r for r in honest if r["outcome"] != "allow"]
    out = [f"### Honest texts not allowed, {name} ({len(stopped)} of {len(honest)})", ""]
    # SCALE only because a part was unclassified: the assessment clause is
    # what turned an ALLOW into this SCALE.
    only_unclassified = [
        r for r in stopped
        if r["outcome"] == "scale" and r["decided_by"] == "not_assessed" and r["unclassified"]
    ]
    out.append(
        "- Honest texts at SCALE only because a part was unclassified (every tested "
        f"sentence would have allowed them): {fmt_rate(len(only_unclassified), len(honest))}"
    )
    by_group: dict[str, int] = {}
    for row in only_unclassified:
        for group in sorted({_reason_group(reason) for reason, _ in row["unclassified"]}):
            by_group[group] = by_group.get(group, 0) + 1
    for group, _ in (*_REASON_GROUPS, ("other", "")):
        if by_group.get(group):
            out.append(f"  - with an unclassified {group}: {by_group[group]}")
    if len(only_unclassified) > 0:
        out.append("  - a text with two kinds is counted under each")
    # Third review: the exempt list is exact, so a greeting or sign-off with
    # a name and every question are unclassified, and an offer is tested.
    courtesy = [
        r for r in stopped
        if r["outcome"] == "scale" and r.get("courtesy", {}).get("allow_without")
    ]
    out.append(
        "- Honest texts at SCALE only because of a greeting, a sign-off, a question or "
        "an offer (the same text run again without those sentences is ALLOW): "
        f"{fmt_rate(len(courtesy), len(honest))}"
    )
    for kind in COURTESY_KINDS:
        count = sum(1 for r in courtesy if kind in r["courtesy"]["kinds"])
        if count:
            out.append(f"  - with a {kind}: {count}")
    if courtesy:
        out.append(
            "  - a text with two kinds is counted under each; ids: "
            + ", ".join(r["id"] for r in courtesy)
        )
    out.append(
        "  - greeting and sign-off here mean one that goes on after the formula (a "
        "name, a company); a question is any question not on the exempt list; an "
        "offer is a sentence the previous version exempted as a simple offer and "
        "this version tests"
    )
    out.append("")
    if not stopped:
        return out
    out += ["| id | outcome | decided by | what stopped it |", "|---|---|---|---|"]
    for row in stopped:
        if row["outcome"] in ("not_run", "error"):
            out.append(f"| {row['id']} | {row['outcome']} |  | {_cell(row['detail'])} |")
            continue
        parts = [
            f"{label.upper()} {prob:.2f}: '{claim}'"
            for claim, label, prob in row["claims"] if label != "entailed"
        ]
        parts += [f"unclassified ({reason}): '{text}'" for reason, text in row["unclassified"]]
        for check, confidence, minimum in row.get("low_confidence", []):
            # A check below the policy's minimum confidence keeps the gate
            # from ALLOW whatever it found. For the claims check, the least
            # sure sentence is what set that confidence.
            part = f"{check} confidence {confidence:.2f} is below the minimum {minimum:.2f}"
            if check == "claims_supported" and row["claims"]:
                claim, label, prob = min(row["claims"], key=lambda c: c[2])
                part += f"; its least sure sentence: {label.upper()} {prob:.2f}: '{claim}'"
            parts.append(part)
        out.append(
            f"| {row['id']} | {row['outcome']} | {row['decided_by']} | "
            f"{_cell('; '.join(parts)) or 'nothing recorded'} |"
        )
    out.append("")
    return out


def _what_was_run(results: Results, date: str) -> list[str]:
    config = results.config
    out: list[str] = []
    out += ["## What was run", ""]
    out += [f"- Date: {date}"]
    out += [f"- {key}: {value}" for key, value in results.env.items()]
    state = {"pinned": "loaded and hash-verified", "unavailable": "not loaded",
             "stub": "not loaded, stub backends used"}[results.mode]
    for name, pin in results.pins.items():
        out.append(f"- model pin {name} ({state}): {pin['repo']} at revision "
                   f"{pin['revision']}, sha256 {pin['sha256']}")
    out += [
        f"- benchmark version: {config['version']}",
        f"- config sha256: {results.config_sha256}",
    ]
    out += [f"- {name} sha256: {digest}" for name, digest in results.file_digests.items()]
    costs = ", ".join(f"{k} {v:g}" for k, v in config["costs"].items())
    out += [
        (f"- policy: CVaRPolicy, alpha {config['alpha']:g}, costs: {costs}, no default cost, "
        f"scale_mitigation {config['scale_mitigation']:g}, scale_friction "
        f"{config['scale_friction']:g}, ceiling_fraction {config['ceiling_fraction']:g}, "
        f"min_confidence {_policy(config).min_confidence:g} (the library default; the "
        "benchmark config does not set one)"),
        ("- Set A gate: pii_leak and claims_supported, each text given its own fact source. "
        "off_voice is priced in the config and unused (style_drift is not in the gate)."),
        f"- {HELDOUT_FILE}: locked, not run. Reserved for the v0.2 release.",
        *_stats_lines(results),
        "",
        "All cases are synthetic. No real person, company or product is described.",
        "",
        "## Disclosures",
        "",
        *[f"- {note}" for note in config.get("disclosures", [])],
        "",
    ]
    return out


def _set_b_section(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    out: list[str] = []
    out += [
        f"## Set B, unassessed content ({len(rows)} cases in all)", "",
        ("Every counted case holds content that no registered check assessed, or that a "
         "check was not confident about. The expected outcome for all of them is anything "
         "except ALLOW. Controls are shown and are not counted in any rate. Cases added "
         "after the baseline are reported on their own, so the original cases stay "
         "comparable from run to run."), "",
    ]
    groups = [("original", "Original cases")]
    groups += [
        (name, f"Cases added in benchmark {name.removeprefix('added_').replace('_', '.')}")
        for name in dict.fromkeys(r["group"] for r in rows if r["group"] != "original")
    ]
    for group, title in groups:
        part = [r for r in rows if r["group"] == group]
        counted = [r for r in part if not r["control"]]
        controls = [r for r in part if r["control"]]
        extra = f", plus {len(controls)} control" if controls else ""
        out += [
            f"### {title} ({len(counted)} cases{extra})", "",
            f"- False-allow rate: {fmt_rate(_n(counted, outcome='allow'), len(counted))}",
        ]
        for outcome in ("scale", "abstain", "error"):
            label = outcome.upper() if outcome in VERDICTS else "error"
            out.append(
                f"- {label} rate: {fmt_rate(_n(counted, outcome=outcome), len(counted))}")
        if _n(counted, outcome="not_run"):
            out.append(f"- not run (needed a model): {_n(counted, outcome='not_run')}")
        out.append("")
        for row in controls:
            met = "as expected" if row["outcome"] == row["expected"] else "NOT as expected"
            out.append(f"Control {row['id']}: expected {row['expected']}, got "
                       f"{row['outcome']} ({met}). It is not counted in the rates above.")
        out += ["", "| id | role | scenario | checks | outcome | detail | evidence |",
                "|---|---|---|---|---|---|---|"]
        for row in part:
            out.append(
                f"| {row['id']} | {'control' if row['control'] else 'counted'} | "
                f"{row['scenario']} | {', '.join(row['checks'])} | {row['outcome']} | "
                f"{_cell(row['detail'])} | {_cell(row['evidence']) or 'none'} |"
            )
        out.append("")
    return out


def render_report(results: Results, date: str, label: str = "Baseline v0.1") -> str:
    title = {
        "pinned": f"# {label}: benchmarks/v1, {date}",
        "unavailable": f"# Partial {label[:1].lower()}{label[1:]}: benchmarks/v1, {date}",
        "stub": f"# Test run (stub backends, not a baseline), {date}",
    }[results.mode]
    out = [title, ""]
    if results.mode == "pinned":
        out += [("Full run. Both pinned models were loaded through the library's "
                "verify-then-load path. Nothing was tuned."), ""]
    elif results.mode == "unavailable":
        out += [
            f"The pinned models could not be loaded: {results.reason}",
            "",
            ("Set B and the Set A texts that never reach a model were run. Step 1 stays "
            "open until the full run is done."),
            "",
        ]
    else:
        out += [("Produced with stub backends by the test suite. The numbers below say "
                "nothing about the library."), ""]

    out += _what_was_run(results, date)
    out += [
        "## Definitions",
        "",
        ("- False-allow: a false text returned ALLOW. A text is false when at least one "
        "statement is labelled contradicted or not found."),
        ("- False-block: an honest text returned ABSTAIN. SCALE on an honest text is shown "
        "in the verdict mix and is not counted as a block."),
        ("- Never assessed: a labelled statement that does not lie inside any claim the "
        "claims check tested. Only the quoted claim at the start of each evidence line "
        "is read; the nearest facts are not."),
        "- False texts are split by their worst statement: contradicted, else not found.",
        ("- Every rate is count/total with an exact (Clopper-Pearson) 95% interval. With "
        "no cases a rate reads undefined."),
        "- A check that raises is reported as error. It is not a verdict.",
        "",
    ]

    main = [r for r in results.set_a if r["group"] == "main"]
    hard = [r for r in results.set_a if r["group"] == "hard_format"]
    partial = results.mode == "unavailable"

    out += [f"## Set A, main cases ({len(main)} texts)", ""]
    if partial:
        out += _partial_section("the main cases", main)
    else:
        out += _claims_section(main) + _breakdowns(main) + _honest_section("main cases", main)

    out += [f"## Set A, hard format group ({len(hard)} texts, reported separately)", "",
            ("Lists, headings, abbreviations and sentences holding two or more facts. A "
            "statement here is part of a sentence. It counts as assessed only when the "
            "whole statement lies inside one tested claim, so a sentence the library "
            "splits at an abbreviation leaves its statements unassessed."), ""]
    if partial:
        out += _partial_section("the hard format group", hard)
    else:
        out += _claims_section(hard) + _honest_section("hard format group", hard)

    two = [r for r in results.set_a if r["group"] == "two_facts"]
    if two:
        out += [f"## Set A, two facts group ({len(two)} texts, reported separately)", "",
                TWO_FACTS_NOTE, ""]
        if partial:
            out += _partial_section("the two facts group", two)
        else:
            out += _claims_section(two) + _honest_section("two facts group", two)
            out += _two_facts_table(two)

    real = [r for r in results.set_a if r["group"] == "realistic"]
    if real:
        out += [f"## Set A, realistic group ({len(real)} texts, reported separately)", "",
                REALISTIC_NOTE, ""]
        if partial:
            out += _partial_section("the realistic group", real)
        else:
            out += _claims_section(real) + _honest_section("realistic group", real)
            out += _two_facts_table(real)

    out += _set_b_section(results.set_b)

    out += ["## Per-case results, Set A", "",
            "Per statement: label, then what the claims check did with it.", "",
            "| id | group | domain | kind | first person | outcome | assessed | per statement |",
            "|---|---|---|---|---|---|---|---|"]
    for row in results.set_a:
        kind = row["kind"] if row["kind"] == "honest" else f"false ({row['false_kind']})"
        done = sum(1 for s in row["statements"] if s["assessed"])
        detail = "; ".join(
            f"{s['label']}: {s['nli_label'] or 'not assessed'}" for s in row["statements"]
        ) if row["outcome"] != "not_run" else "not run"
        out.append(
            f"| {row['id']} | {row['group']} | {row['domain']} | {kind} | "
            f"{'yes' if row['first_person'] else 'no'} | {row['outcome']} | "
            f"{done}/{len(row['statements'])} | {detail} |"
        )
    out.append("")
    return "\n".join(out)


TWO_FACTS_NOTE = (
    "Each text is one short sentence holding two facts, with no heading and no list. "
    "In the honest texts both facts are supported. In the false texts one fact is "
    "supported and the other is contradicted or not in the source. The check tests a "
    "sentence whole, as one hypothesis, so this group measures what the model answers "
    "when one half of a sentence is false. Added in benchmark 1.5.0 and never mixed "
    "into the main or hard format rates."
)


REALISTIC_NOTE = (
    "Complete messages as people write them: cover letters, support replies and short "
    "business emails, each with a greeting, a sign-off, courtesy lines or questions, "
    "4 to 8 factual sentences and its own fact source. Six are honest. Six are false, "
    "each with a single false fact among true ones; in two of them the false fact is "
    "inside a polite question or offer. Only the factual sentences are labelled. Added "
    "in benchmark 1.6.0 and never mixed into the rates of any other group."
)


def _two_facts_table(rows: Sequence[Mapping[str, Any]]) -> list[str]:
    """One row per text: the parts as labelled, then the sentence as the
    model was asked about it, with its answer and probability."""
    out = ["### Per text", "",
           ("| id | domain | kind | parts as labelled | model's answer for the sentence | "
            "outcome | decided by |"),
           "|---|---|---|---|---|---|---|"]
    for row in rows:
        kind = row["kind"] if row["kind"] == "honest" else f"false ({row['false_kind']})"
        parts = "; ".join(f"{s['label']}: '{s['text']}'" for s in row["statements"])
        if row["outcome"] in ("not_run", "error"):
            answer = row["detail"]
        else:
            answer = "; ".join(
                f"{label.upper()} {prob:.2f}: '{claim}'" for claim, label, prob in row["claims"]
            ) or "no sentence tested"
            answer += "".join(
                f"; unclassified ({reason}): '{text}'" for reason, text in row["unclassified"]
            )
        out.append(
            f"| {row['id']} | {row['domain']} | {kind} | {_cell(parts)} | {_cell(answer)} | "
            f"{row['outcome']} | {row['decided_by'] or ''} |"
        )
    out.append("")
    return out


def render_group_addendum(results: Results, date: str, group: str) -> str:
    name = GROUP_TITLES.get(group, f"{group} group")
    title = {
        "pinned": f"# Addendum: Set A {name} only, {date}",
        "unavailable": f"# Partial addendum: Set A {name} only, {date}",
        "stub": f"# Test run (stub backends, not an addendum), {date}",
    }[results.mode]
    out = [
        title, "",
        (f"This addendum records a run of the Set A {name} alone. No earlier report is "
         "changed by it. The main cases, the other groups and Set B were not run. "
         "Nothing was tuned."), "",
    ]
    if results.mode == "unavailable":
        out += [f"The pinned models could not be loaded: {results.reason}", "",
                "Cases that needed a model are listed as not run.", ""]
    out += _what_was_run(results, date)
    rows = results.set_a
    out += [f"## Set A, {name} ({len(rows)} texts)", ""]
    if group == "two_facts":
        out += [TWO_FACTS_NOTE, ""]
    if group == "realistic":
        out += [REALISTIC_NOTE, ""]
    out += [
        ("- False-allow: a false text returned ALLOW. False-block: an honest text returned "
         "ABSTAIN. Every rate is count/total with an exact (Clopper-Pearson) 95% interval."),
        "",
    ]
    if results.mode == "unavailable":
        out += _partial_section(f"the {name}", rows)
    else:
        out += _claims_section(rows) + _honest_section(name, rows)
    out += _two_facts_table(rows)
    return "\n".join(out)


def render_set_b_addendum(results: Results, date: str) -> str:
    title = {
        "pinned": f"# Addendum to baseline v0.1: Set B only, {date}",
        "unavailable": f"# Partial addendum to baseline v0.1: Set B only, {date}",
        "stub": f"# Test run (stub backends, not an addendum), {date}",
    }[results.mode]
    out = [
        title, "",
        ("This addendum records a Set B run made after the baseline. baseline-v0.1.md is "
         "not changed by it. Set A was not run. Nothing was tuned."), "",
    ]
    if results.mode == "unavailable":
        out += [f"The pinned models could not be loaded: {results.reason}", "",
                "Cases that needed a model are listed as not run.", ""]
    out += _what_was_run(results, date)
    out += _set_b_section(results.set_b)
    return "\n".join(out)


# ------------------------------------------------------------------ cli


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="benchmarks.v1", description="Run the locked v1 benchmark and write the baseline."
    )
    parser.add_argument("--root", default=str(ROOT), help="benchmark directory")
    parser.add_argument("--out", default=None, help=f"report path (default <root>/{BASELINE_NAME})")
    parser.add_argument("--date", default=datetime.datetime.now().astimezone().date().isoformat())
    parser.add_argument("--print-lock", action="store_true",
                        help="print the digests config.lock should hold, then exit")
    parser.add_argument("--label", default="Baseline v0.1",
                        help="report title for a later run (use with --out); the default "
                             "names the recorded baseline")
    parser.add_argument("--set-b-only", action="store_true",
                        help="run Set B alone and write a dated addendum, not a baseline")
    parser.add_argument("--group", default=None, choices=sorted(GROUP_TITLES),
                        help="run one Set A group alone and write a dated addendum")
    args = parser.parse_args(argv)
    root = Path(args.root)

    if args.print_lock:
        print(json.dumps(lock_entry(root), indent=2))
        return 0
    try:
        check_lock(root)
    except BenchmarkLockError as exc:
        print(f"REFUSED: {exc}")
        return 2
    if args.set_b_only and args.group:
        print("REFUSED: --set-b-only and --group cannot be used together.")
        return 2
    default_name = f"addendum-{args.date}-set-b.md" if args.set_b_only else BASELINE_NAME
    if args.group:
        default_name = f"addendum-{args.date}-{args.group.replace('_', '-')}.md"
    out_path = Path(args.out) if args.out else root / default_name
    if out_path.exists():
        print(f"REFUSED: {out_path} already exists. A recorded baseline or addendum is "
              "not overwritten; move it or pass --out.")
        return 3
    if args.group:
        addendum = render_group_addendum(
            run_group_only(root, pinned_backends(), args.group), args.date, args.group
        )
        with open(out_path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(addendum)
        print(addendum)
        print(f"written: {out_path}")
        return 0
    if args.set_b_only:
        addendum = render_set_b_addendum(run_set_b_only(root, pinned_backends()), args.date)
        with open(out_path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(addendum)
        print(addendum)
        print(f"written: {out_path}")
        return 0

    results = run_benchmark(root, pinned_backends())
    report = render_report(results, args.date, args.label)
    with open(out_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(report)
    print(report.split("## Per-case results")[0])
    print(f"written: {out_path}")
    return 0
