"""Docs equal code: the README's own code blocks, executed.

The quickstart is the first thing a stranger runs. These tests execute the
block *extracted from README.md itself*, so the file can never drift from
the library: change one without the other and this fails.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from decision_governor import GateResult, Governor, gate
from decision_governor.core.types import CheckResult, Decision

README = Path(__file__).resolve().parent.parent / "README.md"

_PYTHON_BLOCK = re.compile(r"^```python\n(.*?)^```", re.DOTALL | re.MULTILINE)


def _quickstart_blocks() -> list[str]:
    """The python blocks in the Quickstart section, in document order."""
    text = README.read_text(encoding="utf-8")
    start = text.index("## Quickstart")
    end = text.index("## Why this exists", start)
    return _PYTHON_BLOCK.findall(text[start:end])


def test_readme_has_the_two_quickstart_blocks():
    # Guards the extraction itself: if the section is restructured, the
    # tests below must be re-pointed rather than silently passing on
    # whatever block happens to be first.
    assert len(_quickstart_blocks()) == 2


def test_quickstart_runs_verbatim_on_a_base_install(tmp_path, monkeypatch):
    """Part 1 must run as printed, with no model extras installed.

    It writes decisions.db to the working directory, so run it in tmp_path.
    """
    block = _quickstart_blocks()[0]
    assert "ClaimsSupported" not in block, (
        "the base-install quickstart must not use a check that needs the "
        "[llm] extra; model-backed checks belong in Part 2"
    )

    monkeypatch.chdir(tmp_path)
    namespace: dict[str, object] = {"__name__": "__readme__"}
    # Running the README's own block, rather than a copy of it, is the point:
    # a copy can drift, and the drift is exactly what this guards against.
    exec(compile(block, "README.md::quickstart", "exec"), namespace)  # noqa: S102

    result = namespace["result"]
    assert isinstance(result, GateResult)
    # Clean text through a deterministic check: ALLOW is reachable, and the
    # printed branch in the README is the one a reader actually sees.
    assert result.decision is Decision.ALLOW
    assert result.reasons == []
    assert (tmp_path / "decisions.db").exists()


def test_quickstart_part_two_block_is_valid_python():
    """Part 2 needs the [llm] extra to run, but must never be malformed."""
    block = _quickstart_blocks()[1]
    compile(block, "README.md::quickstart-part-2", "exec")


def test_quickstart_part_two_runs_and_returns_scale(tmp_path, monkeypatch):
    """Part 2 as printed, after Part 1 (it reuses DemoLLM).

    No claim is recognised in the example summary, so claims_supported
    assessed nothing and the gate must not ALLOW (Amendment 3). No model is
    loaded on this path, so the block runs without the [llm] extra.
    """
    monkeypatch.chdir(tmp_path)
    namespace: dict[str, object] = {"__name__": "__readme__"}
    part_one, part_two = _quickstart_blocks()
    exec(compile(part_one, "README.md::quickstart", "exec"), namespace)  # noqa: S102
    exec(compile(part_two, "README.md::quickstart-part-2", "exec"), namespace)  # noqa: S102

    result = namespace["result"]
    assert isinstance(result, GateResult)
    assert result.decision is Decision.SCALE
    assert result.verdict.decided_by == "not_assessed"
    assert any(line.startswith("claims_supported -> not_assessed") for line in result.reasons)
    # The prose around the block says what the block does.
    text = README.read_text(encoding="utf-8")
    part_two_prose = text[text.index("### Part 2"):text.index("## Why this exists")]
    assert "returns `SCALE`" in part_two_prose and "not caught" in part_two_prose


def test_facts_receives_the_wrapped_calls_kwargs():
    """The contract Part 2 documents: `facts` is handed kwargs, not the
    evaluation context. Naming its parameter `ctx` once led readers to
    index it as the full context; this locks the real shape."""
    seen: dict[str, object] = {}

    class Recorder:
        name = "recorder"
        deterministic = True

        def run(self, output, context):
            seen.update(context)
            return CheckResult(score=0.0, confidence=1.0)

    gov = Governor()
    gov.register(Recorder())

    @gate(gov, checks=["recorder"], facts=lambda kwargs: kwargs["source_document"])
    def summarize(llm, source_document: str) -> str:
        return f"Summary: {source_document}"

    result = summarize(object(), source_document="ground truth")

    assert result.decision is Decision.ALLOW
    assert seen["gate"] == "summarize"
    assert seen["kwargs"] == {"source_document": "ground truth"}
    assert seen["facts"] == "ground truth"


def test_fact_source_passed_positionally_is_not_visible_to_facts():
    """The flip side of that contract, stated so it stays intentional:
    positional arguments never reach `facts`. The README passes the fact
    source by keyword for exactly this reason."""
    gov = Governor()

    class Clean:
        name = "clean"
        deterministic = True

        def run(self, output, context):
            return CheckResult(score=0.0, confidence=1.0)

    gov.register(Clean())

    @gate(gov, checks=["clean"], facts=lambda kwargs: kwargs["source_document"])
    def summarize(source_document: str) -> str:
        return f"Summary: {source_document}"

    with pytest.raises(KeyError):
        summarize("passed positionally")


def test_audit_round_trip_block_is_the_real_cli_output(tmp_path, capsys):
    """The README's audit console block, line for line, against a real
    export and verify. Only the record count and the folder differ."""
    import re

    from decision_governor import Governor
    from decision_governor.checks import register_default_checks
    from decision_governor.instrumentation import SQLiteSink
    from decision_governor.instrumentation.cli import main as cli_main

    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
    block = readme.split("## The audit round-trip")[1].split("```console\n")[1].split("```")[0]
    shown = block.strip().splitlines()
    assert shown[0] == "$ governor audit export --db decisions.db -o q3_bundle"
    assert shown[2] == "$ governor audit verify q3_bundle"

    db = tmp_path / "decisions.db"
    gov = Governor(log=SQLiteSink(db), deployment="readme")
    register_default_checks(gov)
    for index in range(3):
        gov.evaluate(f"A clean synthetic sentence, number {index}.", {"gate": "g"})
    out = tmp_path / "q3_bundle"
    assert cli_main(["audit", "export", "--db", str(db), "-o", str(out)]) == 0
    exported = capsys.readouterr().out.strip().splitlines()
    assert cli_main(["audit", "verify", str(out)]) == 0
    verified = capsys.readouterr().out.strip().splitlines()

    assert [line.replace(str(out), "q3_bundle") for line in exported] == [shown[1]]
    assert [re.sub(r"\b3\b", "1847", line) for line in verified] == shown[3:]
