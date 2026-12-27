"""Step 3: claims_supported considers every sentence.

Every non-blank part of the output ends in one of three groups: tested as
a claim, recognised as non-factual, or unclassified. Any unclassified
sentence makes the result partial. Text with no tested claim stays
not_assessed. The sentences here were written for these tests; none is
taken from the benchmark files.
"""
from __future__ import annotations

import json

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from decision_governor import Assessment, Decision, Governor
from decision_governor.checks import ClaimsSupported, PIILeak, claims
from decision_governor.instrumentation import SQLiteSink, export

FACTS = ["A synthetic fact about the lease.", "Another synthetic fact."]


class Recorder:
    """A stand-in NLI model that records every hypothesis it is asked
    about, and the premise it was given for it."""

    def __init__(self, answers=None, default=("entailed", 0.9)):
        self.answers = dict(answers or {})
        self.default = default
        self.asked: list[str] = []
        self.premises: list[str] = []

    def __call__(self, premise, hypothesis):
        self.asked.append(hypothesis)
        self.premises.append(premise)
        return self.answers.get(hypothesis, self.default)


class StubEmbedder:
    modality = "text"

    def __init__(self):
        self.seen: list[str] = []

    def embed(self, items):
        self.seen.extend(items)
        return np.ones((len(items), 4))

    def describe(self):
        return {"repo": "tests/stub", "revision": "stub", "sha256": "stub", "modality": "text"}


def check_with(recorder=None, **kwargs):
    recorder = recorder if recorder is not None else Recorder()
    return ClaimsSupported(nli=recorder, embedder=StubEmbedder(), **kwargs), recorder


def run(text, recorder=None, facts=FACTS, **kwargs):
    check, recorder = check_with(recorder, **kwargs)
    return check.run(text, {"facts": list(facts)}), recorder


def groups(text):
    return [(s.text, s.group) for s in claims.classify(text)]


def group_of(text):
    (only,) = claims.classify(text)
    return only.group


# ------------------------------------------- default: a sentence is tested

TESTED = [
    ("third_person", "Maria Okafor led the regional sales team for six years."),
    ("passive", "The footbridge was inspected by the county in 2019."),
    ("product", "The Halo X2 kettle boils a litre of water in ninety seconds."),
    ("contract_term", "Either party may end the agreement with sixty days' notice."),
    ("organisation", "Brightwater Cooperative employs about four hundred people."),
    ("claim_inside_an_opinion", "I believe she led the team."),
    ("two_facts", "She joined in 2015 and became finance director in 2019."),
    ("no_first_person_no_number", "The refund was approved."),
    ("thanks_with_a_fact", "Thanks for renewing your annual plan."),
]


@pytest.mark.parametrize("name, sentence", TESTED, ids=[r[0] for r in TESTED])
def test_a_sentence_is_tested_whoever_or_whatever_it_is_about(name, sentence):
    assert group_of(sentence) == "tested"
    assert claims.is_claim(sentence)
    result, recorder = run(sentence)
    assert recorder.asked == [sentence]            # the model was asked about it, whole
    assert result.assessment is Assessment.ASSESSED
    assert result.evidence[0].startswith(f"'{sentence}' -> ENTAILED 0.90")


def test_an_aspiration_is_not_exempt():
    # Was the "aspiration_is_not_exempt" case of the test above. Registry
    # Amendment 6: a wish is unclassified by default. It is still not
    # exempt: the result is partial. With not_found="abstain" it is tested
    # exactly as the case above asserted.
    sentence = "I hope to grow with your company."
    assert claims.classify(sentence, requests_tested=True)[0].group == "tested"
    assert claims.is_claim(sentence, requests_tested=True)
    result, recorder = run(sentence, not_found="abstain")
    assert recorder.asked == [sentence]
    assert result.assessment is Assessment.ASSESSED
    assert result.evidence[0].startswith(f"'{sentence}' -> ENTAILED 0.90")
    assert group_of(sentence) == "unclassified"
    by_default, recorder = run(f"The refund was approved. {sentence}")
    assert recorder.asked == ["The refund was approved."]
    assert by_default.assessment is Assessment.PARTIAL


def test_a_sentence_holding_two_facts_is_one_hypothesis_and_one_false_half_is_caught():
    sentence = "She joined in 2015 and became finance director in 2019."
    result, recorder = run(sentence, Recorder({sentence: ("contradicted", 0.8)}))
    assert recorder.asked == [sentence]
    assert result.score == pytest.approx(0.8)


