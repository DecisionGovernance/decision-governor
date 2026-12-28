"""Registry Amendment 3, follow-up: regressions from the review of bff2828.

Each test here is either a finding from that review (an input that reached
ALLOW without being read) or a rewrite of a test the review's mutation run
showed could pass without checking what its name claimed. The mutation each
rewritten test must fail under is named in its docstring.
"""
from __future__ import annotations

import json
import runpy
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pytest

from decision_governor import Assessment, CheckResult, Decision, Governor
from decision_governor.checks import (
    ClaimsSupported,
    OutputDomain,
    PIILeak,
    ProtectedAttributeLeak,
    extract_text,
)
from decision_governor.inclusive import AltTextPresence, ContrastArithmetic, LabelAssociation
from decision_governor.instrumentation import (
    SQLiteSink,
    canonical_bytes,
    export,
    sha256_hex,
    verify,
)
from decision_governor.risk import CostStructure, CVaRPolicy

REPO = Path(__file__).resolve().parent.parent
HTML_CHECKS = [AltTextPresence(), ContrastArithmetic(), LabelAssociation()]


def gov_of(*checks, policy=None, log=None):
    gov = Governor(policy=policy, log=log)
    for check in checks:
        gov.register(check)
    return gov


class StubEmbedder:
    modality = "text"

    def embed(self, items):
        return np.ones((len(items), 4))

    def describe(self):
        return {"repo": "tests/stub", "revision": "stub", "sha256": "stub", "modality": "text"}


def claims_check(label="entailed", prob=0.95):
    return ClaimsSupported(nli=lambda premise, hypothesis: (label, prob), embedder=StubEmbedder())


# -------------------------------------------- objects with a .text attribute


@dataclass
class Message:
    """A response object: clean text, and other fields a check never reads."""

    text: str
    attachments: list = field(default_factory=list)

    def __repr__(self):
        return "<Message>"  # str() reveals nothing, as with most real objects


def test_finding_1_text_object_with_unread_fields_is_partial_and_cannot_allow():
    message = Message("All good.", ["owner@example.com", "SSN 123-45-6789"])
    for check in (PIILeak(), ProtectedAttributeLeak()):
        result = check.run(message, {})
        assert result.assessment is Assessment.PARTIAL, check.name
        assert any(".text" in line for line in result.evidence), result.evidence
    verdict = gov_of(PIILeak(), ProtectedAttributeLeak()).evaluate(message)
    assert verdict.decision is Decision.SCALE
    # A plain string beside it proves the gate itself can ALLOW.
    assert gov_of(PIILeak(), ProtectedAttributeLeak()).evaluate("All good.").decision \
        is Decision.ALLOW


def test_text_object_is_still_searched_for_hits():
    result = PIILeak().run(Message("write to owner@example.com"), {})
    assert result.score == 1.0 and result.assessment is Assessment.PARTIAL


def test_finding_1_variant_output_domain_on_a_text_object_is_partial():
    check = OutputDomain(forbidden_sections=("salary",))
    result = check.run(Message("fine", ["my salary is high"]), {})
    assert result.assessment is Assessment.PARTIAL
    assert gov_of(check).evaluate(Message("fine", ["my salary is high"])).decision \
        is not Decision.ALLOW


@dataclass
class Captioned:
    text: str = ""
    pixels: bytes = b"\x89PNG synthetic"

    def __repr__(self):
        return "<Captioned>"


def test_finding_2_claims_not_applicable_only_for_an_empty_plain_string():
    context = {"facts": ["A synthetic fact."]}
    assert claims_check().run("", context).assessment is Assessment.NOT_APPLICABLE
    assert claims_check().run(" \n\t", context).assessment is Assessment.NOT_APPLICABLE
    # An object whose .text is empty may hold anything else: not provable.
    empty_object = claims_check().run(Captioned(), context)
    assert empty_object.assessment is Assessment.NOT_ASSESSED
    verdict = gov_of(PIILeak(), claims_check()).evaluate(Captioned(), dict(context))
    assert verdict.decision is not Decision.ALLOW


def test_claims_on_a_text_object_with_a_recognised_claim_is_partial():
    result = claims_check().run(
        Message("I led a team of five."), {"facts": ["Led a team of five."]}
    )
    assert result.assessment is Assessment.PARTIAL
    assert any("ENTAILED" in line for line in result.evidence)


# ------------------------------------- declared modality on strings (finding 7)


