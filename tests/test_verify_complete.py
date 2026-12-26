"""Audit verify must not say PASS for what it did not check.

Three outcomes: PASS (every verdict fully recomputed), INCOMPLETE (nothing
wrong was found, but at least one verdict was not fully recomputed, or
there was nothing to verify) and FAIL. Export does not leave stale files
beside new ones, and a multi-bundle export is listed in one index.

The hashes in a bundle are not signatures. `reseal` below is what anyone
holding a bundle can do, so every tampering test here re-seals.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from decision_governor import Assessment, CheckResult, Decision, Governor, ThresholdPolicy
from decision_governor.instrumentation import (
    ExportRefused,
    SQLiteSink,
    canonical_bytes,
    export,
    export_all,
    sha256_hex,
    verify,
    verify_all,
)
from decision_governor.instrumentation import audit as audit_module
from decision_governor.instrumentation.cli import main as cli_main
from decision_governor.risk import CostStructure, CVaRPolicy

REPO = Path(__file__).resolve().parent.parent
OLD_BUNDLE = REPO / "tests" / "fixtures" / "bundle_schema_1_0"
INDEX = "bundles.json"


class Fixed:
    def __init__(self, name, deterministic, score, confidence=1.0,
                 assessment=Assessment.ASSESSED):
        self.name = name
        self.deterministic = deterministic
        self._result = CheckResult(score, confidence, ["fixture"], assessment)

    def run(self, output, context):
        return self._result

    def describe(self):
        return {"name": self.name, "deterministic": self.deterministic,
                "class": "Fixed", "config": {}}


class HousePolicy:
    """A policy class the verifier has never heard of."""

    def judge(self, name, result, context):
        if result.score >= 0.5:
            return Decision.ABSTAIN
        return Decision.ALLOW


def cvar():
    return CVaRPolicy(
        alpha=0.05, costs=CostStructure(err=100.0, abstention=3.0), default_cost="err"
    )


def logged(tmp_path, policy, *checks, name="log.db"):
    gov = Governor(policy=policy, log=SQLiteSink(tmp_path / name), deployment="verify-test")
    for check in checks:
        gov.register(check)
    return gov


def reseal(bundle: Path) -> None:
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    files = {name: sha256_hex((bundle / name).read_bytes()) for name in manifest["files"]}
    manifest["files"] = files
    manifest["bundle_sha256"] = sha256_hex(canonical_bytes(files))
    lines = (bundle / "records.jsonl").read_text(encoding="utf-8").splitlines()
    manifest["record_count"] = len([line for line in lines if line.strip()])
    (bundle / "manifest.json").write_bytes(canonical_bytes(manifest))


def edit_records(bundle: Path, edit) -> None:
    lines = (bundle / "records.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines if line.strip()]
    for record in records:
        edit(record)
    (bundle / "records.jsonl").write_bytes(
        b"".join(canonical_bytes(record) + b"\n" for record in records)
    )
    reseal(bundle)


def set_verdict(decision, decided_by=None):
    def edit(record):
        record["decision"] = decision
        if decided_by is not None:
            record["decided_by"] = decided_by
            record["risk"]["decided_by"] = decided_by
    return edit


def snapshot(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*")) if path.is_file()
    }


# One deterministic check that itself says ABSTAIN under the CVaR policy.
def check_abstains(tmp_path, **kw):
    gov = logged(tmp_path, cvar(), Fixed("det_hot", True, 0.02), **kw)
    verdict = gov.evaluate("out", {"gate": "g"})
    assert verdict.decision is Decision.ABSTAIN
    assert verdict.records[0].decision is Decision.ABSTAIN
    return gov


# Three deterministic checks that each say ALLOW; only the aggregate abstains.
def aggregate_abstains(tmp_path, **kw):
    gov = logged(tmp_path, cvar(), *(Fixed(f"det_{i}", True, 0.001) for i in range(3)), **kw)
    verdict = gov.evaluate("out", {"gate": "g"})
    assert verdict.decision is Decision.ABSTAIN and verdict.decided_by == "aggregate"
    assert all(record.decision is Decision.ALLOW for record in verdict.records)
    return gov


# ------------------------------------------------ the three outcomes

def test_a_fully_recomputed_bundle_is_pass_and_says_what_the_hashes_are(tmp_path):
    gov = logged(tmp_path, cvar(), Fixed("det_a", True, 0.001), Fixed("learned", False, 0.0))
    gov.evaluate("out", {"gate": "g"})
    result = verify(export(gov.log, tmp_path / "bundle"))
    assert result.status == "PASS" and result.passed and not result.incomplete
    assert result.report.splitlines()[-1] == "PASS"
    assert "not signatures" in result.report
    # Kept: model-backed results are re-verified from stored scores.
    assert any("model-backed" in note and "models are not" in note for note in result.notes)


def test_a_redacted_bundle_is_incomplete_never_pass(tmp_path, capsys):
    gov = check_abstains(tmp_path)
    aggregate_abstains(tmp_path)  # same log file: two records
    bundle = export(gov.log, tmp_path / "redacted", redact_costs=True)
    result = verify(bundle)
    assert result.status == "INCOMPLETE" and not result.passed
    assert not result.problems and not result.mismatches
    assert result.recomputed == 0
    assert sum(result.incomplete.values()) == 2
    assert any("costs redacted" in reason for reason in result.incomplete)
    last = result.report.splitlines()[-1]
    assert last.startswith("INCOMPLETE") and "2 of 2" in last and "costs redacted" in last
    assert "PASS" not in result.report
    assert "composition verified" not in result.report
    assert cli_main(["audit", "verify", str(bundle)]) == 3
    assert "PASS" not in capsys.readouterr().out


def test_a_custom_policy_bundle_is_incomplete_and_names_the_policy(tmp_path):
    gov = logged(tmp_path, HousePolicy(), Fixed("det_hot", True, 0.9))
    assert gov.evaluate("out", {"gate": "g"}).decision is Decision.ABSTAIN
    result = verify(export(gov.log, tmp_path / "bundle"))
    assert result.status == "INCOMPLETE"
    assert any("HousePolicy" in reason for reason in result.incomplete)
    assert "PASS" not in result.report


def test_a_bundle_with_no_records_is_incomplete(tmp_path, capsys):
    bundle = export(SQLiteSink(tmp_path / "empty.db"), tmp_path / "bundle")
    result = verify(bundle)
    assert result.status == "INCOMPLETE" and not result.passed
    assert result.report.splitlines()[-1] == "INCOMPLETE: no records to verify"
    assert cli_main(["audit", "verify", str(bundle)]) == 3
    assert "PASS" not in capsys.readouterr().out


def test_cli_exit_codes_are_0_pass_3_incomplete_1_fail(tmp_path):
    gov = logged(tmp_path, ThresholdPolicy(), Fixed("det", True, 0.0))
    gov.evaluate("out", {"gate": "g"})
    bundle = export(gov.log, tmp_path / "bundle")
    assert cli_main(["audit", "verify", str(bundle)]) == 0
    edit_records(bundle, set_verdict("abstain"))
    assert cli_main(["audit", "verify", str(bundle)]) == 1


# ------------------------- case 1: redacted costs, and a custom policy

def test_redacted_only_the_verdict_changed_where_a_check_says_abstain_fails(tmp_path):
    gov = check_abstains(tmp_path)
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    edit_records(bundle, set_verdict("allow", "per_check"))
    result = verify(bundle)
    assert result.status == "FAIL"
    (mismatch,) = result.mismatches
    stored, expected = mismatch["fields"]["decision"]
    assert stored == "allow" and "abstain" in expected
    assert "PASS" not in result.report


def test_redacted_only_the_decision_field_changed_where_the_aggregate_abstained_fails(tmp_path):
    # Stricter than INCOMPLETE: the stored decided_by still says
    # "aggregate", which an ALLOW can never carry.
    gov = aggregate_abstains(tmp_path)
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    edit_records(bundle, set_verdict("allow"))
    result = verify(bundle)
    assert result.status == "FAIL"
    assert "decided_by" in result.mismatches[0]["fields"]


def test_redacted_verdict_changed_where_the_aggregate_abstained_is_incomplete(tmp_path):
    # NOT detected as tampering: without the costs the aggregate cannot be
    # recomputed, and every stored per-check decision says ALLOW.
    gov = aggregate_abstains(tmp_path)
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)
    edit_records(bundle, set_verdict("allow", "per_check"))
    result = verify(bundle)
    assert result.status == "INCOMPLETE"
    assert not result.mismatches
    assert "PASS" not in result.report


def test_redacted_per_check_decisions_changed_to_match_is_incomplete(tmp_path):
    # NOT detected as tampering: the stored fields agree with each other,
    # and the one fact that contradicts them (the cost) is not in the bundle.
    gov = check_abstains(tmp_path)
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)

    def edit(record):
        set_verdict("allow", "per_check")(record)
        for check in record["checks"]:
            check["decision"] = "allow"

    edit_records(bundle, edit)
    result = verify(bundle)
    assert result.status == "INCOMPLETE"
    assert not result.mismatches
    assert "PASS" not in result.report


def test_custom_policy_abstain_changed_to_allow_fails(tmp_path):
    gov = logged(tmp_path, HousePolicy(), Fixed("det_hot", True, 0.9))
    gov.evaluate("out", {"gate": "g"})
    bundle = export(gov.log, tmp_path / "bundle")
    edit_records(bundle, set_verdict("allow", "per_check"))
    result = verify(bundle)
    assert result.status == "FAIL"
    assert "decision" in result.mismatches[0]["fields"]


# ----------- case 2: the assessment rule does not depend on the policy

@pytest.mark.parametrize("state", ["not_assessed", "partial"])
def test_custom_policy_unassessed_scale_changed_to_allow_fails(tmp_path, state):
    gov = logged(
        tmp_path, HousePolicy(),
        Fixed("det_clean", True, 0.0), Fixed("det_gap", True, 0.0, assessment=state),
    )
    verdict = gov.evaluate("out", {"gate": "g"})
    assert (verdict.decision, verdict.decided_by) == (Decision.SCALE, "not_assessed")
    bundle = export(gov.log, tmp_path / "bundle")
    assert verify(bundle).status == "INCOMPLETE"
    edit_records(bundle, set_verdict("allow", "per_check"))
    result = verify(bundle)
    assert result.status == "FAIL"
    stored, expected = result.mismatches[0]["fields"]["decision"]
    assert stored == "allow" and "scale" in expected


def test_custom_policy_with_no_assessed_deterministic_check_cannot_be_allow(tmp_path):
    gov = logged(tmp_path, HousePolicy(), Fixed("learned", False, 0.0))
    assert gov.evaluate("out", {"gate": "g"}).decided_by == "ceiling"
    bundle = export(gov.log, tmp_path / "bundle")
    edit_records(bundle, set_verdict("allow", "per_check"))
    assert verify(bundle).status == "FAIL"


# ------------------- decided_by is checked where only the floor was

@pytest.mark.parametrize("make, wrong", [
    (check_abstains, "ceiling"),        # an assessed deterministic check exists
    (check_abstains, "not_assessed"),   # nothing was unassessed
    (aggregate_abstains, "per_check"),  # stricter than every check: only an aggregate does that
    (aggregate_abstains, "ceiling"),
], ids=["ceiling_with_det", "not_assessed_without_gap", "per_check_above_floor",
        "ceiling_above_floor"])
def test_floor_only_decided_by_must_be_consistent(tmp_path, make, wrong):
    gov = make(tmp_path)
    bundle = export(gov.log, tmp_path / "bundle", redact_costs=True)

    def edit(record):
        record["decided_by"] = wrong
        record["risk"]["decided_by"] = wrong

    edit_records(bundle, edit)
    result = verify(bundle)
    assert result.status == "FAIL"
    assert "decided_by" in result.mismatches[0]["fields"]


def test_floor_only_ceiling_record_must_say_ceiling(tmp_path):
    gov = logged(tmp_path, HousePolicy(), Fixed("learned", False, 0.0))
    gov.evaluate("out", {"gate": "g"})
    bundle = export(gov.log, tmp_path / "bundle")

    def edit(record):
        record["decided_by"] = "per_check"
        record["risk"]["decided_by"] = "per_check"

    edit_records(bundle, edit)
    assert verify(bundle).status == "FAIL"


# ------------------------------------------------------- export

def old_log(tmp_path, name="mixed.db"):
    sink = SQLiteSink(tmp_path / name)
    lines = (OLD_BUNDLE / "records.jsonl").read_text(encoding="utf-8").splitlines()
    for line in lines:
        sink.write(json.loads(line))
    return sink


def add_new_records(sink):
    gov = Governor(policy=ThresholdPolicy(), log=sink, deployment="verify-test")
    gov.register(Fixed("det", True, 0.0))
    gov.register(Fixed("det_gap", True, 0.0, assessment="not_assessed"))
    verdict = gov.evaluate("out", {"gate": "g"})
    assert verdict.decision is Decision.SCALE
    return verdict


def test_case_3_export_refuses_a_folder_that_already_holds_an_export(tmp_path):
    sink = old_log(tmp_path)
    out = tmp_path / "bundle"
    export(sink, out)
    before = snapshot(out)
    add_new_records(sink)
    with pytest.raises(ExportRefused, match="replace"):
        export(sink, out)
    assert snapshot(out) == before


def test_case_3_replace_leaves_no_stale_bundle_and_verify_reads_the_new_ones(tmp_path):
    sink = old_log(tmp_path)
    out = tmp_path / "bundle"
    export(sink, out)
    add_new_records(sink)
    bundles = export_all(sink, out, replace=True)
    assert sorted(bundles) == ["1.0", "1.2"]
    assert sorted(path.name for path in out.iterdir()) == [INDEX, "schema-1.0", "schema-1.2"]
    assert all(result.status == "PASS" for result in verify_all(out).values())
    # The tamper the old verify never looked at.
    edit_records(out / "schema-1.2", set_verdict("allow", "per_check"))
    results = verify_all(out)
    assert any(result.status == "FAIL" for result in results.values())
    assert cli_main(["audit", "verify", str(out)]) == 1


def test_case_3_a_stale_bundle_beside_per_version_bundles_fails(tmp_path, capsys):
    sink = old_log(tmp_path)
    stale = export(sink, tmp_path / "stale")
    add_new_records(sink)
    out = tmp_path / "out"
    export(sink, out)
    for path in stale.iterdir():
        shutil.copy(path, out / path.name)
    results = verify_all(out)
    problems = [p for result in results.values() for p in result.problems]
    assert any("manifest.json" in p and "not listed" in p for p in problems), problems
    assert cli_main(["audit", "verify", str(out)]) == 1
    # The last line is the overall result, not the last bundle's own PASS.
    assert capsys.readouterr().out.splitlines()[-1].startswith("== overall: FAIL")


def multi_export(tmp_path):
    sink = old_log(tmp_path)
    add_new_records(sink)
    out = tmp_path / "out"
    export(sink, out)
    return out


def all_problems(out):
    return [p for result in verify_all(out).values() for p in result.problems]


def test_a_multi_bundle_export_writes_one_index_listing_every_bundle(tmp_path):
    out = multi_export(tmp_path)
    index = json.loads((out / INDEX).read_text(encoding="utf-8"))
    listed = {entry["path"]: entry for entry in index["bundles"]}
    assert sorted(listed) == ["schema-1.0", "schema-1.2"]
    for name, entry in listed.items():
        manifest = json.loads((out / name / "manifest.json").read_text(encoding="utf-8"))
        assert entry["bundle_sha256"] == manifest["bundle_sha256"]
        assert entry["record_count"] == manifest["record_count"]
    assert not all_problems(out)
    assert cli_main(["audit", "verify", str(out)]) == 0


def test_case_4_deleting_one_manifest_fails(tmp_path):
    out = multi_export(tmp_path)
    (out / "schema-1.2" / "manifest.json").unlink()
    assert any("schema-1.2" in p for p in all_problems(out))
    assert cli_main(["audit", "verify", str(out)]) == 1


def test_deleting_one_bundle_folder_fails(tmp_path):
    out = multi_export(tmp_path)
    shutil.rmtree(out / "schema-1.2")
    assert any("schema-1.2" in p and "missing" in p for p in all_problems(out))
    assert cli_main(["audit", "verify", str(out)]) == 1


def test_deleting_the_index_together_with_one_bundle_fails(tmp_path):
    out = multi_export(tmp_path)
    (out / INDEX).unlink()
    shutil.rmtree(out / "schema-1.2")
    assert any(INDEX in p and "missing" in p for p in all_problems(out))
    assert cli_main(["audit", "verify", str(out)]) == 1


def test_deleting_only_the_index_fails(tmp_path):
    out = multi_export(tmp_path)
    (out / INDEX).unlink()
    assert any(INDEX in p for p in all_problems(out))


def test_an_unlisted_bundle_folder_fails(tmp_path):
    out = multi_export(tmp_path)
    shutil.copytree(out / "schema-1.2", out / "schema-9.9")
    assert any("schema-9.9" in p and "not listed" in p for p in all_problems(out))
    shutil.rmtree(out / "schema-9.9")
    shutil.copytree(out / "schema-1.2", out / "copy-of-bundle")
    assert any("copy-of-bundle" in p and "not listed" in p for p in all_problems(out))


def test_an_indexed_bundle_swapped_for_another_fails(tmp_path):
    out = multi_export(tmp_path)
    edit_records(out / "schema-1.2", lambda record: record.update(gate="other"))
    assert any("schema-1.2" in p and "bundles.json" in p for p in all_problems(out))


def test_each_bundle_of_a_multi_bundle_export_with_no_records_is_incomplete(tmp_path):
    out = multi_export(tmp_path)
    bundle = out / "schema-1.2"
    (bundle / "records.jsonl").write_bytes(b"")
    (bundle / "pins.json").write_bytes(canonical_bytes({}))
    reseal(bundle)
    index = json.loads((out / INDEX).read_text(encoding="utf-8"))
    for entry in index["bundles"]:
        if entry["path"] == "schema-1.2":
            manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
            entry["bundle_sha256"] = manifest["bundle_sha256"]
            entry["record_count"] = 0
    (out / INDEX).write_bytes(canonical_bytes(index))
    results = verify_all(out)
    assert results[str(bundle)].status == "INCOMPLETE"
    assert "no records to verify" in results[str(bundle)].report
    assert cli_main(["audit", "verify", str(out)]) == 3


@pytest.mark.parametrize("name", ["desktop.ini", ".DS_Store", "note-from-audit.txt"])
def test_an_unrelated_file_is_listed_and_does_not_fail(tmp_path, name):
    out = multi_export(tmp_path)
    (out / name).write_text("not ours", encoding="utf-8")
    (out / "schema-1.0" / name).write_text("not ours", encoding="utf-8")
    results = verify_all(out)
    assert all(result.status == "PASS" for result in results.values())
    report = "\n".join(result.report for result in results.values())
    assert report.count(f"not part of the bundle: {name}") == 2
    assert cli_main(["audit", "verify", str(out)]) == 0


def test_single_bundle_fails_on_a_bundle_folder_or_index_beside_it(tmp_path):
    gov = logged(tmp_path, ThresholdPolicy(), Fixed("det", True, 0.0))
    gov.evaluate("out", {"gate": "g"})
    bundle = export(gov.log, tmp_path / "bundle")
    (bundle / "note.txt").write_text("fine", encoding="utf-8")
    assert verify(bundle).status == "PASS"
    assert "not part of the bundle: note.txt" in verify(bundle).report
    shutil.copytree(tmp_path / "bundle", tmp_path / "copy")
    shutil.move(str(tmp_path / "copy"), str(bundle / "schema-1.0"))
    result = verify(bundle)
    assert result.status == "FAIL"
    assert any("schema-1.0" in p and "not listed" in p for p in result.problems)
    shutil.rmtree(bundle / "schema-1.0")
    (bundle / INDEX).write_text("{}", encoding="utf-8")
    result = verify(bundle)
    assert result.status == "FAIL" and any(INDEX in p for p in result.problems)


def test_the_1_0_fixture_bundle_still_passes_with_its_readme_beside_it(tmp_path):
    bundle = tmp_path / "old"
    shutil.copytree(OLD_BUNDLE, bundle)
    result = verify(bundle)
    assert result.status == "PASS", result.report
    assert "not part of the bundle: README.md" in result.report


# ----------------------------------------------------- export --replace

def test_export_into_a_missing_or_empty_folder_needs_no_flag(tmp_path):
    gov = logged(tmp_path, ThresholdPolicy(), Fixed("det", True, 0.0))
    gov.evaluate("out", {"gate": "g"})
    assert verify(export(gov.log, tmp_path / "new")).status == "PASS"
    (tmp_path / "empty").mkdir()
    assert verify(export(gov.log, tmp_path / "empty")).status == "PASS"
    assert sorted(p.name for p in tmp_path.iterdir() if p.is_dir()) == ["empty", "new"]


def test_export_refuses_a_folder_holding_files_it_did_not_create(tmp_path):
    gov = logged(tmp_path, ThresholdPolicy(), Fixed("det", True, 0.0))
    gov.evaluate("out", {"gate": "g"})
    out = tmp_path / "out"
    out.mkdir()
    (out / "note.txt").write_text("mine", encoding="utf-8")
    for replace in (False, True):
        with pytest.raises(ExportRefused, match="note.txt"):
            export(gov.log, out, replace=replace)
        assert snapshot(out) == {"note.txt": b"mine"}


def test_replace_refuses_and_deletes_nothing_when_a_foreign_file_sits_beside_an_export(tmp_path):
    out = multi_export(tmp_path)
    (out / "schema-1.0" / "analyst-notes.txt").write_text("mine", encoding="utf-8")
    (out / "my-folder").mkdir()
    (out / "my-folder" / "keep.txt").write_text("mine", encoding="utf-8")
    before = snapshot(out)
    sink = SQLiteSink(tmp_path / "mixed.db")
    with pytest.raises(ExportRefused) as excinfo:
        export(sink, out, replace=True)
    assert "analyst-notes.txt" in str(excinfo.value) and "my-folder" in str(excinfo.value)
    assert snapshot(out) == before


def test_replace_swaps_in_a_complete_new_export(tmp_path):
    out = multi_export(tmp_path)
    gov = logged(tmp_path, ThresholdPolicy(), Fixed("det", True, 0.0), name="other.db")
    gov.evaluate("out", {"gate": "g"})
    export(gov.log, out, replace=True)   # now a single 1.2 bundle
    assert sorted(path.name for path in out.iterdir()) == [
        "config.json", "manifest.json", "pins.json", "records.jsonl", "schema.json",
    ]
    assert verify(out).status == "PASS"
    assert [p.name for p in tmp_path.iterdir() if p.is_dir()] == ["out"]


def test_a_failure_partway_through_replace_leaves_the_old_export_untouched(
    tmp_path, monkeypatch,
):
    sink = old_log(tmp_path)
    out = tmp_path / "out"
    export(sink, out)
    before = snapshot(out)
    add_new_records(sink)

    real = audit_module._write_bundle
    calls = []

    def fails_on_the_second_bundle(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(*args, **kwargs)

    monkeypatch.setattr(audit_module, "_write_bundle", fails_on_the_second_bundle)
    with pytest.raises(OSError, match="disk full"):
        export(sink, out, replace=True)
    assert len(calls) == 2
    assert snapshot(out) == before
    assert verify(out).status == "PASS"
    assert [p.name for p in tmp_path.iterdir() if p.is_dir()] == ["out"]  # no temp left


def test_a_new_export_that_does_not_read_back_is_not_swapped_in(tmp_path, monkeypatch):
    sink = old_log(tmp_path)
    out = tmp_path / "out"
    export(sink, out)
    before = snapshot(out)
    add_new_records(sink)

    real = audit_module._write_bundle

    def writes_a_bundle_that_does_not_verify(records, out_dir, version, redact_costs):
        path = real(records, out_dir, version, redact_costs)
        (path / "records.jsonl").write_bytes(b"{not json}\n")
        return path

    monkeypatch.setattr(audit_module, "_write_bundle", writes_a_bundle_that_does_not_verify)
    with pytest.raises(ExportRefused, match="read back"):
        export(sink, out, replace=True)
    assert snapshot(out) == before
    assert [p.name for p in tmp_path.iterdir() if p.is_dir()] == ["out"]


def test_cli_export_refuses_without_replace_and_replaces_with_it(tmp_path, capsys):
    gov = logged(tmp_path, ThresholdPolicy(), Fixed("det", True, 0.0), name="cli.db")
    gov.evaluate("out", {"gate": "g"})
    args = ["audit", "export", "--db", str(tmp_path / "cli.db"), "-o", str(tmp_path / "out")]
    assert cli_main(args) == 0
    capsys.readouterr()
    assert cli_main(args) == 1
    assert "--replace" in capsys.readouterr().out
    assert cli_main([*args, "--replace"]) == 0
    assert cli_main(["audit", "verify", str(tmp_path / "out")]) == 0


def test_a_failure_at_the_swap_itself_puts_the_old_export_back(tmp_path, monkeypatch):
    sink = old_log(tmp_path)
    out = tmp_path / "out"
    export(sink, out)
    before = snapshot(out)
    add_new_records(sink)

    real = Path.rename

    def staging_folder_cannot_be_moved(self, target):
        if ".export-" in self.name:
            raise PermissionError("folder is open in another program")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", staging_folder_cannot_be_moved)
    with pytest.raises(PermissionError):
        export(sink, out, replace=True)
    monkeypatch.undo()
    assert snapshot(out) == before
    assert verify(out).status == "PASS"
    assert [p.name for p in tmp_path.iterdir() if p.is_dir()] == ["out"]


def rewrite_index(out, edit):
    index = json.loads((out / INDEX).read_text(encoding="utf-8"))
    edit(index)
    (out / INDEX).write_bytes(canonical_bytes(index))


@pytest.mark.parametrize("edit, needle", [
    (lambda index: index["bundles"].append(dict(index["bundles"][0])), "twice"),
    (lambda index: index["bundles"][0].update(path="../elsewhere"), "unusable path"),
    (lambda index: index["bundles"][0].update(path="schema-1.0/.."), "unusable path"),
    (lambda index: index.update(bundles="schema-1.0"), "no list of bundles"),
    (lambda index: index["bundles"][0].update(record_count=99), "record_count"),
    (lambda index: index["bundles"].pop(), "not listed"),
], ids=["duplicate", "parent_path", "nested_path", "not_a_list", "wrong_count", "entry_removed"])
def test_a_wrong_index_fails(tmp_path, edit, needle):
    out = multi_export(tmp_path)
    rewrite_index(out, edit)
    problems = all_problems(out)
    assert any(needle in p for p in problems), problems
    assert cli_main(["audit", "verify", str(out)]) == 1


def test_an_index_that_is_not_json_fails(tmp_path):
    out = multi_export(tmp_path)
    (out / INDEX).write_text("{not json", encoding="utf-8")
    assert any("not valid JSON" in p for p in all_problems(out))


def test_a_stricter_verdict_than_the_floor_is_consistent_not_a_mismatch(tmp_path):
    # The floor is a lower bound: the untouched aggregate ABSTAIN sits above
    # three per-check ALLOWs and must not be reported as a mismatch.
    gov = aggregate_abstains(tmp_path)
    result = verify(export(gov.log, tmp_path / "bundle", redact_costs=True))
    assert result.status == "INCOMPLETE" and not result.mismatches


def test_model_backed_results_in_unrecomputed_verdicts_are_not_called_re_verified(tmp_path):
    gov = logged(tmp_path, HousePolicy(), Fixed("det", True, 0.0), Fixed("learned", False, 0.0))
    gov.evaluate("out", {"gate": "g"})
    result = verify(export(gov.log, tmp_path / "bundle"))
    assert not any("re-verified from stored" in note for note in result.notes)
    assert any("1 model-backed" in note and "not re-verified" in note for note in result.notes)


def test_custom_policy_with_only_a_not_applicable_deterministic_check_cannot_be_allow(tmp_path):
    """Must fail when the floor composes without the assessment data (the
    mutation that survived the first run): not_applicable is not
    "unassessed", so only the no-assessed-deterministic ceiling stops this."""
    gov = logged(
        tmp_path, HousePolicy(), Fixed("det_na", True, 0.0, assessment="not_applicable"),
    )
    verdict = gov.evaluate("out", {"gate": "g"})
    assert (verdict.decision, verdict.decided_by) == (Decision.SCALE, "ceiling")
    bundle = export(gov.log, tmp_path / "bundle")
    assert verify(bundle).status == "INCOMPLETE"
    edit_records(bundle, set_verdict("allow", "per_check"))
    result = verify(bundle)
    assert result.status == "FAIL"
    stored, expected = result.mismatches[0]["fields"]["decision"]
    assert stored == "allow" and "scale" in expected