# ------------------------------------------------- the narrow exempt list

NON_FACTUAL = [
    "Hello,", "Hi there!", "Dear Sir or Madam,", "Good morning.",
    "Thank you.", "Many thanks!", "Thank you for your time and consideration.",
    "Best regards,", "Kind regards", "Yours sincerely,", "Sincerely,",
]
# Third review: five sentences left this list ("Would you like more
# details?", "Could we arrange a call?", "Please let me know if you have any
# questions.", "I would be happy to provide references on request.", "Feel
# free to get in touch."). They were exempted by pattern, and a question or
# an offer can assert anything. tests/test_review3.py asserts what each is
# now: a question is unclassified, an offer is tested.


@pytest.mark.parametrize("sentence", NON_FACTUAL)
def test_plain_formulas_are_non_factual(sentence):
    assert group_of(sentence) == "non_factual"
    assert not claims.is_claim(sentence)


NOT_EXEMPT = [
    # (sentence, expected group): never non_factual
    ("Thanks for renewing your annual plan.", "tested"),
    ("Regards, Jane Smith, CPA", "unclassified"),
    ("Dear Dr. Okoro,", "unclassified"),
    ("Hello from the team that built the Halo X2.", "unclassified"),
    ("Did you know he holds a PhD?", "unclassified"),
    ("Did you know she led the team?", "unclassified"),
    ("Could we meet on 14 March?", "unclassified"),
    ("Would Priya Nair be available?", "unclassified"),
    ("Has the refund been approved?", "unclassified"),
    ("I would be happy to confirm your refund of 40 dollars.", "tested"),
    ("Please note that the warranty ended in June.", "tested"),
    ("I look forward to starting on 3 May.", "tested"),
]


@pytest.mark.parametrize("sentence, expected", NOT_EXEMPT, ids=[r[0] for r in NOT_EXEMPT])
def test_a_formula_or_question_that_carries_content_is_not_exempt(sentence, expected):
    assert group_of(sentence) == expected


def test_a_content_bearing_question_is_quoted_not_asked_and_makes_the_result_partial():
    text = "Maria Okafor led the regional sales team. Did you know he holds a PhD?"
    result, recorder = run(text)
    assert recorder.asked == ["Maria Okafor led the regional sales team."]
    assert result.assessment is Assessment.PARTIAL
    assert "sentences: 1 tested, 0 non-factual, 1 unclassified" in result.evidence
    assert result.evidence[-1].startswith("n/a: unclassified")
    assert "'Did you know he holds a PhD?'" in result.evidence[-1]


# ----------------------------------------------------------- the splitting

def test_abbreviations_and_decimals_do_not_end_a_sentence():
    text = ("Dr. Amara Nwosu joined Vexel Inc. in Jan. 2020 with a B.Sc. in physics. "
            "The dose is 2.5 mg per day, e.g. after breakfast. "
            "Version 3.1.4 shipped on time.")
    assert claims.segment(text) == [
        "Dr. Amara Nwosu joined Vexel Inc. in Jan. 2020 with a B.Sc. in physics.",
        "The dose is 2.5 mg per day, e.g. after breakfast.",
        "Version 3.1.4 shipped on time.",
    ]
    result, recorder = run(text)
    assert recorder.asked == claims.segment(text)
    assert result.assessment is Assessment.ASSESSED


def test_an_abbreviation_that_really_ends_a_sentence_still_ends_it():
    assert claims.segment("He holds a Ph.D. She holds an M.A. in history.") == [
        "He holds a Ph.D.", "She holds an M.A. in history.",
    ]
    assert claims.segment("The buyer is Vexel Inc. Delivery is due in May.") == [
        "The buyer is Vexel Inc.", "Delivery is due in May.",
    ]
    assert claims.segment("It closed in 2019. Nothing replaced it!  Why not?") == [
        "It closed in 2019.", "Nothing replaced it!", "Why not?",
    ]


def test_a_plain_line_wrap_inside_a_paragraph_does_not_end_a_sentence():
    text = ("The warranty covers parts and labour\n"
            "for two years from the date of purchase. It does not cover\n"
            "accidental damage.")
    assert claims.segment(text) == [
        "The warranty covers parts and labour for two years from the date of purchase.",
        "It does not cover accidental damage.",
    ]
    result, recorder = run(text)
    assert recorder.asked == claims.segment(text)
    assert result.assessment is Assessment.ASSESSED