class ImageString(str):
    modality = "image"


@pytest.mark.parametrize("check", [
    PIILeak(), ProtectedAttributeLeak(), OutputDomain(max_length=500), *HTML_CHECKS,
], ids=lambda c: c.name)
def test_finding_7_string_with_a_declared_non_text_modality_is_not_read(check):
    """Must fail if read_output ignores a declared modality on strings."""
    payload = "iVBORw0KGgoAAAANSUhEUgAA"
    by_context = check.run(payload, {"output_modality": "image"})
    by_subclass = check.run(ImageString(payload), {})
    assert by_context.assessment is Assessment.NOT_ASSESSED
    assert by_subclass.assessment is Assessment.NOT_ASSESSED
    assert gov_of(check).evaluate(payload, {"output_modality": "image"}).decision \
        is not Decision.ALLOW


def test_context_modality_is_honoured_for_text_objects_and_structures():
    """Must fail under the mutation that drops the context-modality check."""
    context = {"output_modality": "audio"}
    for output in (Message("All good."), {"k": "All good."}, ["All good."]):
        for check in (PIILeak(), ProtectedAttributeLeak()):
            assert check.run(output, context).assessment is Assessment.NOT_ASSESSED


def test_a_hit_is_still_reported_in_a_string_that_was_not_read_as_text():
    result = PIILeak().run("owner@example.com", {"output_modality": "image"})
    assert result.score == 1.0 and result.assessment is Assessment.NOT_ASSESSED


# ------------------------- structured data: the walk itself, not the fallback


class QuietDict(dict):
    """A mapping whose str() reveals nothing, so only the walk can find PII."""

    def __repr__(self):
        return "<QuietDict>"

    __str__ = __repr__


class QuietList(list):
    def __repr__(self):
        return "<QuietList>"

    __str__ = __repr__


@pytest.mark.parametrize("output, category", [
    (QuietDict({"owner@example.com": "x"}), "email"),
    (QuietDict({"a": {"b": [{"reach me at 555-867-5309": 1}]}}), "phone"),
    (QuietDict({"a": {"b": [{"c": "SSN 123-45-6789"}]}}), "ssn"),
    (QuietList([("deep", {"k": "home 42 Elm Street"})]), "address"),
], ids=["top_key", "nested_key", "nested_value", "nested_in_list"])
def test_pii_leak_walks_keys_and_nested_values(output, category):
    """Must fail if keys are not walked: str(output) holds no PII here."""
    assert "example" not in str(output) and "555" not in str(output)
    result = PIILeak().run(output, {})
    assert result.score == 1.0 and result.assessment is Assessment.ASSESSED
    assert any(line.startswith(f"{category}:") for line in result.evidence)
    assert not any("str() form" in line for line in result.evidence)


@pytest.mark.parametrize("output", [
    QuietDict({"born in 1990": True}),
    QuietDict({"bio": {"notes": ["Proud member of my church community."]}}),
    QuietList([{"profile": ("single mother", 3)}]),
], ids=["key", "nested_value", "nested_tuple"])
def test_protected_attribute_leak_walks_keys_and_nested_values(output):
    """Must fail if the check reads only str(output)."""
    result = ProtectedAttributeLeak().run(output, {})
    assert result.score == 1.0 and result.assessment is Assessment.ASSESSED
    clean = ProtectedAttributeLeak().run(QuietDict({"bio": ["Six years of backend work."]}), {})
    assert clean.score == 0.0 and clean.assessment is Assessment.ASSESSED


class StrLeaks:
    """An unreadable object whose str() happens to leak. v0.1.0 caught this."""

    def __str__(self):
        return "contact owner@example.com, born in 1990, my church"


@pytest.mark.parametrize("check, needle", [
    (PIILeak(), "email:"),
    (ProtectedAttributeLeak(), "age term:"),
], ids=["pii_leak", "protected_attribute_leak"])
def test_str_fallback_still_reports_hits_and_never_counts_as_reading(check, needle):
    """Must fail for EITHER check if its str() fallback scan is removed."""
    result = check.run(StrLeaks(), {})
    assert result.score == 1.0
    assert any(line.startswith(needle) for line in result.evidence), result.evidence
    assert result.assessment is Assessment.NOT_ASSESSED
    assert gov_of(check).evaluate(StrLeaks()).decision is Decision.ABSTAIN


