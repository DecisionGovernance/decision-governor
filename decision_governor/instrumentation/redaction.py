"""Cost redaction for exported records.

`export(..., redact_costs=True)` writes records with no cost values and
nothing a cost can be worked out from. Redaction is done on a copy at
export time. The log is never changed.

It works by allowlist. In a redacted record, a field of a risk block is
kept only if its name is on the short list below AND its value has the
plain shape that name is expected to hold. Everything else is dropped,
which covers the fields the library writes today (error_cost, cost_scale,
cvar_allow, gate_cvar, the gate block, ...) and every field a custom
policy adds under a name nobody has reviewed. To keep a new field in
redacted exports, add it here with a test.

Kept, because the floor check in verify needs them or because they are
not costs: cost NAMES (values become null), scores, confidences,
assessments, per-check decisions, the verdict, decided_by, and the policy
parameters that are not prices (alpha, thresholds, mitigation and
friction fractions).

What redaction cannot do: a score beside a verdict still bounds a cost.
Someone who knows a check scored 0.001 and was allowed, and another
scored 0.002 and was not, has learned roughly where the threshold sits.
"""
from __future__ import annotations

import copy
import math
import re
from collections.abc import Mapping
from typing import Any

REDACTED_TEXT = "[redacted: this text held a cost value]"

_DECISIONS = ("allow", "scale", "abstain")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _is_str_map(value: Any) -> bool:
    return isinstance(value, Mapping) and all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    )


def _is_low_confidence_list(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(item, Mapping)
        and set(item) == {"check", "confidence", "min_confidence"}
        and isinstance(item["check"], str)
        and _is_number(item["confidence"])
        and _is_number(item["min_confidence"])
        for item in value
    )


# name -> the shape a value must have to be kept. `costs` is handled
# separately: its names are kept and its values nulled.
SAFE_RISK_FIELDS: dict[str, Any] = {
    "policy": lambda v: isinstance(v, str),
    "decided_by": lambda v: isinstance(v, str),
    "enumeration": lambda v: isinstance(v, str),
    "default_cost": lambda v: v is None or isinstance(v, str),  # a cost NAME
    "cost_map": _is_str_map,                                    # check -> cost NAME
    "allow_barred_by_ceiling": _is_str_list,
    "alpha": _is_number,
    "scale_at": _is_number,
    "abstain_at": _is_number,
    "scale_mitigation": _is_number,
    "scale_friction": _is_number,
    "ceiling_fraction": _is_number,
    "top_k": _is_number,
    # Amendment 4. Neither is a cost: the floor check in verify needs both.
    "min_confidence": _is_number,
    "low_confidence": _is_low_confidence_list,
}
SAFE_CHECK_RISK_FIELDS: dict[str, Any] = {
    "p_raw": _is_number,
    "p_effective": _is_number,
    "adjustment_factor": _is_number,
    "alpha": _is_number,
    "verdict": lambda v: v in _DECISIONS,
    "allow_barred_by_ceiling": lambda v: isinstance(v, bool),
}
# Numbers in a dropped block that are not prices: probabilities, the tail
# level, a count. They are dropped with the block, and are not treated as
# sensitive when text is searched (or "3 checks" would redact every line
# that mentions a 3).
_NOT_A_PRICE = frozenset({*SAFE_CHECK_RISK_FIELDS, *SAFE_RISK_FIELDS, "checks", "exact"})

# A number in text, whatever characters touch it: "USD6543.5", "6543.5USD"
# and "cost_6543.5" all print 6543.5. Until the third review a letter,
# digit or underscore on either side hid the number. The only things a
# match may not do are start or stop inside a longer run of digits, or
# start in the decimals of another number ("16543.5", "6543.51" and the
# ".5" of "3.5" are different numbers). Finding too much is the safe side:
# a line that only looks like it prints a cost is redacted too.
_NUMBER = re.compile(
    r"(?<!\d)(?<!\d[.,])-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?!\d)"
    r"(?P<exponent>[eE][-+]?\d+(?!\d))?"
)