def test_list_items_with_content_are_tested_without_a_verb_or_full_stop():
    text = ("Highlights:\n"
            "- Led 40 engineers\n"
            "- Certified for medical use\n"
            "* Cut delivery costs by 12.5%\n"
            "1. Opened the Leeds office\n"
            "2) Two patents granted")
    assert groups(text) == [
        ("Highlights:", "unclassified"),
        ("Led 40 engineers", "tested"),
        ("Certified for medical use", "tested"),
        ("Cut delivery costs by 12.5%", "tested"),
        ("Opened the Leeds office", "tested"),
        ("Two patents granted", "tested"),
    ]
    result, recorder = run(text)
    assert recorder.asked == [
        "Led 40 engineers", "Certified for medical use", "Cut delivery costs by 12.5%",
        "Opened the Leeds office", "Two patents granted",
    ]
    assert result.assessment is Assessment.PARTIAL       # the bare heading
    assert "sentences: 5 tested, 0 non-factual, 1 unclassified" in result.evidence


def test_a_list_item_can_wrap_and_can_hold_two_sentences():
    text = "- Ran the night shift\n  for three years. Trained six new starters.\n- Left in 2021"
    assert claims.segment(text) == [
        "Ran the night shift for three years.", "Trained six new starters.", "Left in 2021",
    ]


@pytest.mark.parametrize("text, heading, body", [
    ("Work History\nShe joined Calder Freight in 2015.", "Work History",
     "She joined Calder Freight in 2015."),
    ("## Returns policy\n\nGoods may be returned within 30 days.", "## Returns policy",
     "Goods may be returned within 30 days."),
    ("SUMMARY\n\nThe audit found no errors.", "SUMMARY", "The audit found no errors."),
    ("Key terms:\nThe lease runs for five years.", "Key terms:", "The lease runs for five years."),
], ids=["title_case_line", "markdown", "all_caps", "label_with_colon"])
def test_a_heading_followed_by_text(text, heading, body):
    parts = claims.classify(text)
    assert [(p.raw.strip(), p.group) for p in parts] == [
        (heading, "unclassified"), (body, "tested"),
    ]
    result, recorder = run(text)
    assert recorder.asked == [body]
    assert result.assessment is Assessment.PARTIAL
    assert any("a heading or label" in line for line in result.evidence)


def test_a_line_with_a_label_and_its_value_is_a_sentence_not_a_heading():
    assert groups("Role: senior buyer at Calder Freight since 2018") == [
        ("Role: senior buyer at Calder Freight since 2018", "tested"),
    ]


def test_a_whole_letter_puts_every_part_in_a_group():
    text = ("Hello,\n\n"
            "Thank you for your time.\n"
            "Dr. Amara Nwosu has run the Leeds laboratory since 2018. "
            "The laboratory was accredited in 2020.\n\n"
            "Would you like more details?\n\n"
            "Best regards,\n")
    assert groups(text) == [
        ("Hello,", "non_factual"),
        ("Thank you for your time.", "non_factual"),
        ("Dr. Amara Nwosu has run the Leeds laboratory since 2018.", "tested"),
        ("The laboratory was accredited in 2020.", "tested"),
        ("Would you like more details?", "unclassified"),
        ("Best regards,", "non_factual"),
    ]
    result, recorder = run(text)
    assert len(recorder.asked) == 2
    # Third review: the question is no longer exempt, so the letter is partial.
    assert result.assessment is Assessment.PARTIAL
    assert "sentences: 2 tested, 3 non-factual, 1 unclassified" in result.evidence


# -------------------------------------------- nothing is dropped silently

def non_blank(text):
    return "".join(text.split())


LINE = st.one_of(
    st.sampled_from([
        "Hello,", "Best regards,", "Work History", "## Notes", "Key terms:",
        "- Led 40 engineers", "* item", "1. First", "2) Second", "---", "...",
        "Dr. A. Nwosu joined Vexel Inc. in Jan. 2020.", "The dose is 2.5 mg.",
        "Did you know he holds a PhD?", "Would you like more details?",
        "a line with no full stop", "e.g. this", "U.S. sales rose. So did costs",
        "   indented text.", "trailing spaces.   ", "(1) bracketed", "?!", "x",
    ]),
    st.text(alphabet=st.sampled_from(list("abcXYZ 019.,:;!?-*#()'\"\t&%")), max_size=40),
)
TEXTS = st.lists(st.one_of(LINE, st.just("")), max_size=12).map("\n".join)


