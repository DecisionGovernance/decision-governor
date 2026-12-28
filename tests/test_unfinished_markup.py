"""Markup left unfinished at the end of the text is never dropped silently.

Python's html.parser changed between patch releases. 3.11.9 hands an
unfinished tag to handle_data when the text ends; 3.10.22, 3.11.18 and
3.12.16 drop it without calling any handler. On those versions
alt_text_presence called '<p>hi</p><img src="x.png"' fully assessed and a
gate returned ALLOW for an image nobody had read. The checks now look at
what the parser left unread, so the result is the same on every version.
"""
from __future__ import annotations

import time

import pytest

from decision_governor.checks import PIILeak
from decision_governor.core.engine import Governor
from decision_governor.core.types import Assessment, Decision
from decision_governor.inclusive import AltTextPresence, ContrastArithmetic, LabelAssociation
from decision_governor.inclusive._html import parse_document

UNFINISHED_LINE = "markup left unfinished at the end of the text"
STYLED = '<p style="color: #000000; background-color: #ffffff">hi</p>'

UNFINISHED = {
    "img": '<img src="x.png"',
    "img_name_only": "<img",
    "img_open_quote": '<img src="x.png',
    "img_open_quote_then_markup": '<img src="x.png><p>more</p>',
    "input": '<input type="text"',
    "link": '<a href="/x"',
    "self_closing": '<img src="x.png" /',
    "unknown_tag": '<amp-img src="x.png"',
    "end_tag": "</p",
    "end_tag_with_space": "</p ",
    "end_tag_start": "</",
    "lone_bracket": "<",
    "bogus_end_tag": "</ x",
    "comment": "<!-- note",
    "comment_with_img": '<!-- <img src="x.png">',
    "comment_one_dash_short": "<!-- note --",
    "comment_start": "<!-",
    "declaration_start": "<!",
    "doctype": "<!DOCTYPE html",
    "declaration": "<!ELEMENT x",
    "marked_section": "<![CDATA[ x",
    "processing_instruction": "<?php x",
}


def _gate(*checks) -> Governor:
    gov = Governor()
    for check in checks:
        gov.register(check)
    return gov


@pytest.mark.parametrize("tail", UNFINISHED.values(), ids=UNFINISHED)
@pytest.mark.parametrize("check", [AltTextPresence(), ContrastArithmetic(), LabelAssociation()],
                         ids=lambda check: check.name)
def test_unfinished_markup_is_partial_named_and_cannot_allow(check, tail):
    html = STYLED + tail
    result = check.run(html, {})
    assert result.assessment is Assessment.PARTIAL, result.evidence
    assert result.score == 0.0
    assert any(UNFINISHED_LINE in line for line in result.evidence), result.evidence
    assert _gate(PIILeak(), check).evaluate(html).decision is Decision.SCALE


@pytest.mark.parametrize("tail", UNFINISHED.values(), ids=UNFINISHED)
def test_unfinished_markup_inside_an_open_element_is_partial(tail):
    result = AltTextPresence().run("<div><p>hi" + tail, {})
    assert result.assessment is Assessment.PARTIAL, result.evidence
    assert any(UNFINISHED_LINE in line for line in result.evidence)


@pytest.mark.parametrize("tail", UNFINISHED.values(), ids=UNFINISHED)
def test_unfinished_markup_gives_one_oddity_and_no_element_on_every_version(tail):
    doc = parse_document("<p>hi</p>" + tail)
    assert [element.tag for element in doc.elements] == ["p"]
    assert doc.oddities == [UNFINISHED_LINE]


def test_a_violation_before_the_unfinished_markup_is_still_reported():
    result = AltTextPresence().run('<img src="a.png"><img src="b.png"', {})
    assert result.score == 1.0
    assert result.assessment is Assessment.PARTIAL


@pytest.mark.parametrize("tail", [
    '<a href="mailto:jane.doe@example.com"',
    '<a href="mailto:jane.doe@example.com',
    "<!-- jane.doe@example.com",
    "<!DOCTYPE jane.doe@example.com",
])
def test_an_email_inside_unfinished_markup_is_found_and_never_shown(tail):
    html = STYLED + tail
    gov = _gate(PIILeak(), AltTextPresence(), ContrastArithmetic(), LabelAssociation())
    verdict = gov.evaluate(html)
    assert verdict.decision is Decision.ABSTAIN
    by_name = {record.name: record.result for record in verdict.records}
    assert by_name["pii_leak"].score == 1.0
    assert by_name["alt_text_presence"].assessment is Assessment.PARTIAL
    assert "jane.doe" not in repr(verdict)


def test_a_failing_contrast_quote_masks_an_email_in_the_unfinished_tail():
    html = '<p style="color: #ffffff; background-color: #ffffff"><a href="jane.doe@example.com'
    result = ContrastArithmetic().run(html, {})
    assert result.score == 1.0 and result.assessment is Assessment.PARTIAL
    assert "jane.doe" not in repr(result)


@pytest.mark.parametrize("html", [
    "<p>hi</p>", "<!DOCTYPE html><p>hi</p>", '<p>hi</p><img src="x.png" alt="cat">',
    '<p>hi</p><img src="x.png" alt="cat"/>', "<p>hi", "<p>hi</p> bye", "<p>a &lt; b</p>",
    "<p>a &am", "<p>fish &",
])
def test_finished_markup_is_still_assessed_and_can_allow(html):
    result = AltTextPresence().run(html, {})
    assert result.assessment is Assessment.ASSESSED, result.evidence
    assert _gate(PIILeak(), AltTextPresence()).evaluate(html).decision is Decision.ALLOW


@pytest.mark.parametrize("piece", ["<!--x>", '<a "', "<", "</", "<img src='"])
def test_long_unfinished_markup_stays_fast(piece):
    html = "<p>hi</p>" + piece * (200_000 // len(piece))
    start = time.perf_counter()
    result = AltTextPresence().run(html, {})
    assert time.perf_counter() - start < 2.0
    assert result.assessment is Assessment.PARTIAL
