"""The safety net: what still fails a truthfulness rule after the last edit is deleted, alone,
and nothing else is."""

from src.app.drafting.checks import CheckFailure, Place
from src.app.drafting.safety_net import apply_safety_net
from src.models.drafting import Answer, DraftContent, Paragraph, Sentence


def _s(text: str, *ids: str) -> Sentence:
    return Sentence(text=text, evidence_ids=list(ids), gap="")


DRAFT = DraftContent(
    greeting="",
    sign_off="",
    signature="",
    letter=[
        Paragraph(sentences=[_s("Hello,")]),
        Paragraph(sentences=[_s("I built the checkout (E1).", "E1"), _s("I have 5 years.", "E1")]),
        Paragraph(sentences=[_s("I know Kubernetes well.")]),
    ],
    answers=[
        Answer(question="Why us?", sentences=[_s("You ship to 50 countries.")]),
        Answer(question="Your salary?", sentences=[_s("USD 4000.")]),
    ],
    summary=["Checkout"],
)


def _fail(rule: str, place: Place) -> CheckFailure:
    return CheckFailure(rule, place, "")


def test_only_what_still_fails_a_truthfulness_rule_is_deleted():
    failures = [
        _fail("years_overstated", Place("letter", 2, 2)),
        _fail("uncited_names_evidence", Place("letter", 3, 1)),
        _fail("salary_mentioned", Place("answer", 2, 1)),
        _fail("letter_too_long", Place("letter")),  # form: kept for the eval
    ]

    result = apply_safety_net(DRAFT, failures)

    letter = [[s.text for s in p.sentences] for p in result.draft.letter]
    assert letter == [["Hello,"], ["I built the checkout."]]  # empty paragraph gone, label gone
    assert [r.rule for r in result.removed] == [
        "years_overstated",
        "uncited_names_evidence",
        "salary_mentioned",
    ]


def test_an_answer_left_empty_is_the_users_to_write():
    result = apply_safety_net(DRAFT, [_fail("salary_mentioned", Place("answer", 2, 1))])

    answers = {a.question: [s.text for s in a.sentences] for a in result.draft.answers}
    assert answers == {
        "Why us?": ["You ship to 50 countries."],
        "Your salary?": ["[To fill in: Your salary?]"],
    }


def test_a_draft_with_no_failures_comes_back_whole():
    result = apply_safety_net(DRAFT, [])

    assert result.removed == []
    assert sum(len(p.sentences) for p in result.draft.letter) == 4
    assert result.draft.summary == ["Checkout"]


def test_a_greeting_still_failing_a_truth_rule_is_emptied_and_the_rest_kept():
    framed = DRAFT.model_copy(
        update={"greeting": "Hi Tallo team,", "sign_off": "Best regards,", "signature": "Ana"}
    )

    net = apply_safety_net(framed, [_fail("unknown_name", Place("greeting"))])

    assert (net.draft.greeting, net.draft.sign_off, net.draft.signature) == (
        "",
        "Best regards,",
        "Ana",
    )