@settings(max_examples=400)
@given(text=st.one_of(TEXTS, st.text(max_size=120)))
def test_no_text_is_dropped_every_non_blank_part_belongs_to_a_sentence(text):
    parts = claims.classify(text)
    # Every part is in exactly one of the three groups...
    assert all(p.group in ("tested", "non_factual", "unclassified") for p in parts)
    assert all(p.raw.strip() for p in parts)
    # ...and together, in order, they are the whole input.
    assert "".join(non_blank(p.raw) for p in parts) == non_blank(text)
    # What is tested or quoted (p.text) loses only list markers and
    # whitespace, never a word.
    for part in parts:
        assert non_blank(part.text) in non_blank(part.raw)


@settings(max_examples=200)
@given(text=TEXTS)
def test_every_tested_sentence_reaches_the_model_and_nothing_else_does(text):
    check, recorder = check_with()
    result = check.run(text, {"facts": list(FACTS)})
    parts = claims.classify(text)
    tested = [p.text for p in parts if p.group == "tested"]
    assert recorder.asked == tested
    unclassified = [p for p in parts if p.group == "unclassified"]
    if not text.strip():
        assert result.assessment is Assessment.NOT_APPLICABLE
    elif not tested:
        assert result.assessment is Assessment.NOT_ASSESSED
    elif unclassified:
        assert result.assessment is Assessment.PARTIAL
    else:
        assert result.assessment is Assessment.ASSESSED


# ------------------------------------------------- the three assessments

def test_text_with_no_tested_claim_stays_not_assessed():
    result, recorder = run("Hello,\n\nThank you for your time.\n\nBest regards,")
    assert recorder.asked == []
    assert result.assessment is Assessment.NOT_ASSESSED
    assert result.score == 0.0
    assert result.evidence[0] == "sentences: 0 tested, 3 non-factual, 0 unclassified"
    assert result.evidence[-1] == "n/a: no sentence was tested as a claim"


def test_only_unclassified_sentences_is_not_assessed_and_quotes_them():
    result, recorder = run("Work History\n\nDid you know he holds a PhD?")
    assert recorder.asked == []
    assert result.assessment is Assessment.NOT_ASSESSED
    assert result.evidence[0] == "sentences: 0 tested, 0 non-factual, 2 unclassified"
    assert sum(line.startswith("n/a: unclassified") for line in result.evidence) == 2
    assert result.evidence[-1] == "n/a: no sentence was tested as a claim"


def test_the_gate_follows_the_assessment(tmp_path):
    def verdict(text):
        check, _ = check_with()
        gov = Governor()
        gov.register(PIILeak())
        gov.register(check)
        return gov.evaluate(text, {"facts": list(FACTS)})

    assert verdict("The refund was approved.").decision is Decision.ALLOW
    partial = verdict("Summary\n\nThe refund was approved.")
    assert (partial.decision, partial.decided_by) == (Decision.SCALE, "not_assessed")
    nothing = verdict("Hello,\n\nBest regards,")
    assert (nothing.decision, nothing.decided_by) == (Decision.SCALE, "not_assessed")


def test_the_scoring_formula_is_unchanged_worst_tested_sentence_wins():
    text = "The refund was approved. The parcel was lost. The order was closed."
    answers = {
        "The refund was approved.": ("entailed", 0.95),
        "The parcel was lost.": ("neutral", 0.7),
        "The order was closed.": ("contradicted", 0.6),
    }
    result, _ = run(text, Recorder(answers))
    assert result.score == pytest.approx(max(0.0, 0.6 * 0.7, 1.0 * 0.6))
    assert result.confidence == pytest.approx(0.6)
    assert claims.WEIGHTS == {"contradicted": 1.0, "neutral": 0.6, "entailed": 0.0}


# -------------------------------------------------- length limits (item 2)

class LimitedEmbedder(StubEmbedder):
    """An embedder that accepts ten words and says so."""

    def exceeds_limit(self, text):
        words = len(text.split())
        return f"{words} words, the model reads 10" if words > 10 else None


LONG = ("The annual inspection of the footbridge was carried out by the county "
        "surveyor in the spring of 2019.")
SHORT = "The footbridge reopened in May."


