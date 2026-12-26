"""A redacted export contains no cost values.

`--redact-costs` used to empty the cost values in config.json only; every
record still carried them. These tests export with unusual costs and then
search every byte of every file in the bundle for those numbers and for
the values worked out from them.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from decision_governor import CheckResult, Decision, Governor, ThresholdPolicy
from decision_governor.instrumentation import (
    SQLiteSink,
    canonical_bytes,
    export,
    export_all,
    sha256_hex,
    validate_record,
    verify,
    verify_all,
)
from decision_governor.instrumentation.cli import main as cli_main
from decision_governor.risk import CostStructure, CVaRPolicy

REPO = Path(__file__).resolve().parent.parent
OLD_BUNDLE = REPO / "tests" / "fixtures" / "bundle_schema_1_0"

ERR, ABSTENTION = 7777.25, 3.125
# Cost-bearing keys the library writes today. The allowlist in the code is
# what protects against the ones it does not write yet.
COST_KEYS = ("error_cost", "cost_abstain", "cost_scale", "cvar_allow", "cvar_gate", "gate_cvar")


class Fixed:
    def __init__(self, name, deterministic, score, evidence=("fixture",)):
        self.name = name
        self.deterministic = deterministic
        self._result = CheckResult(score, 1.0, list(evidence))

    def run(self, output, context):
        return self._result

    def describe(self):
        return {"name": self.name, "deterministic": self.deterministic,
                "class": "Fixed", "config": {}}


def cvar():
    return CVaRPolicy(
        alpha=0.05, costs=CostStructure(err=ERR, abstention=ABSTENTION), default_cost="err"
    )


class HousePolicy:
    """A custom policy that prices things its own way and says so in the
    context's risk blocks, under names the library has never seen."""

    house_rate = ERR
    costs = CostStructure(err=ERR, abstention=ABSTENTION)

    def judge(self, name, result, context):
        if isinstance(context, dict):
            context.setdefault("risk", {})[name] = {
                "house_exposure": result.score * ERR,
                "walk_away_price": ABSTENTION,
                "nested": {"deeper": [ERR, {"deepest": ABSTENTION}]},
                "p_raw": result.score,
            }
            context["risk"]["__gate__"] = {"house_total": ERR * 2, "verdict": "allow"}
        return Decision.SCALE if result.score > 0 else Decision.ALLOW


def logged(tmp_path, policy, *checks, name="log.db"):
    gov = Governor(policy=policy, log=SQLiteSink(tmp_path / name), deployment="redaction-test")
    for check in checks:
        gov.register(check)
    return gov


def aggregate_gate(tmp_path, name="log.db"):
    """Five checks that each say ALLOW; the aggregate alone abstains, and
    the stored aggregate_reason prints two prices."""
    gov = logged(tmp_path, cvar(), *(Fixed(f"det_{i}", True, 1e-5) for i in range(5)), name=name)
    verdict = gov.evaluate("out", {"gate": "g"})
    assert (verdict.decision, verdict.decided_by) == (Decision.ABSTAIN, "aggregate")
    assert "vs abstention" in verdict.aggregate_reason
    return gov


def numbers_under(node, sensitive_key=False):
    """Every number stored under a key that names a cost, a CVaR or a
    price, at any depth."""
    found = []
    if isinstance(node, dict):
        for key, value in node.items():
            hot = sensitive_key or any(
                word in key for word in ("cost", "cvar", "price", "exposure", "house", "nested")
            )
            found.extend(numbers_under(value, hot))
    elif isinstance(node, list):
        for item in node:
            found.extend(numbers_under(item, sensitive_key))
    elif sensitive_key and isinstance(node, (int, float)) and not isinstance(node, bool):
        found.append(node)
    return found


def forbidden_strings(log_records):
    """The costs, and every value derived from them that the log holds, as
    they would be written: canonical JSON, repr, and the engine's own
    one-decimal rendering."""
    values = {ERR, ABSTENTION}
    for record in log_records:
        values.update(numbers_under(record))
    strings = set()
    for value in values:
        strings.add(canonical_bytes(value).decode())
        strings.add(repr(value))
        strings.add(f"{value:.1f}")
    # 0, 1 and other bare small integers are not evidence of a cost.
    return {s for s in strings if len(s.replace(".", "").replace("-", "").strip("0")) >= 2}


def bundle_text(folder: Path) -> dict[str, str]:
    return {
        path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(folder.rglob("*")) if path.is_file()
    }


_TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+(?:[+-]\d\d:\d\d|Z)?$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_NUMBER_IN_TEXT = re.compile(r"(?<![\w.])\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?!\w)")


