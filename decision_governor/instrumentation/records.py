"""The record builder: verdict + policy internals + context -> the
record dict of the current schema. A pure function, deliberately separated from writing,
so tests can assert record shape without a database.

The context itself never enters the record, only its digest over the
digestible view. Fact sources, style refs and tool-call objects are not
copied into the record as such.

That is not the same as "no caller text reaches the log". Every string a
record can hold, and what is done to it before it is stored:

Masked (core/masking.py: the pii_leak patterns, and every custom term
known to the gate, which is context["custom_terms"] plus the terms of
every registered check):
- checks[].evidence, for every check, built-in or custom. The engine masks
  it before the verdict exists, so what is stored is what the verdict and
  its reasons show. Evidence that is not a list of strings, or that cannot
  be masked, is not stored: the check is recorded as not_assessed with one
  line naming a type.
- aggregate_reason. Masked by the engine, in the verdict too.
- scale_path. The stored copy is masked. The verdict gives the caller's
  own argument back exactly.
- checks[].describe: every string and every key in what a check's
  describe() returns, except the values of its top-level "name" and
  "class", which are identifiers.
- checks[].risk and risk.gate: every string VALUE a policy wrote into
  context["risk"], except five fixed words the library itself writes
  there (allow, scale, abstain, independent, comonotonic upper bound),
  which are stored exactly. Keys are field names and are kept.
- execution_outcome.detail: every string and key, masked when the outcome
  is reported, with the patterns and the registered checks' terms. The
  custom_terms of the original evaluation's context are not known then.

Not masked, because they are identifiers that must stay exact (the log is
queried by them, the verifier and the monitor group by them): check names,
the gate name, the deployment name, the policy's class name, cost names
(the keys of costs, the values of cost_map, default_cost), field names,
decided_by and the decisions. Do not build any of these from caller or
output text.

Not text: scores, confidences, costs, timestamps, record_id, and
context_digest (a SHA-256 of the context, which is itself never stored).

When a string cannot be masked it is replaced by a line that says so and
names a type. Unmasked text is never stored as a fallback.

Records written before this rule (2026-12-26) are stored as they were
written. An export masks them: every record is copied and the fields
listed above are masked again in the copy, with the patterns only (the
custom terms of the gate that wrote a record are not known at export), so
a bundle holds no email address, phone number, SSN-shaped number or street
address the patterns recognise. Masking twice equals masking once, so a
record that was already masked is exported unchanged. The log itself still
holds what an older record held: export never changes the log, and a
custom term in an older record is not masked by it.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

from decision_governor.core import masking
from decision_governor.core.results import Verdict
from decision_governor.instrumentation.canonical import digest_of, digestible_view
from decision_governor.instrumentation.schema import SCHEMA_VERSION


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def policy_config(policy: Any) -> dict[str, Any]:
    """The policy's recomputation parameters, by known attribute.
    Everything the verifier needs to re-derive judgments — no more."""
    config: dict[str, Any] = {"policy": type(policy).__name__}
    for attr in (
        "alpha", "scale_at", "abstain_at", "scale_mitigation",
        "scale_friction", "ceiling_fraction", "default_cost", "top_k",
        "min_confidence",
    ):
        value = getattr(policy, attr, None)
        if value is not None:
            config[attr] = value
    cost_map = getattr(policy, "cost_map", None)
    if cost_map:
        config["cost_map"] = dict(cost_map)
    costs = getattr(policy, "costs", None)
    if costs is not None and hasattr(costs, "as_dict"):
        config["costs"] = dict(costs.as_dict())
    return config


# Strings the built-in policies write into a risk block. They are fixed
# words of the library, never caller text, and are stored exactly: a
# caller term that happens to equal one must not rewrite what the policy
# recorded.
RISK_WORDS = frozenset({"allow", "scale", "abstain", "independent", "comonotonic upper bound"})
# Values of a describe() that are identifiers.
_DESCRIBE_IDENTIFIERS = ("name", "class")


def _not_stored(what: str, exc: BaseException | None) -> str:
    kind = type(exc).__name__ if exc is not None else "the gate's custom terms could not be read"
    return f"n/a: {what} not stored: it could not be masked ({kind})"


def _masked_text(value: Any, terms: Sequence[str] | None, what: str) -> Any:
    if not isinstance(value, str):
        return value
    if terms is None:
        return _not_stored(what, None)
    try:
        return masking.mask_text(value, terms)
    except Exception as exc:  # noqa: BLE001 - never stored unmasked
        return _not_stored(what, exc)


def _masked_describe(
    describe: Mapping[str, Any], terms: Sequence[str] | None, fallback: Mapping[str, Any]
) -> dict[str, Any]:
    kept = {key: describe[key] for key in _DESCRIBE_IDENTIFIERS if key in describe}
    try:
        if terms is None:
            raise masking.MaskingError("terms")
        rest = {key: value for key, value in describe.items() if key not in kept}
        masked = masking.mask_value(rest, terms)
        if any(key in masked for key in kept):
            raise masking.MaskingError("two keys are the same once masked")
        return {**masked, **kept}
    except Exception as exc:  # noqa: BLE001 - never stored unmasked
        return {**fallback, "n/a": _not_stored("describe()", None if terms is None else exc)}


def _masked_risk(block: Any, terms: Sequence[str] | None, _depth: int = 0) -> Any:
    """A risk block with its string values masked and its keys kept."""
    if isinstance(block, str):
        return block if block in RISK_WORDS else _masked_text(block, terms, "this text was")
    if _depth >= masking.MAX_DEPTH:
        return _not_stored("this block was", None)
    if isinstance(block, Mapping):
        return {key: _masked_risk(value, terms, _depth + 1) for key, value in block.items()}
    if isinstance(block, (list, tuple)):
        return [_masked_risk(item, terms, _depth + 1) for item in block]
    return block


def build_record(
    verdict: Verdict,
    policy: Any,
    context: Mapping[str, Any],
    deployment: str,
    describes: Mapping[str, Mapping[str, Any]] | None = None,
    mask_terms: Sequence[str] | None = (),
) -> dict[str, Any]:
    """One decision, exactly as the audit bundle will carry it.

    `mask_terms` are the gate's custom terms, masked beside the patterns
    in every free-text field (the module docstring lists them). None means
    the terms could not be read: those fields are then not stored.
    """
    describes = describes or {}
    checks: list[dict[str, Any]] = []
    risk_blocks = context.get("risk", {}) if isinstance(context, Mapping) else {}
    for record in verdict.records:
        entry: dict[str, Any] = {
            "name": record.name,
            "score": record.result.score,
            "confidence": record.result.confidence,
            "deterministic": record.deterministic,
            "decision": record.decision.value,
            # Schema 1.1 (Amendment 3): what the check did with the output.
            "assessment": record.result.assessment.value,
            "evidence": list(record.result.evidence),
            "describe": _masked_describe(
                dict(
                    describes.get(
                        record.name,
                        {"name": record.name, "deterministic": record.deterministic},
                    )
                ),
                mask_terms,
                {"name": record.name, "deterministic": record.deterministic},
            ),
        }
        per_check_risk = risk_blocks.get(record.name)
        if isinstance(per_check_risk, Mapping):
            entry["risk"] = _masked_risk(dict(per_check_risk), mask_terms)
        checks.append(entry)

    gate_block = risk_blocks.get("__gate__")
    risk: dict[str, Any] = {
        **policy_config(policy),
        "decided_by": verdict.decided_by,
    }
    if isinstance(gate_block, Mapping):
        risk["gate_cvar"] = gate_block.get("gate_cvar")
        risk["enumeration"] = (
            "exact" if gate_block.get("exact") else "comonotonic_bound"
        )
        risk["gate"] = _masked_risk(dict(gate_block), mask_terms)
    barred = [
        record.name
        for record in verdict.records
        if isinstance(risk_blocks.get(record.name), Mapping)
        and risk_blocks[record.name].get("allow_barred_by_ceiling")
    ]
    risk["allow_barred_by_ceiling"] = barred
    # Schema 1.2 (Amendment 4): the minimum confidence in force, taken from
    # the verdict (a policy that declares none was given the default), and
    # every selected check below it, whatever the verdict was.
    risk["min_confidence"] = verdict.min_confidence
    risk["low_confidence"] = [
        {
            "check": record.name,
            "confidence": record.result.confidence,
            "min_confidence": verdict.min_confidence,
        }
        for record in verdict.low_confidence
    ]

    return {
        "schema_version": SCHEMA_VERSION,
        "record_id": verdict.record_id,
        "recorded_at": now_iso(),
        "deployment": deployment,
        "gate": context.get("gate") if isinstance(context, Mapping) else None,
        "decision": verdict.decision.value,
        "decided_by": verdict.decided_by,
        "scale_path": _masked_text(verdict.scale_path, mask_terms, "scale_path"),
        "aggregate_reason": _masked_text(
            verdict.aggregate_reason, mask_terms, "aggregate_reason"
        ),
        "checks": checks,
        "risk": risk,
        "context_digest": digest_of(digestible_view(_without_risk(context))),
        "execution_outcome": {"reported": False, "revision": 0},
    }


def masked_copy(record: Mapping[str, Any]) -> dict[str, Any]:
    """A deep copy of a stored record with its free-text fields masked
    again by the patterns: what an export writes. The record given, and the
    log it came from, are not changed. Works on every schema version; no
    field a verdict is recomputed from is touched, and identifiers stay
    exact. A field that cannot be masked is replaced by a line saying so."""
    import copy

    out: dict[str, Any] = copy.deepcopy(dict(record))
    no_terms: tuple[str, ...] = ()
    for key in ("scale_path", "aggregate_reason"):
        out[key] = _masked_text(out.get(key), no_terms, key)
    for check in out.get("checks") or []:
        if not isinstance(check, dict):
            continue
        evidence = check.get("evidence")
        if isinstance(evidence, list):
            check["evidence"] = [
                _masked_text(line, no_terms, "this evidence line was")
                if isinstance(line, str) else line
                for line in evidence
            ]
        describe = check.get("describe")
        if isinstance(describe, Mapping):
            check["describe"] = _masked_describe(
                describe, no_terms,
                {key: describe[key] for key in _DESCRIBE_IDENTIFIERS if key in describe},
            )
        if isinstance(check.get("risk"), Mapping):
            check["risk"] = _masked_risk(dict(check["risk"]), no_terms)
    risk = out.get("risk")
    if isinstance(risk, dict) and isinstance(risk.get("gate"), Mapping):
        risk["gate"] = _masked_risk(dict(risk["gate"]), no_terms)
    outcome = out.get("execution_outcome")
    if isinstance(outcome, dict) and "detail" in outcome:
        try:
            outcome["detail"] = masking.mask_value(outcome["detail"], no_terms)
        except Exception as exc:  # noqa: BLE001 - never exported unmasked
            outcome["detail"] = _not_stored("the outcome detail was", exc)
    return out


def _without_risk(context: Mapping[str, Any]) -> dict[str, Any]:
    # The risk block is policy telemetry already captured in the record;
    # the digest covers the CALLER's context as supplied.
    if not isinstance(context, Mapping):
        return {}
    return {k: v for k, v in context.items() if k != "risk"}