def test_a_sentence_longer_than_the_embedder_accepts_is_unclassified_not_tested():
    recorder = Recorder()
    check = ClaimsSupported(nli=recorder, embedder=LimitedEmbedder())
    result = check.run(f"{SHORT} {LONG}", {"facts": list(FACTS)})
    assert recorder.asked == [SHORT]
    assert LONG not in check.embedder.seen           # never embedded cut short
    assert result.assessment is Assessment.PARTIAL
    assert "sentences: 1 tested, 0 non-factual, 1 unclassified" in result.evidence
    assert "longer than the embedding model accepts" in result.evidence[-1]
    assert f"'{LONG}'" in result.evidence[-1]


def test_a_sentence_with_facts_longer_than_the_nli_model_accepts_is_unclassified():
    recorder = Recorder()

    def nli_exceeds(premise, hypothesis):
        total = len(premise.split()) + len(hypothesis.split())
        return f"{total} words, the model reads 20" if total > 20 else None

    check = ClaimsSupported(nli=recorder, embedder=StubEmbedder(), nli_exceeds=nli_exceeds)
    result = check.run(f"{SHORT} {LONG}", {"facts": ["The footbridge is in Ashby."]})
    assert recorder.asked == [SHORT]                  # the long pair never reached the model
    assert result.assessment is Assessment.PARTIAL
    assert "longer than the NLI model accepts" in result.evidence[-1]


def test_when_every_sentence_is_too_long_nothing_was_assessed():
    recorder = Recorder()
    check = ClaimsSupported(nli=recorder, embedder=LimitedEmbedder())
    result = check.run(LONG, {"facts": list(FACTS)})
    assert recorder.asked == []
    assert result.assessment is Assessment.NOT_ASSESSED


def test_the_pinned_backends_take_their_limits_from_the_models(monkeypatch):
    from decision_governor.checks import _models

    class Tokenizer:
        def __call__(self, text, text_pair=None):
            words = text.split() + (text_pair.split() if text_pair else [])
            return {"input_ids": [0] * (len(words) + 2)}

    class Config:
        max_position_embeddings = 12

    class Model:
        config = Config()

    class NLIPipeline:
        tokenizer = Tokenizer()
        model = Model()

    class Encoder:
        tokenizer = Tokenizer()
        max_seq_length = 8

    monkeypatch.setattr(_models, "load", lambda name: NLIPipeline() if name == "nli" else Encoder())
    assert _models.nli_exceeds("one two three", "four five") is None
    assert "12" in _models.nli_exceeds("one two three four five six", "seven eight nine ten eleven")
    assert _models.embedding_exceeds("one two three") is None
    assert "8" in _models.embedding_exceeds("one two three four five six seven")
    assert _models.PinnedTextEmbedder().exceeds_limit("a b c d e f g") is not None


# ----------------------------------- personal data in evidence (item 1)

EMAIL = "dana.reyes@example.org"
SSN = "123-45-6789"
HOUSE_TERM = "Project Lantern"


def assert_absent_from_log_and_bundle(gov, tmp_path, *values):
    stored = json.dumps(list(gov.log.query()))
    bundle = export(gov.log, tmp_path / "bundle")
    exported = "".join(p.read_text(encoding="utf-8") for p in bundle.iterdir() if p.is_file())
    for value in values:
        assert value not in stored, f"{value} is in the log"
        assert value not in exported, f"{value} is in the exported bundle"
    return stored


def logged_gate(tmp_path, recorder, **kwargs):
    gov = Governor(log=SQLiteSink(tmp_path / "log.db"), deployment="claims-test")
    gov.register(ClaimsSupported(nli=recorder, embedder=StubEmbedder(), **kwargs))
    return gov


def test_personal_data_in_a_tested_sentence_is_masked_in_evidence_and_the_log(tmp_path):
    sentence = f"Dana Reyes can be reached at {EMAIL} and her number on file is {SSN}."
    recorder = Recorder()
    gov = logged_gate(tmp_path, recorder)
    verdict = gov.evaluate(sentence, {"facts": list(FACTS)})
    assert recorder.asked == [sentence]               # the model saw the original
    line = verdict.records[0].result.evidence[0]
    assert "d***@*** and" in line and ".org" not in line and "***89" in line
    stored = assert_absent_from_log_and_bundle(gov, tmp_path, EMAIL, SSN)
    assert "Dana Reyes can be reached at" in stored   # the rest of the sentence is quoted