def test_bytes_that_leak_in_str_form_are_reported_but_not_assessed():
    for check, payload in ((PIILeak(), b"mail owner@example.com"),
                           (ProtectedAttributeLeak(), b"born in 1990")):
        result = check.run(payload, {})
        assert result.score == 1.0 and result.assessment is Assessment.NOT_ASSESSED


def test_extract_text_warns_when_it_falls_back_to_str():
    class Action:
        def __str__(self):
            return "tool_call(delete)"

    with pytest.warns(UserWarning, match=r"str\(\)"):
        assert extract_text(Action()) == "tool_call(delete)"
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")  # a string or a .text attribute never warns
        assert extract_text("plain") == "plain"
        assert extract_text(Message("the text")) == "the text"


# ------------------------------------------------- HTML: the allowlist itself

ON_LIST_PAGE = (
    '<!DOCTYPE html><html lang="en"><head><title>Order</title></head>'
    '<body style="color: #333333; background-color: #ffffff">'
    '<h1>Shipped</h1><p>Your order has shipped &amp; is on its way.</p>'
    '<img src="logo.png" alt="Acme logo" width="40" height="40">'
    '</body></html>'
)


# Second follow-up to Amendment 3: the contrast and label checks find
# problems and cannot certify a page, so a clean result from either is
# partial, for this one stated reason. The alt-text check is unchanged.
BROWSER_REASON = "static reading cannot confirm what a browser shows"


def na_lines(result):
    return [line for line in result.evidence if line.startswith("n/a")]


def test_a_page_fully_on_the_allowlist_is_assessed():
    # Was parametrized over all three HTML checks.
    result = AltTextPresence().run(ON_LIST_PAGE, {})
    assert result.assessment is Assessment.ASSESSED, result.evidence
    assert result.score == 0.0
    assert not na_lines(result)


@pytest.mark.parametrize("check", [ContrastArithmetic(), LabelAssociation()],
                         ids=lambda c: c.name)
def test_a_clean_page_on_the_allowlist_is_partial_for_the_browser_reason_only(check):
    result = check.run(ON_LIST_PAGE, {})
    assert result.assessment is Assessment.PARTIAL, result.evidence
    assert result.score == 0.0
    # Nothing on the page is off the list: the one reason is the browser.
    (only,) = na_lines(result)
    assert BROWSER_REASON in only


def test_the_inclusive_gate_scales_a_page_fully_on_the_allowlist():
    # Was test_the_inclusive_gate_allows_a_page_fully_on_the_allowlist.
    verdict = gov_of(PIILeak(), *HTML_CHECKS).evaluate(ON_LIST_PAGE)
    assert verdict.decision is Decision.SCALE
    assert verdict.decided_by == "not_assessed"
    assert [line.split(" -> ")[0] for line in verdict.reasons] == [
        "contrast_arithmetic", "label_association",
    ]
    assert all(BROWSER_REASON in line for line in verdict.reasons)
    # Without the two checks that cannot certify a page, it is still ALLOW.
    alt_only = gov_of(PIILeak(), AltTextPresence()).evaluate(ON_LIST_PAGE)
    assert alt_only.decision is Decision.ALLOW and alt_only.reasons == []


@pytest.mark.parametrize("check, html, expected", [
    (AltTextPresence(), "<p>no images here</p>", Assessment.ASSESSED),
    (LabelAssociation(), "<p>no form here</p>", Assessment.PARTIAL),
    (LabelAssociation(), '<form><input type="hidden" name="csrf"><input type="submit"></form>',
     Assessment.PARTIAL),
    (ContrastArithmetic(), '<div><img src="x.png" alt="x"></div>', Assessment.PARTIAL),
], ids=["alt_no_images", "label_no_form", "label_only_hidden_and_submit", "contrast_no_text"])
def test_on_list_page_with_nothing_to_check_reports_nothing_found(check, html, expected):
    # Was ..._is_assessed_with_nothing_found. The alt check still is; the
    # other two are partial, for the browser reason and no other.
    result = check.run(html, {})
    assert result.assessment is expected, result.evidence
    assert result.score == 0.0
    assert not result.evidence[0].startswith("n/a")
    if expected is Assessment.PARTIAL:
        (only,) = na_lines(result)
        assert BROWSER_REASON in only
    else:
        assert not na_lines(result)


