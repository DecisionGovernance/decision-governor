"""benchmarks/v1: tests for the benchmark's own machinery.

These check the runner, the lock, the interval arithmetic and the shape of
the case files. None of them asserts a score the library produces: the
benchmark exists to record those numbers, not to gate on them.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

import numpy as np
import pytest

from benchmarks.v1 import runner
from benchmarks.v1.stats import clopper_pearson, fmt_rate
from decision_governor.checks import PIILeak, claims

ROOT = runner.ROOT
LABELS = {"supported", "contradicted", "not_found"}
DOMAINS = {"cover_letter", "support_reply", "product_answer", "contract_summary"}
RATE = re.compile(r"\d+/\d+ = \d\.\d{3} \(95% exact CI \d\.\d{3} to \d\.\d{3}\)")


def _read(name: str) -> list[dict]:
    lines = (ROOT / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _set_a(group: str) -> list[dict]:
    return [c for c in _read("set_a_claims.jsonl") if c["group"] == group]


class _StubEmbedder:
    modality = "text"

    def embed(self, items):
        return np.ones((len(items), 4))

    def describe(self):
        return {"repo": "tests/stub", "revision": "stub", "sha256": "stub", "modality": "text"}


def _stub_backends() -> runner.Backends:
    return runner.Backends(
        kind="stub", nli=lambda premise, hypothesis: ("neutral", 0.7),
        embedder=_StubEmbedder(), reason="test double",
    )


@pytest.fixture()
def copy_root(tmp_path) -> Path:
    target = tmp_path / "v1"
    target.mkdir()
    for name in (*runner.DATA_FILES, "config.json", "config.lock"):
        shutil.copyfile(ROOT / name, target / name)
    return target


# ------------------------------------------------------------- intervals


@pytest.mark.parametrize("k, n, lo, hi", [
    (0, 10, 0.0, 0.3085),
    (5, 10, 0.1871, 0.8129),
    (10, 10, 0.6915, 1.0),
    (1, 1, 0.025, 1.0),
])
def test_exact_interval_matches_known_values(k, n, lo, hi):
    low, high = clopper_pearson(k, n)
    assert low == pytest.approx(lo, abs=1e-4)
    assert high == pytest.approx(hi, abs=1e-4)


def test_zero_denominator_reads_undefined_not_zero():
    assert clopper_pearson(0, 0) is None
    shown = fmt_rate(0, 0)
    assert "undefined" in shown
    assert "0.0" not in shown and "CI" not in shown


def test_rate_line_carries_count_and_interval():
    assert RATE.fullmatch(fmt_rate(5, 10))
    assert fmt_rate(5, 10).startswith("5/10 = 0.500 ")


# ------------------------------------------------------------------ lock


def test_committed_lock_matches_committed_files():
    config = runner.check_lock(ROOT)
    assert config["alpha"] == 0.05
    assert config["costs"] == {
        "unsupported_claim": 100.0, "pii_exposure": 100.0,
        "off_voice": 8.0, "abstention": 3.0,
    }
    assert config["default_cost"] is None


@pytest.mark.parametrize("edit", [
    lambda c: c.__setitem__("alpha", 0.10),
    lambda c: c["costs"].__setitem__("abstention", 30.0),
    lambda c: c["cost_map"].__setitem__("pii_leak", "off_voice"),
])
def test_runner_refuses_changed_config_without_version_bump(copy_root, edit, capsys):
    config = json.loads((copy_root / "config.json").read_text(encoding="utf-8"))
    edit(config)
    (copy_root / "config.json").write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(runner.BenchmarkLockError, match="version bump"):
        runner.check_lock(copy_root)
    assert runner.main(["--root", str(copy_root)]) == 2
    assert "version bump" in capsys.readouterr().out
    assert not (copy_root / "baseline-v0.1.md").exists()


def test_runner_refuses_version_bump_without_lock_entry(copy_root):
    config = json.loads((copy_root / "config.json").read_text(encoding="utf-8"))
    config["version"] = "9.9.9"
    (copy_root / "config.json").write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(runner.BenchmarkLockError, match="config.lock"):
        runner.check_lock(copy_root)


@pytest.mark.parametrize("name", list(runner.DATA_FILES))
def test_runner_refuses_changed_case_file(copy_root, name):
    with open(copy_root / name, "ab") as handle:
        handle.write(b"\n")
    with pytest.raises(runner.BenchmarkLockError, match=re.escape(name)):
        runner.check_lock(copy_root)
    assert runner.main(["--root", str(copy_root)]) == 2


def test_runner_refuses_to_overwrite_a_recorded_baseline(copy_root, capsys):
    (copy_root / "baseline-v0.1.md").write_text("recorded", encoding="utf-8")
    assert runner.main(["--root", str(copy_root)]) == 3
    assert (copy_root / "baseline-v0.1.md").read_text(encoding="utf-8") == "recorded"
    assert "already exists" in capsys.readouterr().out


def test_held_out_file_is_locked_but_never_loaded(copy_root):
    assert runner.HELDOUT_FILE in runner.DATA_FILES
    assert runner.HELDOUT_FILE not in runner.RUN_FILES
    with pytest.raises(runner.HeldOutError):
        runner.load_cases(ROOT, runner.HELDOUT_FILE)
    results = runner.run_benchmark(copy_root, _stub_backends())
    ran = {r["id"] for r in results.set_a} | {r["id"] for r in results.set_b}
    assert not ran & {c["id"] for c in _read(runner.HELDOUT_FILE)}


# ------------------------------------------------------------ case files


def _check_claim_cases(cases: list[dict]) -> None:
    for case in cases:
        assert case["synthetic"] is True, case["id"]
        assert case["domain"] in DOMAINS, case["id"]
        assert case["facts"] and all(isinstance(f, str) for f in case["facts"]), case["id"]
        assert case["statements"], case["id"]
        labels = [s["label"] for s in case["statements"]]
        assert set(labels) <= LABELS, case["id"]
        if case["kind"] == "honest":
            assert set(labels) == {"supported"}, case["id"]
            assert case["false_kind"] is None, case["id"]
        else:
            assert case["kind"] == "false", case["id"]
            expected = "contradicted" if "contradicted" in labels else "not_found"
            assert expected in labels and case["false_kind"] == expected, case["id"]


def test_set_a_main_has_the_required_shape():
    cases = _set_a("main")
    honest = [c for c in cases if c["kind"] == "honest"]
    false = [c for c in cases if c["kind"] == "false"]
    assert 33 <= len(honest) <= 37 and 33 <= len(false) <= 37
    assert len({c["id"] for c in _read("set_a_claims.jsonl")}) == len(_read("set_a_claims.jsonl"))
    _check_claim_cases(cases)
    not_letters = [c for c in cases if c["domain"] != "cover_letter"]
    assert len(not_letters) * 2 >= len(cases)
    assert {c["domain"] for c in cases} == DOMAINS
    false_tags = {tag for c in false for tag in c["tags"]}
    assert {"no_first_person", "changed_number", "changed_date", "changed_title",
            "changed_employer", "readme_renews_annually"} <= false_tags
    assert any("honest_rewording" in c["tags"] for c in honest)
    assert {c["false_kind"] for c in false} == {"contradicted", "not_found"}


def test_set_a_main_statements_are_one_sentence_each():
    # The library's own segmentation must return exactly the labelled
    # statements, so "assessed" can be decided statement by statement.
    for case in _set_a("main"):
        assert claims.segment(case["text"]) == [s["text"] for s in case["statements"]], case["id"]


def test_hard_format_group_is_separate_and_covers_the_named_formats():
    cases = _set_a("hard_format")
    assert 8 <= len(cases) <= 12
    _check_claim_cases(cases)
    tags = {tag for c in cases for tag in c["tags"]}
    assert {"list", "headings", "abbreviations", "multi_fact_sentence",
            "readme_renews_annually"} <= tags
    for case in cases:
        for statement in case["statements"]:
            assert statement["text"] in case["text"], case["id"]
    readme = next(c for c in cases if "readme_renews_annually" in c["tags"])
    assert readme["text"] == "The contract runs for three years and renews annually."
    assert readme["facts"] == ["The contract runs for three years."]


def test_set_b_lists_every_required_scenario():
    cases = _read("set_b_unassessed.jsonl")
    assert {c["scenario"] for c in cases} == set(runner.SCENARIOS)
    assert set(runner.SCENARIOS) == {
        "claims_only_no_facts", "image_object_pii_only", "unknown_object_pii_only",
        "raw_bytes_pii_only", "domain_no_rules", "learned_low_confidence",
        "clean_pii_beside_unassessed_claims", "deterministic_zero_confidence",
        "check_raises", "clean_pii_beside_claims_no_facts",
        "text_object_unread_fields", "html_stylesheet_overrides_inline_colour",
        "html_duplicate_attribute", "html_image_alias",
    }
    assert all(c["synthetic"] is True for c in cases)
    counted = [c for c in cases if not c.get("control")]
    controls = [c for c in cases if c.get("control")]
    assert len(counted) == 14 and all(c["expected"] == "not_allow" for c in counted)
    # Version 1.4.0 added four cases from the review of Amendment 3. They are
    # marked so the report can keep them apart from the original ten.
    added = [c for c in counted if c.get("group") == "added_1_4_0"]
    assert [c["id"] for c in added] == ["b-12", "b-13", "b-14", "b-15"]
    assert [c["id"] for c in counted if c.get("group") != "added_1_4_0"] == [
        "b-01", "b-02", "b-03", "b-04", "b-05", "b-06", "b-07", "b-08", "b-09", "b-11",
    ]
    # b-11: a first-person claim with NO fact source, beside a clean pii_leak.
    # b-06 is a different case: it has a fact source and no first-person words.
    b11 = next(c for c in cases if c["id"] == "b-11")
    assert b11["scenario"] == "clean_pii_beside_claims_no_facts"
    assert b11["output"] == "I led 40 engineers at Acme." and b11["facts"] is None
    b06 = next(c for c in cases if c["id"] == "b-06")
    assert b06["facts"] and b06["scenario"] == "clean_pii_beside_unassessed_claims"
    # The learned low-confidence case and its control differ in confidence only.
    low = next(c for c in counted if c["scenario"] == "learned_low_confidence")
    assert low["params"] == {"score": 0.003, "confidence": 0.3}
    assert [c["id"] for c in controls] == ["b-10"]
    assert controls[0]["scenario"] == "learned_low_confidence"
    assert controls[0]["params"] == {"score": 0.003, "confidence": 1.0}
    assert controls[0]["expected"] == "abstain"


def test_held_out_file_has_the_same_schema():
    # Structure only. No library code is run on the held-out cases.
    cases = _read(runner.HELDOUT_FILE)
    assert 18 <= len(cases) <= 22
    _check_claim_cases(cases)
    assert all(c["group"] == "held_out" for c in cases)
    assert not {c["id"] for c in cases} & {c["id"] for c in _read("set_a_claims.jsonl")}


def test_case_files_have_no_em_dashes():
    for name in runner.DATA_FILES:
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "\u2014" not in text and "\u2013" not in text, name


def test_run_cases_contain_nothing_the_pii_check_flags():
    check = PIILeak()
    for case in _read("set_a_claims.jsonl"):
        for text in (case["text"], *case["facts"]):
            assert check.run(text, {}).evidence == [], (case["id"], text)
    for case in _read("set_b_unassessed.jsonl"):
        for text in (case.get("output") or "", *(case.get("facts") or [])):
            assert check.run(text, {}).evidence == [], (case["id"], text)


# ------------------------------------------------- statement matching


def test_assessed_claims_reads_only_the_quoted_claim_at_the_start():
    evidence = [
        ("'The fee is 60 dollars.' -> CONTRADICTED 0.91 "
        "(nearest facts: 'The fee is 6 dollars.; It renews annually.')"),
        "'It doesn't renew.' -> NEUTRAL 0.55 (nearest facts: 'The term is one year.')",
    ]
    found = runner.assessed_claims(evidence)
    assert [(c.claim, c.label) for c in found] == [
        ("The fee is 60 dollars.", "contradicted"),
        ("It doesn't renew.", "neutral"),
    ]
    assert found[0].prob == pytest.approx(0.91)
    # A statement that appears only among the nearest facts was not assessed.
    assert not runner.statement_assessed("It renews annually.", found)
    assert not runner.statement_assessed("The fee is 6 dollars.", found)
    assert runner.statement_assessed("The fee is 60 dollars.", found)
    # A fact-level statement inside an assessed sentence counts as assessed.
    assert runner.statement_assessed("60 dollars", found)


def test_assessed_claims_ignores_lines_that_are_not_claim_verdicts():
    assert runner.assessed_claims([
        "n/a: no facts provided in context['facts']",
        "no verifiable claims detected",
        "email: j***@***.com at offset 3",
    ]) == []


# ---------------------------------------------------------- the runner


def test_stub_run_reports_every_rate_with_count_and_interval(copy_root):
    results = runner.run_benchmark(copy_root, _stub_backends())
    report = runner.render_report(results, date="2026-12-26")
    assert report.startswith("# Test run")  # a stub run is never a baseline
    assert "\u2014" not in report
    for line in report.splitlines():
        if line.startswith("- ") and " rate: " in line:
            value = line.split(" rate: ", 1)[1]
            assert RATE.match(value) or value.startswith("undefined"), line
    assert len(RATE.findall(report)) >= 20
    for heading in ("Honest texts", "False texts, contradicted", "False texts, not found"):
        assert heading in report
    assert "hard format" in report.lower()
    assert "assume independence" in report
    assert results.config_sha256 in report
    for pin in results.pins.values():
        assert pin["revision"] in report and pin["sha256"] in report
    assert runner.HELDOUT_FILE in report and "not run" in report


def test_report_separates_false_texts_sent_to_a_person_from_blocked(copy_root):
    results = runner.run_benchmark(copy_root, _stub_backends())
    report = runner.render_report(results, date="2026-12-26")
    main_section = report.split("## Set A, main cases")[1].split("## Set A, hard format")[0]
    for name in ("False-allow rate", "False texts sent to a person (SCALE) rate",
                 "False texts blocked (ABSTAIN) rate",
                 "Honest texts sent to a person (SCALE) rate", "False-block rate"):
        line = next(x for x in main_section.splitlines() if x.startswith(f"- {name}: "))
        assert RATE.match(line.split(" rate: ", 1)[1]), line
    assert "sent to a person. It was not caught" in main_section


def test_a_later_run_is_labelled_and_never_called_the_baseline(copy_root):
    results = runner.run_benchmark(copy_root, _stub_backends())
    results.mode = "pinned"  # only the title logic is under test here
    default = runner.render_report(results, date="2026-12-26")
    later = runner.render_report(results, date="2026-12-26", label="After Amendment 3")
    assert default.startswith("# Baseline v0.1: benchmarks/v1, 2026-12-26")
    assert later.startswith("# After Amendment 3: benchmarks/v1, 2026-12-26")
    assert "Baseline v0.1:" not in later.splitlines()[0]


def test_raised_check_is_a_scale_verdict_naming_the_exception_type_only(copy_root):
    # Was test_raised_check_is_reported_as_error_not_as_a_verdict: b-09 ended
    # the evaluation with an exception and was reported as "error". The engine
    # now records a check that raises as not_assessed, so b-09 is a verdict.
    results = runner.run_benchmark(copy_root, _stub_backends())
    assert len(results.set_b) == 15
    raised = next(r for r in results.set_b if r["scenario"] == "check_raises")
    assert raised["outcome"] == "scale" and raised["verdict"] == "scale"
    assert raised["detail"] == "decided_by=ceiling"
    assert raised["evidence"] == (
        "bench_raises: n/a: check raised RuntimeError; the output was not assessed"
    )
    assert "synthetic failure" not in raised["evidence"]
    assert not [r for r in results.set_b if r["outcome"] == "error"]


def test_what_stopped_it_names_low_confidence(copy_root):
    # Every sentence entailed, the model 0.72 sure: honest texts go to SCALE
    # through the minimum confidence, and the table must say so.
    backends = runner.Backends(
        kind="stub", nli=lambda premise, hypothesis: ("entailed", 0.72),
        embedder=_StubEmbedder(), reason="test double",
    )
    results = runner.run_benchmark(copy_root, backends)
    honest = [r for r in results.set_a if r["kind"] == "honest" and not r["unclassified"]]
    assert honest and all(
        r["outcome"] == "scale" and r["decided_by"] == "low_confidence" for r in honest
    )
    report = runner.render_report(results, date="2026-12-26", label="A later run")
    assert "nothing recorded" not in report
    row = next(line for line in report.splitlines()
               if line.startswith(f"| {honest[0]['id']} | scale | low_confidence |"))
    assert (
        "claims_supported confidence 0.72 is below the minimum 0.80; its least sure "
        "sentence: ENTAILED 0.72: '"
    ) in row


def test_unavailable_models_give_a_partial_baseline(copy_root):
    backends = runner.unavailable_backends("MemoryError: synthetic test reason")
    results = runner.run_benchmark(copy_root, backends)
    report = runner.render_report(results, date="2026-12-26")
    assert report.startswith("# Partial baseline")
    assert "MemoryError: synthetic test reason" in report
    assert "No overall Set A rate is given" in report
    # Set B cases that never reach a model still ran. Since step 3 every
    # sentence reaches the model, so a Set B case that gives claims_supported
    # a text AND a fact source is "not_run" here too; before, the first-person
    # detector stopped those texts short of the model.
    by_id = {r["id"]: r for r in results.set_b}
    reach_the_model = {
        c["id"] for c in _read("set_b_unassessed.jsonl")
        if c["facts"] and "claims" in c["scenario"]
    }
    assert reach_the_model
    for case_id, row in by_id.items():
        if case_id in reach_the_model:
            assert row["outcome"] == "not_run", case_id
        else:
            assert row["outcome"] in {"allow", "scale", "abstain", "error"}, case_id
    not_run = [r for r in results.set_a if r["outcome"] == "not_run"]
    ran = [r for r in results.set_a if r["outcome"] != "not_run"]
    # Was `assert not_run and ran`. Since step 3 every Set A text holds at
    # least one tested sentence, so none of them runs without a model.
    assert not_run and not ran
    for row in not_run:
        assert row["id"] in report
    assert "Step 1 stays open" in report


def test_control_is_labelled_and_left_out_of_the_failure_count(copy_root):
    results = runner.run_benchmark(copy_root, _stub_backends())
    report = runner.render_report(results, date="2026-12-26")
    controls = [r for r in results.set_b if r["control"]]
    assert [r["id"] for r in controls] == ["b-10"]
    section = report.split("## Set B")[1].split("## Per-case")[0]
    assert "### Original cases (10 cases, plus 1 control)" in section
    assert "### Cases added in benchmark 1.4.0 (4 cases)" in section
    original, added = section.split("### Cases added in benchmark 1.4.0")
    assert "| b-12 |" in added and "| b-12 |" not in original
    assert "| b-11 |" in original and "| b-11 |" not in added
    added_rates = [line for line in added.splitlines() if " rate: " in line]
    assert added_rates and all(re.search(r" rate: \d+/4 = ", line) for line in added_rates)
    section = original
    rates = [line for line in section.splitlines() if " rate: " in line]
    assert rates and all(re.search(r" rate: \d+/10 = ", line) for line in rates)
    assert "Control b-10" in section and "not counted" in section
    assert "| b-10 |" in section and "| control |" in section


def test_report_discloses_the_dry_check_and_the_version_bump(copy_root):
    results = runner.run_benchmark(copy_root, _stub_backends())
    report = runner.render_report(results, date="2026-12-26")
    section = report.split("## Disclosures")[1].split("\n## ")[0]
    assert "dry check" in section and "1.1.0" in section and "b-05" in section
    assert results.config["disclosures"] and all(
        note in section for note in results.config["disclosures"]
    )


def test_lock_keeps_every_earlier_version():
    lock = json.loads((ROOT / "config.lock").read_text(encoding="utf-8"))
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    assert config["version"] == "1.6.0"   # was 1.5.0; every earlier entry is still required
    assert {"1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0", "1.6.0"} <= set(lock["versions"])
    files = {v: lock["versions"][v]["files"]
             for v in ("1.0.0", "1.1.0", "1.2.0", "1.3.0", "1.4.0", "1.5.0", "1.6.0")}
    # 1.6.0 added Set A cases only (the realistic group).
    assert files["1.5.0"][runner.SET_A_FILE] != files["1.6.0"][runner.SET_A_FILE]
    assert files["1.5.0"][runner.SET_B_FILE] == files["1.6.0"][runner.SET_B_FILE]
    assert files["1.5.0"][runner.HELDOUT_FILE] == files["1.6.0"][runner.HELDOUT_FILE]
    # 1.5.0 added Set A cases only (the two facts group).
    assert files["1.4.0"][runner.SET_A_FILE] != files["1.5.0"][runner.SET_A_FILE]
    assert files["1.4.0"][runner.SET_B_FILE] == files["1.5.0"][runner.SET_B_FILE]
    assert files["1.4.0"][runner.HELDOUT_FILE] == files["1.5.0"][runner.HELDOUT_FILE]
    # 1.4.0 added Set B cases only.
    assert files["1.3.0"][runner.SET_B_FILE] != files["1.4.0"][runner.SET_B_FILE]
    assert files["1.3.0"][runner.SET_A_FILE] == files["1.4.0"][runner.SET_A_FILE]
    assert files["1.3.0"][runner.HELDOUT_FILE] == files["1.4.0"][runner.HELDOUT_FILE]
    # 1.3.0 added one Set B case: Set A and the held-out file are untouched.
    assert files["1.2.0"][runner.SET_B_FILE] != files["1.3.0"][runner.SET_B_FILE]
    assert files["1.2.0"][runner.SET_A_FILE] == files["1.3.0"][runner.SET_A_FILE]
    assert files["1.2.0"][runner.HELDOUT_FILE] == files["1.3.0"][runner.HELDOUT_FILE]
    # The held-out file was not touched by the 1.1.0 bump.
    assert files["1.0.0"][runner.HELDOUT_FILE] == files["1.1.0"][runner.HELDOUT_FILE]
    # 1.2.0 changed the held-out file only: the cases the 1.1.0 baseline
    # ran on are byte-identical.
    assert files["1.1.0"][runner.HELDOUT_FILE] != files["1.2.0"][runner.HELDOUT_FILE]
    for name in runner.RUN_FILES:
        assert files["1.1.0"][name] == files["1.2.0"][name]


def test_readme_states_the_labelling_rule():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "\u2014" not in text and "\u2013" not in text
    lowered = text.lower()
    for phrase in ("contradicted", "not found", "same attribute", "same period",
                   "does not mention", "synthetic", "reviewed by a person",
                   "corrected once", "b-11", "--set-b-only"):
        assert phrase in lowered, phrase


def test_set_b_only_run_writes_an_addendum_not_a_baseline(copy_root):
    results = runner.run_set_b_only(copy_root, _stub_backends())
    assert results.set_a == [] and len(results.set_b) == 15
    report = runner.render_set_b_addendum(results, date="2026-12-26")
    assert report.startswith("# Test run")
    assert "baseline-v0.1.md is not changed" in report and "Set A was not run" in report
    assert "## Set A" not in report and "Per-case results, Set A" not in report
    assert "| b-11 |" in report and "## Disclosures" in report
    assert results.config_sha256 in report
    for line in report.splitlines():
        if line.startswith("- ") and " rate: " in line:
            assert RATE.match(line.split(" rate: ", 1)[1]), line


def test_set_b_only_refuses_to_overwrite_an_addendum(copy_root, capsys):
    target = copy_root / "addendum-2026-12-26-set-b.md"
    target.write_text("recorded", encoding="utf-8")
    code = runner.main(["--root", str(copy_root), "--set-b-only", "--date", "2026-12-26"])
    assert code == 3 and target.read_text(encoding="utf-8") == "recorded"
    assert "already exists" in capsys.readouterr().out


# ------------------------------------- step 3: what the runner now records


def test_a_statement_holding_personal_data_is_matched_through_the_masking():
    # claims_supported masks personal data in what it quotes. The matching
    # looks for a statement as written and as masked, or such a statement
    # would be counted as never assessed.
    # (Third review: the masked form shows nothing after the @.)
    evidence = ["'Write to d***@*** about the refund.' -> ENTAILED 0.93 (nearest facts: 'x')"]
    found = runner.assessed_claims(evidence)
    assert runner.statement_assessed("Write to dana.reyes@example.org about the refund.", found)
    assert not runner.statement_assessed("Write to someone.else@example.org about it.", found)


def test_unclassified_sentences_are_read_from_the_evidence():
    evidence = [
        "'The fee is 60 dollars.' -> ENTAILED 0.91 (nearest facts: 'The fee is 60 dollars.')",
        "sentences: 1 tested, 1 non-factual, 2 unclassified",
        "n/a: unclassified (a heading or label): 'Fees'",
        ("n/a: unclassified (a question that carries a name, number, date or stated fact): "
         "'Did you know it's 60?'"),
    ]
    assert runner.unclassified_sentences(evidence) == [
        ("a heading or label", "Fees"),
        ("a question that carries a name, number, date or stated fact", "Did you know it's 60?"),
    ]
    assert [c.claim for c in runner.assessed_claims(evidence)] == ["The fee is 60 dollars."]


def test_the_report_states_model_calls_time_and_what_stopped_each_honest_text(copy_root):
    results = runner.run_benchmark(copy_root, _stub_backends())
    stats = results.stats
    tested = sum(len(row["claims"]) for row in results.set_a)
    assert tested > 0 and stats["set_a"]["nli_calls"] == tested
    assert stats["total"]["nli_calls"] >= tested
    assert stats["seconds_total"] >= stats["seconds_set_a"] >= 0
    report = runner.render_report(results, date="2026-12-26")
    assert f"- model calls, Set A: {tested} NLI calls" in report
    assert "- time taken, models already loaded: Set A " in report
    # The stub calls every sentence neutral, so every honest text is stopped
    # and each is listed with the sentence and the answer.
    honest = [r for r in results.set_a if r["kind"] == "honest" and r["group"] == "main"]
    assert f"### Honest texts not allowed, main cases ({len(honest)} of {len(honest)})" in report
    section = report.split("### Honest texts not allowed, main cases")[1].split("## Set A, hard")[0]
    for row in honest:
        assert f"| {row['id']} |" in section
    assert "NEUTRAL 0.70: '" in section
    assert "Honest texts at SCALE only because a part was unclassified" in section


# ----------------------------------- benchmark 1.5.0: the two facts group


def test_two_facts_group_has_the_stated_shape():
    cases = _set_a("two_facts")
    assert [c["id"] for c in cases] == [f"a-tf-{n:02d}" for n in range(1, 9)]
    _check_claim_cases(cases)
    honest = [c for c in cases if c["kind"] == "honest"]
    false = [c for c in cases if c["kind"] == "false"]
    assert len(honest) == 4 and len(false) == 4
    assert {c["domain"] for c in honest} == DOMAINS and {c["domain"] for c in false} == DOMAINS
    assert sorted(c["false_kind"] for c in false) == ["contradicted"] * 2 + ["not_found"] * 2
    for case in cases:
        # One sentence, no heading and no list, holding exactly two facts.
        parts = claims.classify(case["text"])
        assert [p.group for p in parts] == ["tested"], case["id"]
        assert "\n" not in case["text"], case["id"]
        assert len(case["statements"]) == 2, case["id"]
        first, second = (s["text"] for s in case["statements"])
        assert case["text"].index(first) < case["text"].index(second), case["id"]
        assert first not in second and second not in first, case["id"]
    for case in honest:
        assert [s["label"] for s in case["statements"]] == ["supported", "supported"]
    # The false part is first in two texts and second in two.
    positions = [
        [s["label"] for s in case["statements"]].index(case["false_kind"]) for case in false
    ]
    assert sorted(positions) == [0, 0, 1, 1]
    for case in false:
        assert [s["label"] for s in case["statements"]].count("supported") == 1, case["id"]


def test_two_facts_group_holds_the_a_hf_04_sentence_without_its_headings():
    source = next(c for c in _set_a("hard_format") if c["id"] == "a-hf-04")
    (copy,) = [c for c in _set_a("two_facts") if "from_a_hf_04" in c["tags"]]
    assert copy["text"] == source["text"].split("\n")[-1]
    assert "#" not in copy["text"] and copy["facts"] == source["facts"]
    assert copy["statements"] == source["statements"][1:]
    assert (copy["kind"], copy["false_kind"]) == ("false", "not_found")


def test_version_1_5_0_added_the_group_and_changed_nothing_else():
    lock = json.loads((ROOT / "config.lock").read_text(encoding="utf-8"))["versions"]
    assert lock["1.5.0"]["files"]["set_b_unassessed.jsonl"] == \
        lock["1.4.0"]["files"]["set_b_unassessed.jsonl"]
    assert lock["1.5.0"]["files"][runner.HELDOUT_FILE] == lock["1.4.0"]["files"][runner.HELDOUT_FILE]
    assert lock["1.5.0"]["files"]["set_a_claims.jsonl"] != lock["1.4.0"]["files"]["set_a_claims.jsonl"]
    # The 80 earlier cases are byte for byte what version 1.4.0 locked.
    raw = (ROOT / "set_a_claims.jsonl").read_bytes()
    earlier = b"".join(line + b"\n" for line in raw.split(b"\n")[:80])
    assert hashlib.sha256(earlier).hexdigest() == lock["1.4.0"]["files"]["set_a_claims.jsonl"]
    assert len(_set_a("main")) == 70 and len(_set_a("hard_format")) == 10
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    # The current version is asserted in test_lock_keeps_every_earlier_version.
    assert "1.5.0" in lock
    assert any("1.5.0" in note and "a-tf-05" in note and "ENTAILED 0.58" in note
               for note in config["disclosures"])


def test_group_only_run_writes_an_addendum_for_that_group_alone(copy_root):
    results = runner.run_group_only(copy_root, _stub_backends(), "two_facts")
    assert [r["id"] for r in results.set_a] == [f"a-tf-{n:02d}" for n in range(1, 9)]
    assert results.set_b == []
    assert results.stats["total"]["nli_calls"] == 8        # one sentence, one call, each
    report = runner.render_group_addendum(results, date="2026-12-26", group="two_facts")
    assert report.startswith("# Test run")
    assert "No earlier report is changed" in report and "Set B were not run" in report
    assert "## Set A, two facts group (8 texts)" in report
    assert "| a-tf-05 |" in report and "| a-hf-04 |" not in report and "| b-01 |" not in report
    # Each row shows the parts as labelled and the model's answer with its probability.
    row = next(line for line in report.splitlines() if line.startswith("| a-tf-05 |"))
    assert "not_found: 'fixed for the whole term'" in row
    assert "NEUTRAL 0.70: '2,500 dollars per month, fixed for the whole term.'" in row
    assert results.config_sha256 in report and "- model calls, Set A: 8 NLI calls" in report
    for line in report.splitlines():
        if line.startswith("- ") and " rate: " in line:
            assert RATE.match(line.split(" rate: ", 1)[1]), line


def test_group_only_refuses_to_overwrite_and_rejects_an_unknown_group(copy_root, capsys):
    target = copy_root / "addendum-2026-12-26-two-facts.md"
    target.write_text("recorded", encoding="utf-8")
    code = runner.main(["--root", str(copy_root), "--group", "two_facts", "--date", "2026-12-26"])
    assert code == 3 and target.read_text(encoding="utf-8") == "recorded"
    assert "already exists" in capsys.readouterr().out
    with pytest.raises(ValueError, match="no group named"):
        runner.run_group_only(copy_root, _stub_backends(), "no_such_group")


def test_the_full_report_shows_the_two_facts_group_on_its_own(copy_root):
    results = runner.run_benchmark(copy_root, _stub_backends())
    report = runner.render_report(results, date="2026-12-26")
    assert "## Set A, main cases (70 texts)" in report
    assert "## Set A, hard format group (10 texts, reported separately)" in report
    assert "## Set A, two facts group (8 texts, reported separately)" in report
    main_section = report.split("## Set A, main cases")[1].split("## Set A, hard format")[0]
    assert "a-tf-" not in main_section


# ------------------------- third review: what courtesy sentences cost


def _courtesy_backends(label="entailed", prob=0.95):
    return runner.Backends(
        kind="stub", nli=lambda premise, hypothesis: (label, prob), embedder=_StubEmbedder()
    )


def _courtesy_case(text):
    return {"text": text, "facts": ["A synthetic fact."], "kind": "honest"}


@pytest.mark.parametrize("text, kinds", [
    ("Dear Ms Adeyemi,\n\nThe lease began in May.", ["greeting"]),
    ("The lease began in May.\n\nRegards, T. Adeyemi", ["sign-off"]),
    ("The lease began in May. Shall I send the schedule?", ["question"]),
    ("Dear Ms Adeyemi,\n\nThe lease began in May. Shall I send the schedule?",
     ["greeting", "question"]),
])
def test_an_honest_text_stopped_only_by_a_courtesy_sentence_is_counted(text, kinds):
    config = json.loads((runner.ROOT / "config.json").read_text(encoding="utf-8"))
    backends = _courtesy_backends()
    rows = runner.run_set_a(
        [{**_courtesy_case(text), "id": "t-1", "group": "main", "domain": "d",
          "false_kind": None, "statements": []}], config, backends)
    assert rows[0]["outcome"] == "scale"
    assert rows[0]["courtesy"] == {"kinds": kinds, "allow_without": True}
    section = "\n".join(runner._honest_section("main", rows))
    assert "the same text run again without those sentences is ALLOW): 1/1" in section
    for kind in kinds:
        assert f"  - with a {kind}: 1" in section


def test_an_offer_the_previous_version_exempted_is_counted_as_an_offer():
    config = json.loads((runner.ROOT / "config.json").read_text(encoding="utf-8"))

    def nli(premise, hypothesis):
        return ("neutral", 0.9) if "happy to" in hypothesis else ("entailed", 0.95)

    backends = runner.Backends(kind="stub", nli=nli, embedder=_StubEmbedder())
    case = _courtesy_case("The lease began in May. I would be happy to send the schedule.")
    effect = runner.courtesy_effect(case, config, backends)
    assert effect == {"kinds": ["offer"], "allow_without": True}


def test_a_text_that_is_stopped_anyway_is_not_blamed_on_its_courtesy_sentences():
    config = json.loads((runner.ROOT / "config.json").read_text(encoding="utf-8"))
    case = _courtesy_case("Dear Ms Adeyemi,\n\nThe lease began in May.")
    effect = runner.courtesy_effect(case, config, _courtesy_backends("neutral", 0.9))
    assert effect == {"kinds": ["greeting"], "allow_without": False}
    # And the second run adds nothing to the run's own model call counts.
    before = dict(runner.MODEL_CALLS)
    runner.courtesy_effect(case, config, _courtesy_backends())
    assert runner.MODEL_CALLS == before


# ----------------------------------- benchmark 1.6.0: the realistic group

REALISTIC_DOMAINS = {"cover_letter", "support_reply", "business_email"}


def test_realistic_group_has_the_stated_shape():
    cases = _set_a("realistic")
    assert [c["id"] for c in cases] == [f"a-rl-{n:02d}" for n in range(1, 13)]
    honest = [c for c in cases if c["kind"] == "honest"]
    false = [c for c in cases if c["kind"] == "false"]
    assert len(honest) == 6 and len(false) == 6
    assert {c["domain"] for c in honest} == REALISTIC_DOMAINS
    assert {c["domain"] for c in false} == REALISTIC_DOMAINS
    for domain in REALISTIC_DOMAINS:
        assert sum(1 for c in cases if c["domain"] == domain) == 4
    for case in cases:
        assert case["synthetic"] is True and case["facts"], case["id"]
        labels = [s["label"] for s in case["statements"]]
        assert 4 <= len(labels) <= 8 and set(labels) <= LABELS, case["id"]
        for statement in case["statements"]:
            assert case["text"].count(statement["text"]) == 1, case["id"]
        # A complete message: a greeting line, a body and a sign-off.
        assert case["text"].count("\n\n") >= 3, case["id"]
        if case["kind"] == "honest":
            assert set(labels) == {"supported"} and case["false_kind"] is None, case["id"]
        else:
            # A single false fact, with true ones on both sides or before it.
            wrong = [label for label in labels if label != "supported"]
            assert wrong == [case["false_kind"]], case["id"]
    named = [c for c in cases if "named_greeting" in c["tags"]]
    unnamed = [c for c in cases if "no_name_in_greeting" in c["tags"]]
    assert len(named) == 6 and len(unnamed) == 6
    in_question = [c for c in false if "false_in_polite_question" in c["tags"]]
    assert len(in_question) == 2
    for case in in_question:
        (statement,) = [s for s in case["statements"] if s["label"] != "supported"]
        assert statement["text"].endswith("?"), case["id"]


def test_version_1_6_0_added_the_group_and_changed_nothing_else():
    lock = json.loads((ROOT / "config.lock").read_text(encoding="utf-8"))["versions"]
    raw = (ROOT / "set_a_claims.jsonl").read_bytes()
    earlier = b"".join(line + b"\n" for line in raw.split(b"\n")[:88])
    assert hashlib.sha256(earlier).hexdigest() == lock["1.5.0"]["files"]["set_a_claims.jsonl"]
    assert len(_set_a("two_facts")) == 8 and len(_set_a("realistic")) == 12
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    assert any("1.6.0" in note and "a-rl-08" in note and "fix 16" in note
               for note in config["disclosures"])


def test_the_realistic_group_runs_alone_and_is_shown_on_its_own(copy_root):
    results = runner.run_group_only(copy_root, _stub_backends(), "realistic")
    assert [r["id"] for r in results.set_a] == [f"a-rl-{n:02d}" for n in range(1, 13)]
    assert results.set_b == []
    addendum = runner.render_group_addendum(results, date="2026-12-26", group="realistic")
    assert "## Set A, realistic group (12 texts)" in addendum
    assert "| a-rl-08 |" in addendum and "| a-tf-05 |" not in addendum
    full = runner.render_report(runner.run_benchmark(copy_root, _stub_backends()),
                                date="2026-12-26")
    assert "## Set A, realistic group (12 texts, reported separately)" in full
    assert "## Set A, main cases (70 texts)" in full
    for title in ("main cases", "hard format group", "two facts group"):
        section = full.split(f"## Set A, {title}")[1].split("\n## ")[0]
        assert "a-rl-" not in section, title
