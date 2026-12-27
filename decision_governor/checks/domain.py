"""output_domain: deterministic safety check on output shape.

Score is the fraction of rules violated — the one deterministic check
where graduated score is natural — with each violated rule named.
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

from decision_governor.checks._base import CheckBase, read_output
from decision_governor.core.types import Assessment, CheckResult

_JSON_TYPES: dict[str, type | tuple[type, ...]] = {
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "array": list,
    "object": dict,
}

# The whole of the JSON-schema subset this check implements (Amendment 3,
# second follow-up). At the top level: `required`, `properties`, and
# `type` when it is "object". Inside a property: `type`, when it is one of
# _JSON_TYPES. Annotations assert nothing, so they are exempt. Every other
# keyword or type name is a rule the caller wrote and this check did not
# evaluate: the result is partial and the keyword is named. To widen the
# subset, implement the keyword and add it here with a test.
_SCHEMA_ANNOTATIONS = frozenset({
    "title", "description", "$comment", "examples", "default", "$schema", "$id",
})
# Every rule name this check evaluates. A name in context["domain_rules"]
# that is not one of these (a misspelling, a rule from another version) is a
# rule the caller wrote and nothing evaluated: the result is partial and the
# name is given.
RULE_NAMES = frozenset({
    "min_length", "max_length", "required_sections", "forbidden_sections", "json_schema",
})

_TOP_LEVEL_KEYWORDS = frozenset({"required", "properties", "type"})
_PROPERTY_KEYWORDS = frozenset({"type"})


def unimplemented_schema_parts(schema: Mapping[str, Any]) -> list[str]:
    """Every keyword or type name in `schema` that OutputDomain does not
    evaluate, by path, in a stable order."""
    found: list[str] = []
    for keyword in schema:
        if keyword not in _TOP_LEVEL_KEYWORDS and keyword not in _SCHEMA_ANNOTATIONS:
            found.append(str(keyword))
    if "type" in schema and schema["type"] != "object":
        found.append(f"type {schema['type']!r}")
    properties = schema.get("properties", {})
    if not isinstance(properties, Mapping):
        return sorted([*found, "properties (not a mapping)"])
    for name, spec in properties.items():
        where = f"properties.{name}"
        if not isinstance(spec, Mapping):
            found.append(f"{where} (not a mapping)")
            continue
        for keyword in spec:
            if keyword not in _PROPERTY_KEYWORDS and keyword not in _SCHEMA_ANNOTATIONS:
                found.append(f"{where}.{keyword}")
        declared = spec.get("type")
        if "type" in spec and not (isinstance(declared, str) and declared in _JSON_TYPES):
            found.append(f"{where}.type {declared!r}")
    return sorted(found)


class OutputDomain(CheckBase):
    """Length bounds, required/forbidden sections, and a minimal
    JSON-schema subset (`required` + `properties.<name>.type`) when the
    output is structured. A schema that uses anything outside that subset
    (maximum, enum, additionalProperties, an unknown type name, ...) gives
    a partial result naming what was not evaluated. Constructor rules merge with per-call
    context["domain_rules"] (context wins on conflicts)."""

    name = "output_domain"
    deterministic = True

    def __init__(
        self,
        min_length: int | None = None,
        max_length: int | None = None,
        required_sections: Sequence[str] = (),
        forbidden_sections: Sequence[str] = (),
        json_schema: Mapping[str, Any] | None = None,
    ) -> None:
        self._rules: dict[str, Any] = {
            "min_length": min_length,
            "max_length": max_length,
            "required_sections": tuple(required_sections),
            "forbidden_sections": tuple(forbidden_sections),
            "json_schema": dict(json_schema) if json_schema else None,
        }

    def _config(self) -> dict[str, Any]:
        return {k: v for k, v in self._rules.items() if v}

    def _merged_rules(self, context: Mapping[str, Any]) -> dict[str, Any]:
        rules = dict(self._rules)
        rules.update(context.get("domain_rules", {}))
        return rules

    def run(self, output: Any, context: Mapping[str, Any]) -> CheckResult:
        rules = self._merged_rules(context)
        reading = read_output(output, context)
        # Length and section rules are about the output's own prose. They
        # can be evaluated only on a string or a .text attribute: the
        # length of a dict, or of an object's repr, is not a fact about it.
        text = reading.text if reading.plain else None
        violations: list[str] = []
        gaps: list[str] = []
        configured = 0
        total = 0  # rules actually evaluated

        def text_rule(name: str) -> bool:
            nonlocal configured, total
            configured += 1
            if text is None:
                gaps.append(f"{name} needs readable text")
                return False
            total += 1
            return True

        if rules.get("min_length") is not None and text_rule("min_length"):
            assert text is not None
            if len(text) < rules["min_length"]:
                violations.append(
                    f"min_length: {len(text)} chars < required {rules['min_length']}"
                )
        if rules.get("max_length") is not None and text_rule("max_length"):
            assert text is not None
            if len(text) > rules["max_length"]:
                violations.append(
                    f"max_length: {len(text)} chars > allowed {rules['max_length']}"
                )
        for section in rules.get("required_sections", ()):
            if text_rule("required_sections"):
                assert text is not None
                if section.lower() not in text.lower():
                    violations.append(f"required section missing: {section!r}")
        for section in rules.get("forbidden_sections", ()):
            if text_rule("forbidden_sections"):
                assert text is not None
                if section.lower() in text.lower():
                    violations.append(f"forbidden section present: {section!r}")

        schema = rules.get("json_schema")
        if schema:
            configured += 1
            # A JSON string, or a mapping given directly. The text of some
            # other object is not its structure.
            data: Any = text if text is not None else output
            if isinstance(data, (str, Mapping)):
                total += 1
                violations.extend(self._schema_violations(data, schema))
                if self._has_nested_values(data):
                    gaps.append(
                        "json_schema subset validates top-level properties only; "
                        "nested values were not validated"
                    )
            else:
                gaps.append("json_schema needs a JSON string or a mapping")
            unimplemented = unimplemented_schema_parts(schema)
            if unimplemented:
                gaps.append(
                    "json_schema parts this check does not implement were not "
                    "evaluated: " + ", ".join(unimplemented)
                )

        unknown = sorted(repr(name) for name in rules if name not in RULE_NAMES)
        if unknown:
            gaps.append(
                "unknown rule name, not evaluated: " + ", ".join(unknown)
                + " (known: " + ", ".join(sorted(RULE_NAMES)) + ")"
            )
        if configured == 0:
            if unknown:
                return self.skip("no known domain rule is configured; " + gaps[-1])
            return self.skip("no domain rules configured")
        if text is not None and not reading.complete:
            gaps.append(reading.reason)
        if total == 0:
            return self.skip(
                "no configured rule could be evaluated on this output: "
                + "; ".join(sorted(set(gaps)))
            )
        # A schema can contribute several named violations but counts once.
        score = min(len(violations), total) / total
        evidence = list(violations)
        if gaps:
            evidence.append("n/a: " + "; ".join(sorted(set(gaps))))
        return CheckResult(
            score=score, confidence=1.0, evidence=evidence,
            assessment=Assessment.PARTIAL if gaps else Assessment.ASSESSED,
        )

    @staticmethod
    def _has_nested_values(data: Any) -> bool:
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                return False
        if not isinstance(data, Mapping):
            return False
        return any(isinstance(value, (Mapping, list, tuple)) for value in data.values())

    @staticmethod
    def _schema_violations(output: Any, schema: Mapping[str, Any]) -> list[str]:
        data: Any = output
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                return ["json_schema: output is not valid JSON"]
        if not isinstance(data, Mapping):
            return ["json_schema: output is not a JSON object"]
        found: list[str] = []
        for field in schema.get("required", ()):
            if field not in data:
                found.append(f"json_schema: required property missing: {field!r}")
        properties = schema.get("properties", {})
        if not isinstance(properties, Mapping):
            return found  # named as a gap by unimplemented_schema_parts
        for field, spec in properties.items():
            declared = spec.get("type", "") if isinstance(spec, Mapping) else ""
            expected = _JSON_TYPES.get(declared) if isinstance(declared, str) else None
            if field in data and expected is not None:
                value = data[field]
                ok = isinstance(value, expected)
                if declared in ("number", "integer") and (
                    isinstance(value, bool)
                    or (isinstance(value, float) and not math.isfinite(value))
                ):
                    # true is not a number, and neither is NaN or an
                    # infinity (json.loads reads all three from a string).
                    ok = False
                if not ok:
                    found.append(
                        f"json_schema: property {field!r} is not of type "
                        f"{spec['type']!r}"
                    )
        return found