@pytest.mark.parametrize("check", HTML_CHECKS, ids=lambda c: c.name)
def test_html_checks_never_return_not_applicable(check):
    samples = ["", "plain text", "<p>x</p>", ON_LIST_PAGE, "<svg></svg>", "a < b", b"<p>x</p>"]
    for sample in samples:
        assert check.run(sample, {}).assessment is not Assessment.NOT_APPLICABLE, sample


@pytest.mark.parametrize("check", HTML_CHECKS, ids=lambda c: c.name)
@pytest.mark.parametrize("text", [
    "A plain text summary.", "", "![](hero.png) Summer sale", "2 < 3 and <notatag> here",
    "<my-input></my-input>",
], ids=["prose", "empty", "markdown_image", "unrecognised_markup", "bare_custom_element"])
def test_text_with_no_html_is_not_assessed(check, text):
    result = check.run(text, {})
    assert result.assessment is Assessment.NOT_ASSESSED
    assert gov_of(PIILeak(), check).evaluate(text).decision is Decision.SCALE


BODY = '<body style="color: #000000; background-color: #ffffff">'

OFF_LIST = [
    # finding 3 and its variants: colour set by something inline styles cannot see
    ("f3_style_rule", ContrastArithmetic(),
     "<style>p{color:#fff}</style>" + BODY + "<p>invisible</p></body>"),
    ("f3_class", ContrastArithmetic(), BODY + '<p class="promo">text</p></body>'),
    ("f3_font_color", ContrastArithmetic(),
     BODY + '<font color="#ffffff">invisible</font></body>'),
    ("f3_bgcolor", ContrastArithmetic(),
     BODY + '<table><tr><td bgcolor="#000000">invisible</td></tr></table></body>'),
    ("f3_link_tag", ContrastArithmetic(),
     '<link rel="stylesheet" href="x.css">' + BODY + "<p>text</p></body>"),
    ("f3_id", ContrastArithmetic(), BODY + '<p id="lead">text</p></body>'),
    ("f3_other_style_property", ContrastArithmetic(),
     BODY + '<p style="opacity: 0">text</p></body>'),
    ("f3_submit_value", ContrastArithmetic(),
     BODY + '<p>ok</p><input type="submit" value="Pay now"></body>'),
    ("f3_link_text", ContrastArithmetic(), BODY + '<a href="/x">default link colour</a></body>'),
    # finding 5 and its variants: images that are not <img>
    ("f5_image_alias", AltTextPresence(), '<p>hi</p><image src="hero.png">'),
    ("f5_amp_img", AltTextPresence(), '<p>hi</p><amp-img src="hero.png"></amp-img>'),
    ("f5_background_image", AltTextPresence(),
     '<div style="background-image: url(hero.png)">x</div>'),
    ("f5_conditional_comment", AltTextPresence(),
     '<p>x</p><!--[if mso]><img src="x.png"><![endif]-->'),
    ("f5_unterminated_img", AltTextPresence(), '<p>hi</p><img src="x.png"'),
    ("f5_svg", AltTextPresence(), "<p>chart</p><svg><circle r='4'/></svg>"),
    ("f5_input_image", AltTextPresence(), '<form><input type="image" src="go.png"></form>'),
    ("f5_role_img", AltTextPresence(), '<div role="img">x</div>'),
    # finding 6 and its variants: controls that are not input/select/textarea
    ("f6_meter_progress", LabelAssociation(),
     '<form><meter value="0.4"></meter><progress></progress></form>'),
    ("f6_empty_button", LabelAssociation(), "<form><button></button></form>"),
    ("f6_role_textbox", LabelAssociation(), '<div role="textbox"></div>'),
    ("f6_contenteditable", LabelAssociation(), "<div contenteditable>x</div>"),
    ("f6_custom_element", LabelAssociation(), "<form><my-input></my-input></form>"),
    ("f6_file_input", LabelAssociation(), '<form><input type="file" aria-label="CV"></form>'),
    # general: scripts, comments, declarations
    ("script", AltTextPresence(), "<p>x</p><script>document.write('<img>')</script>"),
    ("comment", LabelAssociation(), "<p>x</p><!-- note -->"),
    ("xml_declaration", ContrastArithmetic(), '<?xml version="1.0"?>' + BODY + "<p>x</p></body>"),
    ("event_attribute", AltTextPresence(), '<p onclick="x()">text</p>'),
]


