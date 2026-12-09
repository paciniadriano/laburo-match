"""A stored draft as the user reads it: plain text, no evidence labels, highlights as they are."""

from src.app.drafting.result import draft_result
from src.db.models import Job
from src.models.drafting import CvSuggestion, DraftContent, Paragraph, Sentence


def test_the_draft_reads_as_plain_text_and_a_highlight_proposes_no_rewrite():
    content = DraftContent(
        letter=[
            Paragraph(sentences=[Sentence(text="Hello,", evidence_ids=[], gap="")]),
            Paragraph(
                sentences=[
                    Sentence(text="I built the checkout.", evidence_ids=["E1"], gap=""),
                    Sentence(text="It serves 10,000 merchants.", evidence_ids=["E1"], gap=""),
                ]
            ),
        ],
        answers=[],
        cv_suggestions=[
            CvSuggestion(
                kind="highlight",
                cv_quote="Mentored 3 juniors; ran code reviews.",
                proposed="Mentored 3 juniors and ran code reviews.",
                reason="Mentoring",
                evidence_ids=["E1"],
            ),
            CvSuggestion(
                kind="reword",
                cv_quote="JS",
                proposed="JavaScript",
                reason="JavaScript",
                evidence_ids=["E2"],
            ),
        ],
        summary=["Checkout"],
    )
    job = Job(title="Frontend Developer", company="Acme")

    result = draft_result(job, {"content": content.model_dump(), "checklist": ["Apply"]}, "hint")

    assert result.letter == "Hello,\n\nI built the checkout. It serves 10,000 merchants."
    assert [(s.kind, s.proposed) for s in result.cv_suggestions] == [
        ("highlight", ""),
        ("reword", "JavaScript"),
    ]
    assert result.checklist == ["Apply"] and result.status == "done"