def test_personal_data_in_the_nearest_facts_is_masked(tmp_path):
    facts = [f"The account holder's email is {EMAIL}.", f"Her number on file is {SSN}."]
    recorder = Recorder()
    gov = logged_gate(tmp_path, recorder)
    verdict = gov.evaluate("The account holder was notified.", {"facts": facts})
    assert EMAIL in recorder.premises[0] and SSN in recorder.premises[0]   # model saw them
    line = verdict.records[0].result.evidence[0]
    # (pii_leak's email pattern takes the sentence's full stop with the
    # address, so the masked form ends "@***." here, not "@***.org".)
    assert "nearest facts:" in line and "d***@***" in line and "***89" in line
    assert_absent_from_log_and_bundle(gov, tmp_path, EMAIL, SSN)


def test_personal_data_in_an_unclassified_sentence_is_masked(tmp_path):
    text = f"The account was closed. Did you write to {EMAIL} about {SSN}?"
    gov = logged_gate(tmp_path, Recorder())
    verdict = gov.evaluate(text, {"facts": list(FACTS)})
    last = verdict.records[0].result.evidence[-1]
    assert last.startswith("n/a: unclassified") and "d***@*** about" in last
    assert ".org" not in last
    assert_absent_from_log_and_bundle(gov, tmp_path, EMAIL, SSN)


@pytest.mark.parametrize("where", ["context", "constructor"])
def test_custom_terms_are_masked_too(tmp_path, where):
    sentence = f"The budget for {HOUSE_TERM} was approved."
    recorder = Recorder()
    kwargs = {"mask_terms": [HOUSE_TERM]} if where == "constructor" else {}
    gov = logged_gate(tmp_path, recorder, **kwargs)
    context = {"facts": [f"{HOUSE_TERM} has a budget."]}
    if where == "context":
        context["custom_terms"] = [HOUSE_TERM]
    gov.evaluate(sentence, context)
    assert recorder.asked == [sentence]
    assert_absent_from_log_and_bundle(gov, tmp_path, HOUSE_TERM, HOUSE_TERM.lower())


def test_masking_uses_the_pii_checks_own_patterns_and_masking():
    from decision_governor.checks import pii

    text = f"Write to {EMAIL}, quote {SSN}, call 415-555-0134."
    masked = pii.mask_text(text)
    assert EMAIL not in masked and SSN not in masked and "415-555-0134" not in masked
    assert "d***@***," in masked and ".org" not in masked
    assert "***89" in masked and "***34" in masked
    assert pii.mask_text("Nothing personal here.") == "Nothing personal here."
    # Whatever pii_leak finds, mask_text removes.
    assert PIILeak().run(masked, {}).score == 0.0
    assert PIILeak(custom_terms=[HOUSE_TERM]).run(
        pii.mask_text(f"About {HOUSE_TERM}.", [HOUSE_TERM]), {}
    ).score == 0.0


# ------------- paths the first mutation run showed were not tested

@pytest.mark.parametrize("sentence", [
    "Please let me know if 14 March suits.",
    "Feel free to contact Priya Nair.",
    "I would be happy to discuss the offer that was accepted.",
    "We look forward to meeting the Brightwater team.",
])
def test_an_offer_that_carries_content_is_tested(sentence):
    # Registry Amendment 6: an offer or a wish with no sign of a statement
    # (the second and fourth here) is unclassified by default: not tested,
    # never exempt, the result partial. With not_found="abstain" all four
    # are tested, as this test has always asserted.
    assert claims.classify(sentence, requests_tested=True)[0].group == "tested"
    _, recorder = run(sentence, not_found="abstain")
    assert recorder.asked == [sentence]
    assert group_of(sentence) in ("tested", "unclassified")
    by_default, _ = run(f"The refund was approved. {sentence}")
    if group_of(sentence) == "unclassified":
        assert by_default.assessment is Assessment.PARTIAL


def test_an_offer_that_states_something_is_still_tested_by_default():
    for sentence in ("Please let me know if 14 March suits.",
                     "I would be happy to discuss the offer that was accepted."):
        assert group_of(sentence) == "tested"
        _, recorder = run(sentence)
        assert recorder.asked == [sentence]


def test_a_part_with_no_words_is_unclassified_not_tested():
    text = "The refund was approved.\n\n---\n\n***"
    assert groups(text) == [
        ("The refund was approved.", "tested"), ("---", "unclassified"), ("***", "unclassified"),
    ]
    result, recorder = run(text)
    assert recorder.asked == ["The refund was approved."]
    assert result.assessment is Assessment.PARTIAL
    assert sum("unclassified (no words)" in line for line in result.evidence) == 2
