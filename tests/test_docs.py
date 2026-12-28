"""The release documents say only what is so: every code block in the
README is run or checked, every link resolves, and the results table is
the recorded report's, cell for cell."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from decision_governor import Decision
from decision_governor.checks import _models

REPO = Path(__file__).resolve().parent.parent
README = REPO / "README.md"
NEW_DOCS = ["README.md", "docs/errata.md", "docs/roadmap.md", "docs/concepts.md",
            "docs/audit-guide.md", "docs/upgrading-to-0.2.md"]
REPORT = REPO / "benchmarks" / "v1" / "report-2026-12-26-v0.1.0-vs-current-heldout.md"
_FENCE = re.compile(r"^```(\w*)\n(.*?)^```", re.DOTALL | re.MULTILINE)
_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
_RATE = r"(?:\d+/\d+ = \d\.\d{3} \(95% exact CI \d\.\d{3} to \d\.\d{3}\)|undefined \(0 cases, no rate and no interval\))"


def _project() -> dict[str, object]:
    """Name, version and extras from pyproject.toml, read without tomllib
    (the suite runs on Python 3.10, which does not have it)."""
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    project = text.split("[project]", 1)[1]
    extras = project.split("[project.optional-dependencies]", 1)[1].split("\n[", 1)[0]
    return {
        "name": re.search(r'^name = "([^"]+)"', project, re.MULTILINE).group(1),
        "version": re.search(r'^version = "([^"]+)"', project, re.MULTILINE).group(1),
        "extras": set(re.findall(r"^(\w+) = \[", extras, re.MULTILINE)),
    }


def _readme() -> str:
    return README.read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    start = text.index(f"## {heading}\n")
    following = re.search(r"^## ", text[start + 3:], re.MULTILINE)
    return text[start:start + 3 + following.start()] if following else text[start:]


def _anchor(heading: str) -> str:
    kept = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return kept.replace(" ", "-")


def _anchors(text: str) -> set[str]:
    return {_anchor(m.group(1)) for m in re.finditer(r"^#{1,6} (.+)$", text, re.MULTILINE)}


# ------------------------------------------------------------ code blocks


def test_every_code_block_in_the_readme_is_of_a_kind_a_test_covers():
    kinds = [kind for kind, _ in _FENCE.findall(_readme())]
    # text: the verdict words. console: two installs and the audit round
    # trip. python: the two quickstart parts and the settings block.
    # mermaid: a diagram, not code.
    assert sorted(kinds) == sorted(
        ["text", "console", "mermaid", "python", "console", "python", "python", "console"]
    )


def test_the_verdict_block_names_the_three_decisions_in_order():
    (block,) = [body for kind, body in _FENCE.findall(_readme()) if kind == "text"]
    assert [line.split()[0].lower() for line in block.strip().splitlines()] == [
        decision.value for decision in (Decision.ALLOW, Decision.SCALE, Decision.ABSTAIN)
    ]


def test_the_install_commands_name_this_package_and_an_extra_it_has():
    project = _project()
    commands = [
        line for kind, body in _FENCE.findall(_readme()) if kind == "console"
        for line in body.splitlines() if line.startswith("$ pip install")
    ]
    assert commands == ["$ pip install decision-governor", '$ pip install "decision-governor[llm]"']
    assert project["name"] == "decision-governor"
    assert "llm" in project["extras"]
    # The first is run for real against the built wheel by the release
    # smoke test (tests/test_packaging.py builds the same wheel).


def test_the_audit_console_block_is_the_only_other_console_block():
    consoles = [body for kind, body in _FENCE.findall(_readme()) if kind == "console"]
    others = [body for body in consoles if "pip install" not in body]
    assert len(others) == 1 and others[0].startswith("$ governor audit export")
    # Run line for line by test_readme.py::test_audit_round_trip_block_is_the_real_cli_output.


def test_the_settings_block_runs_and_sets_what_the_text_says(monkeypatch):
    monkeypatch.setattr(_models, "load", lambda name: object())
    text = _section(_readme(), "How claims are judged")
    (block,) = [body for kind, body in _FENCE.findall(text) if kind == "python"]
    namespace: dict[str, object] = {"__name__": "__readme__"}
    exec(compile(block, "README.md::settings", "exec"), namespace)  # noqa: S102
    from decision_governor import ThresholdPolicy
    from decision_governor.checks import ClaimsSupported, claims

    assert namespace["strict_claims"].not_found == "abstain"
    assert namespace["policy"].min_confidence == 0.9
    # What the text beside the block says about the defaults.
    assert ClaimsSupported().not_found == "scale"
    assert ThresholdPolicy().min_confidence == 0.8
    assert "0.8 by default" in text and "143 phrases" in text
    assert len(claims.NON_FACTUAL_PHRASES) == 143
    assert claims.WEIGHTS["neutral"] == 0.6 and "0.6 of the" in block


def test_the_python_blocks_are_the_three_that_are_run():
    blocks = [body for kind, body in _FENCE.findall(_readme()) if kind == "python"]
    assert len(blocks) == 3
    quickstart = _section(_readme(), "Quickstart")
    assert blocks[0] in quickstart and blocks[1] in quickstart
    # blocks[0] and blocks[1] are run by tests/test_readme.py.


# ------------------------------------------------------------------ links


@pytest.mark.parametrize("name", NEW_DOCS)
def test_every_relative_link_resolves(name):
    path = REPO / name
    text = path.read_text(encoding="utf-8")
    for target in _LINK.findall(text):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        file_part, _, anchor = target.partition("#")
        linked = path if not file_part else (path.parent / file_part)
        assert linked.exists(), f"{name}: {target} does not exist"
        if anchor:
            assert linked.is_file()
            assert anchor in _anchors(linked.read_text(encoding="utf-8")), f"{name}: {target}"


def test_the_badges_point_at_live_pages_not_fixed_pictures():
    text = _readme()
    assert "actions/workflows/ci.yml/badge.svg" in text
    assert (REPO / ".github" / "workflows" / "ci.yml").is_file()
    assert "CI-passing-brightgreen" not in text and "../../actions" not in text
    assert "](LICENSE)" not in text and (REPO / "LICENSE.md").is_file()


# ---------------------------------------------------------------- wording


def test_the_readme_has_no_pre_release_wording_or_old_ship_date():
    text = _readme().lower()
    for phrase in ("pre-release", "prerelease", "august 8", "ships august", "0.2.0.dev0",
                   "install for testing", "development line"):
        assert phrase not in text, phrase
    assert _project()["version"] == "0.2.0" and "Version 0.2.0" in _readme()


@pytest.mark.parametrize("name", NEW_DOCS)
def test_no_new_document_calls_a_result_caught_or_uses_an_em_dash(name):
    text = (REPO / name).read_text(encoding="utf-8")
    assert "\u2014" not in text, name
    assert not re.search(r"\b(?:caught|catch(?:es|ing)?)\b", text, re.IGNORECASE), name
    assert "tamper-proof" not in text.lower()


def test_the_readme_says_what_stops_and_what_goes_to_a_person():
    text = " ".join(_section(_readme(), "How claims are judged").split())
    assert "it is stopped" in text and "it goes to a person" in text
    assert "It is never allowed" in text
    assert 'ClaimsSupported(not_found="abstain")' in text
    assert "min_confidence=0.0" in text and "not calibrated" in text


def test_the_limits_section_states_each_limit():
    text = " ".join(_section(_readme(), "Limits").split()).lower()
    for phrase in (
        "synthetic", "small samples", "not calibrated",
        "realistic group was seen before", "usually go to a person",
        "inside questions or plain requests are not tested",
        "two facts is tested as one", "no timeout",
        "cannot certify a page", "vouch for themselves", "not signatures",
    ):
        assert phrase in text, phrase


# ---------------------------------------------------------------- results


def test_every_results_cell_is_the_recorded_report_s():
    section = _section(_readme(), "Results")
    report = REPORT.read_text(encoding="utf-8")
    groups = {
        "Held-out file, 20 texts": "## Held-out file (20 texts)",
        "Main cases, 70 texts": "## Set A, main cases (70 texts)",
        "Hard format group, 10 texts": "## Set A, hard format group (10 texts)",
        "Two facts group, 8 texts": "## Set A, two facts group (8 texts)",
        "Realistic group, 12 texts": "## Set A, realistic group (12 texts)",
    }
    titles = re.findall(r"^\*\*(.+?)\*\*$", section, re.MULTILINE)
    assert titles == list(groups), "held-out first, then every group"
    checked = 0
    for title, heading in groups.items():
        table = section.split(f"**{title}**", 1)[1].split("\n\n**", 1)[0]
        recorded = report.split(heading, 1)[1].split("\n## ", 1)[0]
        rows = [line for line in table.splitlines() if re.match(r"\| (?:Honest|False),", line)]
        assert len(rows) == 6, title
        for row in rows:
            label, old, new = [cell.strip() for cell in row.strip("|").split("|")]
            kind, verdict = label.split(", ")
            assert re.fullmatch(_RATE, old) and re.fullmatch(_RATE, new), row
            assert f"| {kind.lower()} texts: {verdict} | {old} | {new} |" in recorded, row
            checked += 2
        (full,) = [line for line in table.splitlines() if "every statement checked" in line]
        _, old, new = [cell.strip() for cell in full.strip("|").split("|")]
        assert f"- v0.1.0: honest ALLOWs with every statement checked: {old}." in recorded
        assert f"- current: honest ALLOWs with every statement checked: {new}." in recorded
        checked += 2
    assert checked == 70
    # No pooled figure: no percentage, and no rate outside the tables.
    assert "%" not in re.sub(r"95% exact", "", section).replace("(Clopper-Pearson) 95%", "")
    prose = "\n".join(line for line in section.splitlines() if not line.startswith("|"))
    assert not re.search(r"\d+/\d+", prose)
    assert "cannot serve as a held-out test again" in section
    assert "was seen before" in section


def test_the_0_2_0_cells_for_the_set_a_groups_equal_the_run_on_the_release_code():
    """The held-out file cannot be run again, so its cells rest on the one
    recorded run. The other four groups were run again on the release
    commit: every v0.2.0 cell in the README is recomputed here from that
    run's per-case table."""
    from benchmarks.v1.stats import fmt_rate

    final = (REPO / "benchmarks" / "v1" / "report-2026-12-27-ac5a7ac.md").read_text(
        encoding="utf-8")
    assert "- library version: 0.2.0\n" in final and "- working tree: clean" in final
    assert "report-2026-12-27-ac5a7ac.md" in _section(_readme(), "Results")
    cases = []
    for line in final.split("## Per-case results, Set A", 1)[1].splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) > 7 and cells[1].startswith("a-"):
            cases.append((cells[2], "honest" if cells[4] == "honest" else "false",
                          cells[6], cells[7]))
    assert len(cases) == 100
    section = _section(_readme(), "Results")
    titles = {"main": "Main cases, 70 texts", "hard_format": "Hard format group, 10 texts",
              "two_facts": "Two facts group, 8 texts", "realistic": "Realistic group, 12 texts"}
    compared = 0
    for group, title in titles.items():
        table = section.split(f"**{title}**", 1)[1].split("\n\n**", 1)[0]

        def shown(label, table=table):
            (row,) = [line for line in table.splitlines() if line.startswith(f"| {label} |")]
            return [cell.strip() for cell in row.strip("|").split("|")][2]

        for kind in ("honest", "false"):
            of_kind = [case for case in cases if case[0] == group and case[1] == kind]
            for verdict in ("allow", "scale", "abstain"):
                count = sum(case[2] == verdict for case in of_kind)
                assert shown(f"{kind.capitalize()}, {verdict.upper()}") == \
                    fmt_rate(count, len(of_kind)), (group, kind, verdict)
                compared += 1
        allowed = [case for case in cases
                   if case[0] == group and case[1] == "honest" and case[2] == "allow"]
        full = [case for case in allowed if len(set(case[3].split("/"))) == 1]
        assert shown("Honest ALLOWs with every statement checked") == \
            fmt_rate(len(full), len(allowed)), group
        compared += 1
    assert compared == 28


