"""The safety net: what still fails a truthfulness rule after the last edit is deleted, alone,
and nothing else is."""

from src.app.drafting.checks import CheckFailure, Place
from src.app.drafting.safety_net import apply_safety_net
from src.models.drafting import Answer, CvSuggestion, DraftContent, Paragraph, Sentence


def _s(text: str, *ids: str) -> Sentence:
    return Sentence(text=text, evidence_ids=list(ids), gap="")


def _suggestion(proposed: str) -> CvSuggestion:
    return CvSuggestion(
        kind="highlight", cv_quote=proposed, proposed=proposed, reason="React", evidence_ids=[]
    )


DRAFT = DraftContent(
    letter=[
        Paragraph(sentences=[_s("Hello,")]),
        Paragraph(sentences=[_s("I built the checkout (E1).", "E1"), _s("I have 5 years.", "E1")]),
        Paragraph(sentences=[_s("I know Kubernetes well.")]),
    ],
    answers=[
        Answer(question="Why us?", sentences=[_s("You ship to 50 countries.")]),
        Answer(question="Your salary?", sentences=[_s("USD 4000.")]),
    ],
    cv_suggestions=[_suggestion(f"Line {n} (E2)") for n in range(1, 8)],
    summary=["Checkout"],
)


def _fail(rule: str, place: Place) -> CheckFailure:
    return CheckFailure(rule, place, "")


def test_only_what_still_fails_a_truthfulness_rule_is_deleted():
    failures = [
        _fail("years_overstated", Place("letter", 2, 2)),
        _fail("uncited_names_evidence", Place("letter", 3, 1)),
        _fail("salary_mentioned", Place("answer", 2, 1)),
        _fail("cv_quote_not_found", Place("suggestion", 1)),
        _fail("letter_too_long", Place("letter")),  # form: kept for the eval
    ]

    result = apply_safety_net(DRAFT, failures)

    letter = [[s.text for s in p.sentences] for p in result.draft.letter]
    assert letter == [["Hello,"], ["I built the checkout."]]  # empty paragraph gone, label gone
    assert [r.rule for r in result.removed] == [
        "years_overstated",
        "uncited_names_evidence",
        "salary_mentioned",
        "cv_quote_not_found",
    ]


def test_an_answer_left_empty_is_the_users_to_write():
    result = apply_safety_net(DRAFT, [_fail("salary_mentioned", Place("answer", 2, 1))])

    answers = {a.question: [s.text for s in a.sentences] for a in result.draft.answers}
    assert answers == {
        "Why us?": ["You ship to 50 countries."],
        "Your salary?": ["[To fill in: Your salary?]"],
    }


def test_suggestions_lose_failing_ones_first_then_are_trimmed_without_labels():
    result = apply_safety_net(DRAFT, [_fail("unknown_evidence", Place("suggestion", 2))])

    proposed = [s.proposed for s in result.draft.cv_suggestions]
    assert proposed == ["Line 1", "Line 3", "Line 4", "Line 5", "Line 6"]


def test_a_draft_with_no_failures_comes_back_whole():
    result = apply_safety_net(DRAFT, [])

    assert result.removed == []
    assert sum(len(p.sentences) for p in result.draft.letter) == 4
    assert result.draft.summary == ["Checkout"]