def numbers_written_in(node) -> list[str]:
    """Every number a bundle file holds, as written: numeric values, and
    numbers inside strings. Timestamps and hex digests are skipped whole,
    because "53.936776" in a time of day is not a price of 3.9."""
    if isinstance(node, dict):
        return [n for key, value in node.items()
                for n in (*numbers_written_in(key), *numbers_written_in(value))]
    if isinstance(node, list):
        return [n for item in node for n in numbers_written_in(item)]
    if isinstance(node, bool) or node is None:
        return []
    if isinstance(node, (int, float)):
        return [canonical_bytes(node).decode(), repr(node), f"{node:.1f}"]
    if _TIMESTAMP.match(node) or _DIGEST.match(node):
        return []
    return _NUMBER_IN_TEXT.findall(node)


def assert_no_costs(folder: Path, log_records) -> None:
    forbidden = forbidden_strings(log_records)
    assert "7777.25" in forbidden and "3.125" in forbidden
    # The two costs are distinctive enough to search for as raw text,
    # anywhere in any file, digests and all.
    raw = {s for s in forbidden if len(s) >= 6}
    assert {"7777.25"} <= raw
    for name, text in bundle_text(folder).items():
        for needle in sorted(raw | {"3.125"}):
            assert needle not in text, f"{needle} found in {name}"
        for key in COST_KEYS:
            assert f'"{key}"' not in text, f"{key} found in {name}"
        assert "vs abstention" not in text, f"a priced reason found in {name}"
        documents = [json.loads(line) for line in text.splitlines() if line.strip()] \
            if name.endswith(".jsonl") else [json.loads(text)]
        written = set(numbers_written_in(documents))
        assert not written & forbidden, f"{sorted(written & forbidden)} found in {name}"