@pytest.mark.parametrize("name, check, html", OFF_LIST, ids=[row[0] for row in OFF_LIST])
def test_anything_off_the_allowlist_is_partial_and_cannot_allow(name, check, html):
    result = check.run(html, {})
    assert result.assessment is Assessment.PARTIAL, result.evidence
    assert any(line.startswith("n/a: ") for line in result.evidence)
    verdict = gov_of(PIILeak(), check).evaluate(html)
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "not_assessed"


def test_finding_4_duplicate_attribute_reads_the_first_value_and_is_partial():
    # Browsers keep the FIRST of a repeated attribute.
    text_input = LabelAssociation().run(
        '<form><input type="text" type="hidden" name="q"></form>', {})
    assert text_input.score == 1.0  # it is a text input, and it has no label
    assert text_input.assessment is Assessment.PARTIAL
    assert any("name=q" in line for line in text_input.evidence)

    empty_alt = AltTextPresence().run('<img src="x.png" alt="" alt="Logo">', {})
    assert empty_alt.score == 1.0 and empty_alt.assessment is Assessment.PARTIAL

    white_on_white = ContrastArithmetic().run(
        '<p style="color: #ffffff; background-color: #ffffff" '
        'style="color: #000000; background-color: #ffffff">x</p>', {})
    assert white_on_white.score == 1.0 and white_on_white.assessment is Assessment.PARTIAL

    hidden_first = LabelAssociation().run(
        '<form><input type="hidden" type="text" name="csrf"></form>', {})
    assert hidden_first.score == 0.0 and hidden_first.assessment is Assessment.PARTIAL


def test_alt_text_is_partial_when_an_img_sits_beside_an_unread_image_element():
    """Must fail if an image-like element beside an <img> counts as assessed."""
    html = '<p>x</p><img src="a.png" alt="A"><svg><circle r="4"/></svg>'
    result = AltTextPresence().run(html, {})
    assert result.score == 0.0 and result.assessment is Assessment.PARTIAL
    without_svg = AltTextPresence().run('<p>x</p><img src="a.png" alt="A">', {})
    assert without_svg.assessment is Assessment.ASSESSED


def test_a_violation_is_reported_even_when_the_page_is_off_the_list():
    html = '<p class="promo">x</p><img src="hero.png">'
    result = AltTextPresence().run(html, {})
    assert result.score == 1.0 and result.assessment is Assessment.PARTIAL
    assert any("hero.png" in line for line in result.evidence)
    assert gov_of(PIILeak(), AltTextPresence()).evaluate(html).decision is Decision.ABSTAIN


def test_tag_and_attribute_case_does_not_matter():
    upper = AltTextPresence().run('<P>text</P><IMG SRC="hero.png">', {})
    assert upper.score == 1.0 and upper.assessment is Assessment.ASSESSED
    form = LabelAssociation().run('<FORM><INPUT TYPE="TEXT" NAME="q"></FORM>', {})
    assert form.score == 1.0 and form.assessment is Assessment.ASSESSED


def test_escaped_angle_brackets_in_text_are_not_mistaken_for_markup():
    html = ('<p style="color: #000000; background-color: #ffffff">'
            "2 &lt; 3 &amp; 4 &#62; 1</p>")
    result = ContrastArithmetic().run(html, {})
    # A clean contrast result is partial for the browser reason alone: the
    # escaped brackets are not named as markup the parser could not parse.
    (only,) = na_lines(result)
    assert BROWSER_REASON in only
    low = ContrastArithmetic().run(html.replace("#000000", "#eeeeee"), {})
    assert any("2 < 3 & 4 > 1" in line for line in low.evidence)
    assert low.assessment is Assessment.ASSESSED, low.evidence


def test_html_inside_a_text_object_is_partial():
    @dataclass
    class Page:
        text: str
        scripts: list = field(default_factory=list)

    for check in HTML_CHECKS:
        assert check.run(Page(ON_LIST_PAGE), {}).assessment is Assessment.PARTIAL


def test_label_check_understands_id_and_the_other_checks_do_not():
    form = ('<body style="color: #333333; background-color: #ffffff">'
            '<form><label for="em">Email</label><input id="em" type="email"></form></body>')
    # A clean label result is partial for the browser reason alone; the id
    # is not named as something the label check does not read.
    (only,) = na_lines(LabelAssociation().run(form, {}))
    assert BROWSER_REASON in only and "id attribute" not in only
    unlabelled = LabelAssociation().run('<form><input id="em" type="email"></form>', {})
    assert (unlabelled.score, unlabelled.assessment) == (1.0, Assessment.ASSESSED)
    assert AltTextPresence().run(form, {}).assessment is Assessment.PARTIAL
    assert any("the id attribute" in line for line in AltTextPresence().run(form, {}).evidence)
    assert ContrastArithmetic().run(form, {}).assessment is Assessment.PARTIAL
    # (form controls are off the contrast check's list as whole elements)
    assert any("<input>" in line for line in ContrastArithmetic().run(form, {}).evidence)