# ------------------------------------------------------------ other documents


def test_the_errata_cover_the_named_sections_and_never_edit_the_report():
    text = (REPO / "docs" / "errata.md").read_text(encoding="utf-8")
    for needle in ("Section 9.3", "Section 9.4", "never authorizes on evidence about input",
                   "errs toward", "MAP-1.5", "tamper-evident", "stored only as a digest",
                   "can only make a", "recompute it"):
        assert needle in " ".join(text.split()), needle
    assert text.count("**Said.**") == text.count("**True.**") == text.count("**Found.**") \
        == text.count("**Changed.**") == 7
    assert "archived and is not edited" in " ".join(text.split())


def test_the_guides_name_only_command_line_options_that_exist():
    from decision_governor.instrumentation import cli

    source = Path(cli.__file__).read_text(encoding="utf-8")
    for name in ("docs/audit-guide.md", "docs/upgrading-to-0.2.md", "README.md"):
        text = (REPO / name).read_text(encoding="utf-8")
        for option in set(re.findall(r"(?<![\w-])--[a-z][a-z-]+", text)) - {"--fail-on"}:
            assert f'"{option}"' in source, f"{name} names {option}"


def test_the_upgrade_guide_names_each_change_a_user_must_act_on():
    text = " ".join((REPO / "docs" / "upgrading-to-0.2.md").read_text(encoding="utf-8").split())
    for needle in ("more SCALE", "min_confidence", "0.8", 'not_found="scale"', "--replace",
                   "INCOMPLETE", "exit 3", "What a custom check must do", "assessment",
                   "sensitive_terms()", "MAP-1.5", "contain the costs", "ExportRefused"):
        assert needle in text, needle