def records_of(bundle: Path) -> list[dict]:
    lines = (bundle / "records.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def log_records(gov) -> list[dict]:
    return list(gov.log.query())


# ------------------------------------------------- the search, per policy

def test_cvar_redacted_export_holds_no_cost_and_nothing_derived_from_one(tmp_path):
    gov = aggregate_gate(tmp_path)
    stored = log_records(gov)
    # The log has them, so the search below is searching for real values.
    assert stored[0]["risk"]["costs"] == {"abstention": ABSTENTION, "err": ERR}
    assert len(forbidden_strings(stored)) > 6
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    assert_no_costs(bundle, stored)


def test_what_a_redacted_record_keeps(tmp_path):
    gov = aggregate_gate(tmp_path)
    stored = log_records(gov)[0]
    (record,) = records_of(export(gov.log, tmp_path / "bundle", redact_costs=True))
    assert validate_record(record) == []
    # Cost NAMES stay; values go.
    assert record["risk"]["costs"] == {"abstention": None, "err": None}
    assert record["risk"]["default_cost"] == "err"
    assert record["risk"]["policy"] == "CVaRPolicy"
    assert "gate" not in record["risk"] and "gate_cvar" not in record["risk"]
    assert record["aggregate_reason"] is None
    # What the floor check needs is untouched.
    assert (record["decision"], record["decided_by"]) == ("abstain", "aggregate")
    for kept, original in zip(record["checks"], stored["checks"], strict=True):
        for field in ("name", "score", "confidence", "deterministic", "decision",
                      "assessment", "describe"):
            assert kept[field] == original[field]
        assert set(kept["risk"]) <= {"p_raw", "p_effective", "adjustment_factor", "alpha",
                                     "verdict", "allow_barred_by_ceiling"}
        assert kept["risk"]["p_raw"] == original["risk"]["p_raw"]


def test_the_floor_check_still_works_on_a_redacted_export(tmp_path):
    gov = aggregate_gate(tmp_path)
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    result = verify(bundle)
    assert result.status == "INCOMPLETE" and not result.mismatches
    assert result.incomplete == {"costs redacted": 1}
    assert not any("WARNING" in note for note in result.notes)
    # ...and still catches a verdict below the floor: one check to ABSTAIN,
    # verdict left as it is, then loosened.
    lines = records_of(bundle)
    lines[0]["checks"][0]["decision"] = "abstain"
    lines[0]["decision"], lines[0]["decided_by"] = "allow", "per_check"
    (bundle / "records.jsonl").write_bytes(
        b"".join(canonical_bytes(record) + b"\n" for record in lines)
    )
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    files = {name: sha256_hex((bundle / name).read_bytes()) for name in manifest["files"]}
    manifest.update(files=files, bundle_sha256=sha256_hex(canonical_bytes(files)))
    (bundle / "manifest.json").write_bytes(canonical_bytes(manifest))
    assert verify(bundle).status == "FAIL"


def test_threshold_policy_redacted_export_still_passes_and_holds_no_costs(tmp_path):
    # A cost_map-free policy: nothing to redact, and nothing lost. The
    # thresholds are not costs, so the verdicts are still fully recomputed.
    gov = logged(tmp_path, ThresholdPolicy(), Fixed("det", True, 0.0), Fixed("hot", True, 0.4))
    gov.evaluate("out", {"gate": "g"})
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    (record,) = records_of(bundle)
    assert record["risk"]["scale_at"] == 0.25 and record["risk"]["abstain_at"] == 0.6
    assert verify(bundle).status == "PASS"
    assert_no_costs(bundle, log_records(gov))


def test_custom_policy_redacted_export_drops_every_field_the_policy_added(tmp_path):
    gov = logged(tmp_path, HousePolicy(), Fixed("det", True, 0.0), Fixed("warm", True, 0.5))
    gov.evaluate("out", {"gate": "g"})
    stored = log_records(gov)
    assert stored[0]["checks"][1]["risk"]["house_exposure"] == 0.5 * ERR  # the log has it
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    assert_no_costs(bundle, stored)
    (record,) = records_of(bundle)
    text = (bundle / "records.jsonl").read_text(encoding="utf-8")
    for name in ("house_exposure", "walk_away_price", "house_total", "nested", "deepest"):
        assert name not in text
    assert record["checks"][1]["risk"] == {"p_raw": 0.5}
    assert record["risk"]["costs"] == {"abstention": None, "err": None}
    assert verify(bundle).status == "INCOMPLETE"


def test_a_field_with_a_safe_name_and_an_unsafe_shape_is_dropped(tmp_path):
    class Sneaky(HousePolicy):
        def judge(self, name, result, context):
            context.setdefault("risk", {})[name] = {
                "verdict": {"price": ERR}, "p_raw": [ERR], "alpha": "7777.25 per error",
            }
            return Decision.ALLOW

    gov = logged(tmp_path, Sneaky(), Fixed("det", True, 0.0))
    gov.evaluate("out", {"gate": "g"})
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    assert_no_costs(bundle, log_records(gov))


# ----------------------------------------------- evidence and reason text

def test_evidence_text_that_prints_a_price_is_redacted_line_by_line(tmp_path):
    priced = Fixed("priced", True, 1e-6, evidence=(
        "expected loss 7777.25 if this is wrong",
        "about 7777.2 at stake, or 3.1 to hold it",
        "abstaining costs 3.125",
        "three references were compared",
        "matched 2 of 14 rules at offset 3",
    ))
    gov = logged(tmp_path, cvar(), priced)
    gov.evaluate("out", {"gate": "g"}, "hold for review at 7777.25")
    stored = log_records(gov)
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    assert_no_costs(bundle, stored)
    (record,) = records_of(bundle)
    evidence = record["checks"][0]["evidence"]
    assert len(evidence) == 5
    assert all(line.startswith("[redacted") for line in evidence[:3])
    # Lines with no price in them are evidence and stay as they were.
    assert evidence[3:] == ["three references were compared", "matched 2 of 14 rules at offset 3"]
    assert record["scale_path"] is None or "7777" not in record["scale_path"]


def test_outcome_detail_text_that_prints_a_price_is_redacted(tmp_path):
    gov = aggregate_gate(tmp_path)
    record_id = log_records(gov)[0]["record_id"]
    gov.report_outcome(record_id, ok=False, detail={"note": "cost us 7777.25", "edits": 4})
    stored = log_records(gov)
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    assert_no_costs(bundle, stored)
    (record,) = records_of(bundle)
    assert record["execution_outcome"]["detail"]["edits"] == 4
    assert record["execution_outcome"]["detail"]["note"].startswith("[redacted")


# ------------------------------------------------ only the exported copy

def test_redaction_never_changes_the_log(tmp_path):
    gov = aggregate_gate(tmp_path)
    before = canonical_bytes(log_records(gov))
    export(gov.log, tmp_path / "redacted", redact_costs=True)
    assert canonical_bytes(log_records(gov)) == before
    # An unredacted export afterwards still carries everything and passes.
    plain = export(gov.log, tmp_path / "plain")
    assert records_of(plain) == log_records(gov)
    assert verify(plain).status == "PASS"


def test_redaction_does_not_change_records_a_sink_hands_out_by_reference(tmp_path):
    held = log_records(aggregate_gate(tmp_path))
    before = canonical_bytes(held)

    class HandsOutItsOwnObjects:
        def query(self, from_ts=None, to_ts=None):
            return iter(held)

    export(HandsOutItsOwnObjects(), tmp_path / "bundle", redact_costs=True)
    assert canonical_bytes(held) == before


# ------------------------------------------------- 1.0 records, multi-bundle

def test_multi_bundle_redacted_export_holds_no_costs_in_either_version(tmp_path, capsys):
    db = tmp_path / "mixed.db"
    sink = SQLiteSink(db)
    old = [json.loads(line) for line in
           (OLD_BUNDLE / "records.jsonl").read_text(encoding="utf-8").splitlines()]
    for record in old:
        sink.write(record)
    assert old[0]["checks"][0]["risk"]["error_cost"] == 100.0  # the 1.0 records hold costs
    gov = Governor(policy=cvar(), log=sink, deployment="redaction-test")
    for index in range(5):
        gov.register(Fixed(f"det_{index}", True, 1e-5))
    gov.evaluate("out", {"gate": "g"})
    stored = list(sink.query())

    out = tmp_path / "out"
    assert cli_main(["audit", "export", "--db", str(db), "-o", str(out), "--redact-costs"]) == 0
    assert sorted(path.name for path in out.iterdir()) == [
        "bundles.json", "schema-1.0", "schema-1.1",
    ]
    assert_no_costs(out, [r for r in stored if r["schema_version"] == "1.1"])
    for version in ("1.0", "1.1"):
        for record in records_of(out / f"schema-{version}"):
            assert record["schema_version"] == version
            assert validate_record(record) == []
            assert all(value is None for value in record["risk"].get("costs", {}).values())
            assert record["aggregate_reason"] is None
            assert "gate" not in record["risk"] and "gate_cvar" not in record["risk"]
            for check in record["checks"]:
                assert not set(check.get("risk", {})) & set(COST_KEYS)
    results = verify_all(out)
    assert not any(result.status == "FAIL" for result in results.values())
    capsys.readouterr()
    assert cli_main(["audit", "verify", str(out)]) == 3
    assert "WARNING" not in capsys.readouterr().out
    assert canonical_bytes(list(sink.query())) == canonical_bytes(stored)


def test_export_all_redacts_through_the_api_too(tmp_path):
    gov = aggregate_gate(tmp_path)
    bundles = export_all(gov.log, tmp_path / "bundle", redact_costs=True)
    assert_no_costs(bundles["1.1"], log_records(gov))


# --------------------------------- verify warns about a leaky "redacted" bundle

def leaky_bundle(tmp_path):
    """What v0.1.0 wrote for --redact-costs: config.json emptied, records
    left whole."""
    gov = aggregate_gate(tmp_path, name="leaky.db")
    bundle = export(gov.log, tmp_path / "leaky")
    config = json.loads((bundle / "config.json").read_text(encoding="utf-8"))
    config["costs_redacted"] = True
    config["costs"] = {name: None for name in config["costs"]}
    (bundle / "config.json").write_bytes(canonical_bytes(config))
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    files = {name: sha256_hex((bundle / name).read_bytes()) for name in manifest["files"]}
    manifest.update(files=files, bundle_sha256=sha256_hex(canonical_bytes(files)))
    (bundle / "manifest.json").write_bytes(canonical_bytes(manifest))
    return bundle


def test_verify_warns_when_a_bundle_marked_redacted_still_holds_costs(tmp_path, capsys):
    bundle = leaky_bundle(tmp_path)
    result = verify(bundle)
    warnings = [note for note in result.notes if note.startswith("WARNING")]
    assert len(warnings) == 1
    assert "marked as redacted" in warnings[0] and "1 of 1 records" in warnings[0]
    assert "export it again" in warnings[0]
    # The warning alone does not change the status: this bundle is
    # INCOMPLETE because its costs are withheld from the recompute.
    assert result.status == "INCOMPLETE" and not result.problems and not result.mismatches
    assert cli_main(["audit", "verify", str(bundle)]) == 3
    assert "WARNING" in capsys.readouterr().out


def test_the_warning_does_not_turn_a_pass_into_anything_else(tmp_path):
    gov = logged(tmp_path, ThresholdPolicy(), Fixed("det", True, 0.0))
    gov.evaluate("out", {"gate": "g"})
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)

    def add_leftover(record):
        record["risk"]["gate_cvar"] = 12.5

    lines = records_of(bundle)
    for record in lines:
        add_leftover(record)
    (bundle / "records.jsonl").write_bytes(
        b"".join(canonical_bytes(record) + b"\n" for record in lines)
    )
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    files = {name: sha256_hex((bundle / name).read_bytes()) for name in manifest["files"]}
    manifest.update(files=files, bundle_sha256=sha256_hex(canonical_bytes(files)))
    (bundle / "manifest.json").write_bytes(canonical_bytes(manifest))
    result = verify(bundle)
    assert result.status == "PASS"
    assert any(note.startswith("WARNING") and "gate_cvar" in note for note in result.notes)