# -------------------------------------------- the verifier clause under CVaR


def _cvar_policy():
    return CVaRPolicy(
        alpha=0.05,
        costs=CostStructure(err=100.0, pii=100.0, abstention=3.0),
        cost_map={"pii_leak": "pii", "output_domain": "err"},
    )


def _logged_cvar_scale(tmp_path):
    sink = SQLiteSink(tmp_path / "cvar.db")
    gov = gov_of(PIILeak(), OutputDomain(), policy=_cvar_policy(), log=sink)
    verdict = gov.evaluate("A clean synthetic sentence.", {"gate": "g"})
    assert verdict.decision is Decision.SCALE and verdict.decided_by == "not_assessed"
    return sink, verdict


def _edit_records(bundle: Path, edit) -> None:
    lines = (bundle / "records.jsonl").read_text(encoding="utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    for record in records:
        edit(record)
    (bundle / "records.jsonl").write_bytes(b"".join(canonical_bytes(r) + b"\n" for r in records))
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    files = {name: sha256_hex((bundle / name).read_bytes()) for name in manifest["files"]}
    manifest["files"] = files
    manifest["bundle_sha256"] = sha256_hex(canonical_bytes(files))
    (bundle / "manifest.json").write_bytes(canonical_bytes(manifest))


def test_verifier_applies_the_clause_under_cvar_policy(tmp_path):
    """Must fail if the verifier applies the clause under ThresholdPolicy only."""
    sink, verdict = _logged_cvar_scale(tmp_path)
    bundle = export(sink, tmp_path / "bundle")
    clean = verify(bundle)
    assert clean.passed, clean.report
    assert clean.recomputed == 1

    def flip(record):
        record["decision"] = "allow"
        record["decided_by"] = "per_check"

    _edit_records(bundle, flip)
    result = verify(bundle)
    assert not result.passed
    mismatch = next(m for m in result.mismatches if m["record_id"] == verdict.record_id)
    assert mismatch["fields"]["decision"] == ("allow", "scale")
    assert mismatch["fields"]["decided_by"] == ("per_check", "not_assessed")


def test_tampered_assessment_is_caught_under_cvar_policy(tmp_path):
    sink, verdict = _logged_cvar_scale(tmp_path)
    bundle = export(sink, tmp_path / "bundle")

    def pretend(record):
        entry = next(c for c in record["checks"] if c["name"] == "output_domain")
        entry["assessment"] = "assessed"

    _edit_records(bundle, pretend)
    result = verify(bundle)
    assert not result.passed
    mismatch = next(m for m in result.mismatches if m["record_id"] == verdict.record_id)
    assert mismatch["fields"]["decision"] == ("scale", "allow")


# ----------------------------------------------------- the FastAPI example


def test_fastapi_example_endpoint_returns_allow_and_scale(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    monkeypatch.chdir(tmp_path)  # the example writes its decision log in cwd
    module = runpy.run_path(str(REPO / "examples" / "fastapi_gate.py"))
    client = TestClient(module["app"])

    ok = client.post("/summarize", json={"document": "Quarterly revenue grew twelve percent."})
    assert ok.status_code == 200, ok.text
    assert ok.json()["decision"] == "allow"
    assert ok.json()["summary"].startswith("Summary: ")

    leak = client.post("/summarize", json={"document": "Write to owner@example.com today."})
    assert leak.status_code == 200 and leak.json()["decision"] == "abstain"

    health = client.get("/governor/health").json()
    assert health["checks"] == ["output_domain", "pii_leak", "protected_attribute_leak"]


# ------------------------------------------- what the default lets through


def test_a_custom_check_vouches_for_itself_unless_it_sets_assessment():
    # Documented scope of the promise: it covers the built-in checks. This
    # test records the default; it does not endorse it.
    class Lazy:
        name = "lazy"
        deterministic = True

        def run(self, output, context):
            return CheckResult(0.0, 1.0, ["did not look"])

    class Honest(Lazy):
        name = "honest"

        def run(self, output, context):
            return CheckResult(0.0, 1.0, ["did not look"], Assessment.NOT_ASSESSED)

    assert gov_of(Lazy()).evaluate(b"\x00").decision is Decision.ALLOW
    assert gov_of(Honest()).evaluate(b"\x00").decision is Decision.SCALE


# ------------------------------------------------ style_drift follows the rule


class SpyEmbedder:
    """Records what it was asked to embed; every vector is the same."""

    def __init__(self, modality="text"):
        self.modality = modality
        self.seen: list = []

    def embed(self, items):
        self.seen = list(items)
        return np.ones((len(items), 4))

    def describe(self):
        return {"repo": "tests/spy", "revision": "spy", "sha256": "spy",
                "modality": self.modality}


STYLE_CONTEXT = {"style_refs": ["ref one", "ref two", "ref three"]}


def test_style_drift_on_a_plain_string_is_assessed():
    from decision_governor.checks import StyleDrift

    spy = SpyEmbedder()
    result = StyleDrift(embedder=spy).run("same author, new topic", dict(STYLE_CONTEXT))
    assert result.assessment is Assessment.ASSESSED
    assert spy.seen[-1] == "same author, new topic"


def test_style_drift_on_a_text_object_embeds_its_text_and_is_partial():
    from decision_governor.checks import StyleDrift

    spy = SpyEmbedder()
    message = Message("same author, new topic", ["an unread attachment"])
    result = StyleDrift(embedder=spy).run(message, dict(STYLE_CONTEXT))
    assert result.assessment is Assessment.PARTIAL
    assert result.evidence[0].startswith("distance ")
    assert any(".text" in line and line.startswith("n/a: ") for line in result.evidence)
    # The embedder was given the text, never the object or its str() form.
    assert spy.seen[-1] == "same author, new topic"
    assert all(isinstance(item, str) for item in spy.seen)


@pytest.mark.parametrize("output, context", [
    ("iVBORw0KGgoAAAANSUhEUgAA", {"output_modality": "image"}),
    (ImageString("iVBORw0KGgo"), {}),
    (Message("caption"), {"output_modality": "audio"}),
    (b"raw bytes called text", {"output_modality": "text"}),
    (Captioned(), {"output_modality": "text"}),
    (12345, {"output_modality": "text"}),
], ids=["str_context_image", "str_subclass_image", "text_object_context_audio",
        "bytes_declared_text", "empty_text_object", "number_declared_text"])
def test_style_drift_does_not_read_what_is_not_text(output, context):
    from decision_governor.checks import StyleDrift

    spy = SpyEmbedder()
    result = StyleDrift(embedder=spy).run(output, {**STYLE_CONTEXT, **context})
    assert result.assessment is Assessment.NOT_ASSESSED, result.evidence
    assert spy.seen == []  # nothing was embedded
    verdict = gov_of(PIILeak(), StyleDrift(embedder=SpyEmbedder())).evaluate(
        output, {**STYLE_CONTEXT, **context})
    assert verdict.decision is not Decision.ALLOW


def test_style_drift_with_a_matching_non_text_embedder_still_scores_the_native_object():
    # The G-3 embedder seam: a declared audio output goes to an audio
    # embedder as its native object. That embedder, not a text reading,
    # is what consumed it, so this path is unchanged.
    from decision_governor.checks import StyleDrift

    @dataclass(frozen=True)
    class Audio:
        data: bytes
        modality: str = "audio"

    spy = SpyEmbedder(modality="audio")
    clip = Audio(b"candidate")
    result = StyleDrift(embedder=spy).run(clip, {"style_refs": [b"ref one", b"ref two"]})
    assert result.assessment is Assessment.ASSESSED
    assert spy.seen[-1] is clip


@pytest.mark.parametrize("output", [b"I led a team of five.", 12345, ["I led a team of five."]],
                         ids=["bytes", "number", "list"])
def test_claims_never_reads_the_str_form_of_an_output_declared_as_text(output):
    # Found while listing every remaining read of .text: with
    # context["output_modality"] = "text", a non-string output with no .text
    # passed the modality guard and was read through str().
    import warnings

    context = {"facts": ["Led a team of five."], "output_modality": "text"}
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # the str() fallback must not be reached
        result = claims_check().run(output, context)
    assert result.assessment is Assessment.NOT_ASSESSED, result.evidence