# The same number written with a decimal comma: "6543,5", and with a full
# stop or a space between the thousands, "6.543,5" and "6 543,5". Whether
# "6,543" means 6543 or 6.543 cannot be told from the text, so both readings
# are taken: finding too much is the safe side.
_DECIMAL_COMMA = re.compile(
    r"(?<!\d)(?<!\d[.,])-?(?:\d{1,3}(?:[. \u00a0\u202f]\d{3})+|\d+),\d+(?!\d)"
)


def _tokens(text: str) -> list[str]:
    """Every way a number in `text` can be read: as written, without its
    exponent ("6543.5e0USD" prints 6543.5 either way), and with a comma as
    the decimal mark."""
    found = []
    for match in _NUMBER.finditer(text):
        token = match.group().replace(",", "")
        found.append(token)
        if match.group("exponent"):
            found.append(token[: -len(match.group("exponent"))])
    for match in _DECIMAL_COMMA.finditer(text):
        whole, _, decimals = match.group().rpartition(",")
        for mark in (".", " ", "\u00a0", "\u202f"):
            whole = whole.replace(mark, "")
        found.append(f"{whole}.{decimals}")
    return found


def _numeric_leaves(node: Any, key: str = "") -> list[float]:
    if isinstance(node, Mapping):
        return [n for k, v in node.items() for n in _numeric_leaves(v, str(k))]
    if isinstance(node, (list, tuple)):
        return [n for item in node for n in _numeric_leaves(item, key)]
    if _is_number(node) and key not in _NOT_A_PRICE and math.isfinite(node):
        return [float(node)]
    return []


def _text_numbers(text: str) -> list[float]:
    """Numbers written inside a string that was dropped, e.g. a custom
    field holding "7777.25 per error"."""
    found = []
    for token in _tokens(text):
        try:
            found.append(float(token))
        except ValueError:
            continue
    return found


def _string_leaves(node: Any) -> list[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, Mapping):
        return [s for value in node.values() for s in _string_leaves(value)]
    if isinstance(node, (list, tuple)):
        return [s for item in node for s in _string_leaves(item)]
    return []


def _same(token: str, value: float, sensitive: float) -> bool:
    """Is the number written as `token` a rendering of `sensitive`?

    Exact, or rounded or cut to the decimals the text shows. A whole
    number matches a fractional price only when the price has two or more
    digits before the point: "7777" gives 7777.25 away, while a bare "3"
    is in too many ordinary sentences to stand for 3.125.
    """
    # Signs are ignored: in "tier-7777.25" the hyphen is not a minus.
    value, sensitive = abs(value), abs(sensitive)
    if value == sensitive:
        return True
    if "e" in token.lower():
        return math.isclose(value, sensitive, rel_tol=1e-9)
    decimals = len(token.partition(".")[2])
    if decimals == 0 and abs(sensitive) < 10:
        return False
    scale = 10 ** decimals
    return value in (
        round(sensitive, decimals),
        math.floor(sensitive * scale) / scale,
        math.ceil(sensitive * scale) / scale,
    )


def mentions_cost(text: str, sensitive: set[float]) -> bool:
    """Does `text` print one of the sensitive numbers?"""
    if not sensitive:
        return False
    for token in _tokens(text):
        try:
            value = float(token)
        except (ValueError, OverflowError):
            continue
        if any(_same(token, value, s) for s in sensitive):
            return True
    return False


def _scrub(node: Any, sensitive: set[float]) -> Any:
    """Strings that print a sensitive number become REDACTED_TEXT; numbers
    equal to one become null. Structure and everything else is kept."""
    if isinstance(node, str):
        return REDACTED_TEXT if mentions_cost(node, sensitive) else node
    if isinstance(node, Mapping):
        return {key: _scrub(value, sensitive) for key, value in node.items()}
    if isinstance(node, list):
        return [_scrub(item, sensitive) for item in node]
    if _is_number(node) and float(node) in sensitive:
        return None
    return node