def test_the_roadmap_says_what_v0_3_holds_and_that_the_pilot_did_not_run():
    text = " ".join((REPO / "docs" / "roadmap.md").read_text(encoding="utf-8").split())
    for needle in ("Separate facts in one sentence", "Facts inside questions", "policy checker",
                   "Intervals everywhere", "Async evaluation and timeouts", "new held-out set",
                   "October 2026 did not run"):
        assert needle in text, needle


# ------------------------------- corrections made before the release


def _per_case(report: str) -> dict[str, tuple[str, ...]]:
    found: dict[str, tuple[str, ...]] = {}
    for line in report.split("## Per-case results, Set A", 1)[1].splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) > 7 and cells[1].startswith("a-"):
            found[cells[1]] = (cells[6], cells[7], cells[8])
    set_b = report.split("## Set B, unassessed content", 1)[1].split("## Per-case results", 1)[0]
    for line in set_b.splitlines():
        cells = [cell.strip() for cell in line.split("|")]
        if len(cells) > 6 and re.fullmatch(r"b-\d+", cells[1]):
            found[cells[1]] = (cells[5], cells[6])
    return found


def test_the_newest_model_libraries_gave_the_same_verdict_for_every_case():
    folder = REPO / "benchmarks" / "v1"
    recorded = (folder / "report-2026-12-26-768b484.md").read_text(encoding="utf-8")
    newest = (folder / "report-2026-12-26-newest-libraries.md").read_text(encoding="utf-8")
    old, new = _per_case(recorded), _per_case(newest)
    assert len(old) == len(new) == 115 and old == new
    assert not [case for case in new if case.startswith("ho-")]       # the held-out file was not run
    section = _section(_readme(), "Results")
    for report, packages in ((recorded, ("torch", "transformers", "sentence-transformers")),
                             (newest, ("torch", "transformers", "sentence-transformers"))):
        for package in packages:
            version = re.search(rf"^- {package}: (\S+)$", report, re.MULTILINE).group(1)
            assert f"{package} {version}" in section, (package, version)
    assert "report-2026-12-26-newest-libraries.md" in section
    assert "every verdict was the same" in section