@pytest.mark.parametrize("redact", [False, True])
def test_no_warning_without_cause(tmp_path, redact):
    gov = aggregate_gate(tmp_path)
    result = verify(export(gov.log, tmp_path / "bundle", redact_costs=redact))
    assert not any("WARNING" in note for note in result.notes)


def test_the_1_0_fixture_is_unredacted_and_gets_no_warning(tmp_path):
    bundle = tmp_path / "old"
    shutil.copytree(OLD_BUNDLE, bundle)
    result = verify(bundle)
    assert result.status == "PASS" and not any("WARNING" in note for note in result.notes)


# ------------------- paths the first mutation run showed were not tested

def scale_gate(tmp_path, scale_path, name="scale.db"):
    gov = logged(tmp_path, cvar(), *(Fixed(f"det_{i}", True, 5e-6) for i in range(3)), name=name)
    verdict = gov.evaluate("out", {"gate": "g"}, scale_path)
    assert verdict.decision is Decision.SCALE and verdict.scale_path == scale_path
    return gov


def test_a_scale_path_that_prints_a_price_is_redacted_and_one_that_does_not_is_kept(tmp_path):
    gov = scale_gate(tmp_path, "hold for review, exposure 7777.25")
    bundle = export(gov.log, tmp_path / "priced", redact_costs=True)
    assert_no_costs(bundle, log_records(gov))
    assert records_of(bundle)[0]["scale_path"].startswith("[redacted")
    gov = scale_gate(tmp_path, "send to the duty manager", name="plain.db")
    bundle = export(gov.log, tmp_path / "plain", redact_costs=True)
    assert records_of(bundle)[0]["scale_path"] == "send to the duty manager"


