"""The outcome callback: the ONLY mutation in the system.

An execution outcome amends a stored record's execution_outcome block —
and nothing else. The verifier treats that block as outside the
recomputation boundary: verdicts are recomputed from decision-time
fields; outcomes are provenance, not inputs.

Conventional detail keys, documented and deliberately NOT validated
(convention, not schema, so other deployments aren't wearing
First-Qualified's shoes):
  user_edit_distance: how much the human changed the output post-ALLOW
  employer_response:  what came back, if anything

The detail is stored, and it is text somebody else wrote. Every string and
every key in it is masked first (core/masking.py) with the patterns and
`mask_terms`. A detail that cannot be masked is not stored: the outcome is
recorded with one line in its place that names a type.
"""
from __future__ import annotations

import warnings
from collections.abc import Mapping, Sequence
from typing import Any

from decision_governor.core import masking
from decision_governor.instrumentation.records import now_iso
from decision_governor.instrumentation.sinks import Sink


def _masked_detail(
    detail: Mapping[str, Any] | None, mask_terms: Sequence[str] | None
) -> dict[str, Any]:
    try:
        if mask_terms is None:
            raise masking.MaskingError("terms")
        masked = masking.mask_value(dict(detail or {}), mask_terms)
    except Exception as exc:  # noqa: BLE001 - never stored unmasked
        warnings.warn(
            "report_outcome: the detail could not be masked "
            f"({type(exc).__name__}) and was not stored",
            RuntimeWarning,
            stacklevel=3,
        )
        return {"n/a": f"detail not stored: it could not be masked ({type(exc).__name__})"}
    return dict(masked)


def report_outcome(
    sink: Sink,
    record_id: str,
    ok: bool,
    detail: Mapping[str, Any] | None = None,
    mask_terms: Sequence[str] | None = (),
) -> dict[str, Any]:
    """Idempotent last-write-wins; `revision` counts the writes so an
    auditor can see that an outcome was amended.

    `mask_terms` are custom terms to mask in the detail beside the
    patterns. Governor.report_outcome passes its registered checks' terms.
    """
    record = sink.read(record_id)  # UnknownRecord if absent
    previous = record.get("execution_outcome") or {}
    record["execution_outcome"] = {
        "reported": True,
        "ok": ok,
        "reported_at": now_iso(),
        "detail": _masked_detail(detail, mask_terms),
        "revision": int(previous.get("revision", 0)) + 1,
    }
    sink.write(record)
    return record
