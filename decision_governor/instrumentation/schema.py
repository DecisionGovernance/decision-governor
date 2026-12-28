"""Record schemas, embedded in the package so audit bundles carry them.

v1.0 is the schema v0.1.0 wrote and is kept here unchanged, so bundles
written by that release still verify. v1.1 (Registry Amendment 3) adds a
required `assessment` to every check entry and `not_assessed` to the
decided_by vocabulary. v1.2 (Registry Amendment 4) adds two required
fields to the risk block, `min_confidence` and `low_confidence`, and
`low_confidence` to the decided_by vocabulary. The version also states the
risk rule a record was decided under: score times confidence for 1.0 and
1.1, the score alone for 1.2.

Validation is a minimal hand-rolled checker (the base install stays
dependency-light); it verifies required keys and primitive types, not
full JSON Schema semantics.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

SCHEMA_V1_0: dict[str, Any] = {
    "schema_version": "1.0",
    "type": "object",
    "required": {
        "schema_version": "string",
        "record_id": "string",
        "recorded_at": "string",
        "deployment": "string",
        "gate": "string_or_null",
        "decision": "string",
        "decided_by": "string",
        "scale_path": "string_or_null",
        "aggregate_reason": "string_or_null",
        "checks": "array",
        "risk": "object",
        "context_digest": "string",
        "execution_outcome": "object",
    },
    "check_entry_required": {
        "name": "string",
        "score": "number",
        "confidence": "number",
        "deterministic": "boolean",
        "decision": "string",
        "evidence": "array",
        "describe": "object",
    },
    "enums": {
        "decision": ["allow", "scale", "abstain"],
        "decided_by": ["per_check", "aggregate", "ceiling"],
    },
}

SCHEMA_V1_1: dict[str, Any] = {
    "schema_version": "1.1",
    "type": "object",
    "required": dict(SCHEMA_V1_0["required"]),
    "check_entry_required": {
        **SCHEMA_V1_0["check_entry_required"],
        # Required, never defaulted: a 1.1 record that does not say what
        # each check did with the output is not a valid record.
        "assessment": "string",
    },
    "enums": {
        "decision": ["allow", "scale", "abstain"],
        "decided_by": ["per_check", "aggregate", "ceiling", "not_assessed"],
    },
    "check_entry_enums": {
        "assessment": ["assessed", "partial", "not_assessed", "not_applicable"],
    },
}

SCHEMA_V1_2: dict[str, Any] = {
    "schema_version": "1.2",
    "type": "object",
    "required": dict(SCHEMA_V1_1["required"]),
    "check_entry_required": dict(SCHEMA_V1_1["check_entry_required"]),
    "enums": {
        "decision": ["allow", "scale", "abstain"],
        "decided_by": [
            "per_check", "aggregate", "ceiling", "not_assessed", "low_confidence",
        ],
    },
    "check_entry_enums": dict(SCHEMA_V1_1["check_entry_enums"]),
    # Required, never defaulted: a 1.2 record that does not say what the
    # minimum confidence was, and which checks were below it, is not valid.
    "risk_required": {
        "min_confidence": "number",
        "low_confidence": "array",
    },
    # Each entry of risk.low_confidence.
    "low_confidence_entry_required": {
        "check": "string",
        "confidence": "number",
        "min_confidence": "number",
    },
}

SCHEMAS: dict[str, dict[str, Any]] = {
    "1.0": SCHEMA_V1_0, "1.1": SCHEMA_V1_1, "1.2": SCHEMA_V1_2,
}

# What this version of the library writes.
SCHEMA_VERSION = "1.2"
SCHEMA: dict[str, Any] = SCHEMA_V1_2

_TYPE_CHECKS = {
    "string": lambda v: isinstance(v, str),
    "string_or_null": lambda v: v is None or isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
}


def validate_record(record: Mapping[str, Any]) -> list[str]:
    """Return a list of problems; empty list means the record validates.

    A record is validated against the schema it declares. An unknown or
    missing version is itself a problem, and the record is then checked
    against the current schema so the rest of what is wrong is named too.
    """
    problems: list[str] = []
    declared = record.get("schema_version")
    schema = SCHEMAS.get(declared) if isinstance(declared, str) else None
    if schema is None:
        if "schema_version" in record:
            problems.append(
                f"unsupported schema_version {declared!r}; supported: "
                f"{', '.join(sorted(SCHEMAS))}"
            )
        schema = SCHEMA
    for key, kind in schema["required"].items():
        if key not in record:
            problems.append(f"missing required field {key!r}")
        elif not _TYPE_CHECKS[kind](record[key]):
            problems.append(f"field {key!r} is not of type {kind}")
    for field, allowed in schema["enums"].items():
        if field in record and record[field] not in allowed:
            problems.append(f"field {field!r} value {record[field]!r} not in {allowed}")
    for index, entry in enumerate(record.get("checks", []) or []):
        if not isinstance(entry, dict):
            problems.append(f"checks[{index}] is not an object")
            continue
        for key, kind in schema["check_entry_required"].items():
            if key not in entry:
                problems.append(f"checks[{index}] missing {key!r}")
            elif not _TYPE_CHECKS[kind](entry[key]):
                problems.append(f"checks[{index}].{key} is not of type {kind}")
        for key, allowed in schema.get("check_entry_enums", {}).items():
            if key in entry and isinstance(entry[key], str) and entry[key] not in allowed:
                problems.append(
                    f"checks[{index}].{key} value {entry[key]!r} not in {allowed}"
                )
    risk = record.get("risk")
    if isinstance(risk, dict):
        for key, kind in schema.get("risk_required", {}).items():
            if key not in risk:
                problems.append(f"risk missing {key!r}")
            elif not _TYPE_CHECKS[kind](risk[key]):
                problems.append(f"risk.{key} is not of type {kind}")
        minimum = risk.get("min_confidence")
        if (
            "risk_required" in schema
            and isinstance(minimum, (int, float))
            and not isinstance(minimum, bool)
            and not 0.0 <= minimum <= 1.0
        ):
            problems.append(f"risk.min_confidence value {minimum!r} is not in [0, 1]")
        entry_fields = schema.get("low_confidence_entry_required", {})
        listed = risk.get("low_confidence")
        if entry_fields and isinstance(listed, list):
            for index, entry in enumerate(listed):
                if not isinstance(entry, dict):
                    problems.append(f"risk.low_confidence[{index}] is not an object")
                    continue
                for key, kind in entry_fields.items():
                    if key not in entry:
                        problems.append(f"risk.low_confidence[{index}] missing {key!r}")
                    elif not _TYPE_CHECKS[kind](entry[key]):
                        problems.append(
                            f"risk.low_confidence[{index}].{key} is not of type {kind}"
                        )
    return problems