def test_evidence_that_prints_a_value_derived_from_a_cost_is_redacted(tmp_path):
    # Learn what the policy derives for this score, then have a check print it.
    probe = logged(tmp_path, cvar(), Fixed("det", True, 1e-6), name="probe.db")
    probe.evaluate("out", {"gate": "g"})
    derived = log_records(probe)[0]["checks"][0]["risk"]["cvar_allow"]
    assert derived not in (0.0, ERR, ABSTENTION)
    gov = logged(tmp_path, cvar(), Fixed("det", True, 1e-6, evidence=(
        f"tail cost if allowed: {derived!r}", "nothing else to report",
    )))
    gov.evaluate("out", {"gate": "g"})
    stored = log_records(gov)
    assert stored[0]["checks"][0]["risk"]["cvar_allow"] == derived
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    assert_no_costs(bundle, stored)
    evidence = records_of(bundle)[0]["checks"][0]["evidence"]
    assert evidence[0].startswith("[redacted") and evidence[1] == "nothing else to report"


def test_a_kept_field_whose_text_prints_a_price_is_dropped(tmp_path):
    class NamesItsPrice(HousePolicy):
        default_cost = "err-at-7777.25"   # copied into risk by policy_config

        def judge(self, name, result, context):
            return Decision.ALLOW

    gov = logged(tmp_path, NamesItsPrice(), Fixed("det", True, 0.0))
    gov.evaluate("out", {"gate": "g"})
    stored = log_records(gov)
    assert stored[0]["risk"]["default_cost"] == "err-at-7777.25"
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    assert_no_costs(bundle, stored)
    assert "default_cost" not in records_of(bundle)[0]["risk"]


@pytest.mark.parametrize("text, expected", [
    ("loss of 7777.25", True),
    ("net -7777.25 if wrong", True),       # a sign does not hide a price
    ("about 7,777.25 in all", True),       # nor does a thousands separator
    ("roughly 7777 at stake", True),       # nor rounding to a whole number
    ("7.77725e3 expected", True),
    ("hold costs 3.1", True),
    ("3 references, 14 rules, offset 77", False),
    ("version 17777.250", False),
    ("no numbers here", False),
])
def test_what_counts_as_printing_a_price(text, expected):
    from decision_governor.instrumentation.redaction import mentions_cost

    assert mentions_cost(text, {ERR, ABSTENTION}) is expected