def _split(block: Any, safe: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(kept, dropped) fields of one risk block."""
    kept: dict[str, Any] = {}
    dropped: dict[str, Any] = {}
    if not isinstance(block, Mapping):
        return kept, ({"": block} if block is not None else dropped)
    for key, value in block.items():
        check = safe.get(key)
        if check is not None and check(value):
            kept[key] = value
        else:
            dropped[key] = value
    return kept, dropped


def redact_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """A deep copy of `record` with every cost value, and everything a
    cost can be worked out from, removed. Works on every schema version
    alike; the result still validates against its schema."""
    out: dict[str, Any] = copy.deepcopy(dict(record))
    sensitive: set[float] = set()
    dropped_all: list[Any] = []

    risk = out.get("risk")
    costs = risk.get("costs") if isinstance(risk, Mapping) else None
    kept, dropped = _split(risk, SAFE_RISK_FIELDS)
    dropped.pop("costs", None)
    if isinstance(costs, Mapping):
        sensitive.update(_numeric_leaves(list(costs.values())))
        kept["costs"] = {str(name): None for name in costs}
    elif costs is not None:
        dropped["costs"] = costs
    dropped_all.append(dropped)
    out["risk"] = kept

    for check in out.get("checks") or []:
        if not isinstance(check, dict) or "risk" not in check:
            continue
        kept_check, dropped_check = _split(check["risk"], SAFE_CHECK_RISK_FIELDS)
        dropped_all.append(dropped_check)
        check["risk"] = kept_check

    for dropped in dropped_all:
        sensitive.update(_numeric_leaves(dropped))
        for text in _string_leaves(dropped):
            sensitive.update(_text_numbers(text))
    if out.get("aggregate_reason") is not None:
        # The engine's aggregate reason is a sentence about two prices.
        if isinstance(out["aggregate_reason"], str):
            sensitive.update(_text_numbers(out["aggregate_reason"]))
        out["aggregate_reason"] = None
    sensitive.discard(0.0)  # a zero is in every other sentence and prices nothing

    # A kept string must not carry a price either (a cost name is a name).
    for block in (out["risk"], *(c.get("risk", {}) for c in out.get("checks") or []
                                 if isinstance(c, dict))):
        for key in [k for k, v in block.items()
                    if any(mentions_cost(s, sensitive) for s in _string_leaves(v))]:
            del block[key]

    for check in out.get("checks") or []:
        if isinstance(check, dict) and isinstance(check.get("evidence"), list):
            check["evidence"] = [_scrub(line, sensitive) for line in check["evidence"]]
    if isinstance(out.get("scale_path"), str):
        out["scale_path"] = _scrub(out["scale_path"], sensitive)
    outcome = out.get("execution_outcome")
    if isinstance(outcome, dict) and "detail" in outcome:
        outcome["detail"] = _scrub(outcome["detail"], sensitive)
    return out


def cost_leftovers(record: Mapping[str, Any]) -> list[str]:
    """Where a record that should be redacted still holds a cost, or a
    field a redacted export never contains. Empty for a redacted record."""
    found: list[str] = []
    risk = record.get("risk")
    if isinstance(risk, Mapping):
        costs = risk.get("costs")
        if isinstance(costs, Mapping) and any(value is not None for value in costs.values()):
            found.append("risk.costs")
        _, dropped = _split(risk, SAFE_RISK_FIELDS)
        dropped.pop("costs", None)
        found.extend(f"risk.{key}" for key in dropped)
    for check in record.get("checks") or []:
        if isinstance(check, Mapping) and "risk" in check:
            _, dropped = _split(check["risk"], SAFE_CHECK_RISK_FIELDS)
            found.extend(f"checks[].risk.{key}" for key in dropped)
    if record.get("aggregate_reason") is not None:
        found.append("aggregate_reason")
    return list(dict.fromkeys(found))