def test_the_false_statement_was_never_checked_in_every_group_as_the_readme_says():
    report = REPORT.read_text(encoding="utf-8")
    counts = re.findall(
        r"false texts allowed whose false statement was never checked: (\d+)/(\d+) =", report)
    assert counts == [("8", "8"), ("23", "23"), ("4", "4"), ("3", "3"), ("1", "1")]
    assert "8 of 8, 23 of 23, 4 of 4, 3 of 3 and 1 of 1" in _section(_readme(), "Results")


def test_six_known_defects_are_listed_wherever_they_are_counted():
    readme = _readme()
    assert readme.count("six known defects") == 2 and "five known defects" not in readme
    security = _section(readme, "Security")
    assert len(re.findall(r"^\d\. ", security, re.MULTILINE)) == 6
    assert "lower confidence could loosen a verdict" in security
    assert "silently replaced the first" in security
    changelog = " ".join((REPO / "CHANGELOG.md").read_text(encoding="utf-8").split())
    assert "Version 0.1.0 has six defects" in changelog
    for name in NEW_DOCS + ["CHANGELOG.md"]:
        text = (REPO / name).read_text(encoding="utf-8")
        assert not re.search(r"\b(?:four|five) (?:known )?defects\b", text), name


def test_the_one_setting_that_relaxes_a_rule_is_stated_where_the_rule_is():
    readme = " ".join(_readme().split())
    assert "cannot sit beside an `ALLOW`. There is one stated exception" in readme
    assert "no flag that relaxes the composition rules, with one stated exception: " \
           "`min_confidence=0.0`" in readme
    assert "min_confidence=0.0" in (REPO / "docs" / "concepts.md").read_text(encoding="utf-8")


def test_the_errata_date_each_fault_and_keep_measurement_apart():
    text = " ".join((REPO / "docs" / "errata.md").read_text(encoding="utf-8").split())
    assert "All of these were found on 2026-12-26" not in text
    assert "section 9.4 was known by 2026-12-22" in text
    assert "section 9.3, the low-confidence fault and the NIST label were known by 2026-12-23" \
        in text
    assert text.count("**Found.** Known by 2026-12-23.") == 3
    assert text.count("**Found.** Known by 2026-12-22.") == 1
    assert text.count("**Found.** 2026-12-26.") == 3
    assert text.count("Measured on the benchmark later, on 2026-12-26") == 3


def test_the_readme_says_how_the_cases_were_made_and_what_changed_after_the_held_out_run():
    readme = " ".join(_readme().split())
    assert ("The cases were written and labelled as part of this project, "
            "not by an independent party.") in readme
    assert "correcting one case before use, and a sample of the others" in readme
    assert "labelled by one person" not in readme
    assert ("**The held-out file** was not run until the claims check was finished. "
            "Its labels were reviewed while the fixes were being planned, "
            "so it is not a fully independent test.") in readme
    for commit in ("928b185", "c4f4763", "0645aa4", "6d9d704", "768b484", "ac5a7ac"):
        assert f"`{commit}`" in readme, commit
    assert "`ac5a7ac` is the last commit that changes library code" in readme
    assert "FastAPI integration" in readme and "FastAPI middleware" not in readme
    assert "run or checked by the test suite" in readme
    assert "Do not name a check `__gate__`" in readme
    assert "__gate__" in (REPO / "docs" / "roadmap.md").read_text(encoding="utf-8")
