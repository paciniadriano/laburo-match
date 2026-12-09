"""A stored draft as the user reads it: plain text, no evidence labels, code's additions first."""

from datetime import date

from src.app.drafting.inputs import draft_context
from src.app.drafting.result import additions_of, draft_result, shown_line
from src.db.models import Evidence, Job
from src.models.drafting import CvSuggestion, DraftContent, Paragraph, Sentence
from src.models.matching import RequirementLevel
from src.models.profile import WritingStyle
from tests.factories import make_requirement


def test_the_draft_reads_as_plain_text():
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
    assert [(s.kind, s.cv_line, s.proposed) for s in result.cv_suggestions] == [
        ("reword", "JS", "JavaScript")
    ]
    assert result.checklist == ["Apply"] and result.status == "done"


def test_a_cv_line_is_shown_without_its_bullet_and_the_pdfs_line_breaks():
    quote = "- Led the migration of the customer portal, cutting the initial load\n  time by 40%."

    assert shown_line(quote) == (
        "Led the migration of the customer portal, cutting the initial load time by 40%."
    )
    assert shown_line("• Next.js") == "Next.js"


def test_the_users_own_additions_come_first_and_the_list_keeps_its_cap():
    told = Evidence(
        label="E4",
        kind="skill",
        name="Spring Boot",
        strength="detailed",
        source="user",
        quote="I used it at Nimbus for billing",
        periods=[],
        based_on=[],
        active=True,
    )
    context = draft_context(
        Job(title="Backend Developer", company="Acme", language="en", raw_text="Spring Boot."),
        [make_requirement(text="Spring Boot")],
        [["Spring Boot"]],
        [RequirementLevel(level="met", reason="", evidence=["E4"])],
        [told],
        WritingStyle(),
        "Skills: Java",
        "en",
        date(2026, 12, 9),
    )
    line = "Built the checkout."
    model = [
        CvSuggestion(kind="reword", cv_quote=line, proposed=line, reason="x", evidence_ids=[])
    ] * 5
    content = DraftContent(letter=[], answers=[], cv_suggestions=model, summary=[])

    stored = {"content": content.model_dump(), "additions": additions_of(context)}
    result = draft_result(Job(title="Backend Developer", company="Acme"), stored, "hint")

    assert len(result.cv_suggestions) == 5
    first = result.cv_suggestions[0]
    assert (first.kind, first.proposed, first.told) == (
        "add",
        "Spring Boot",
        "I used it at Nimbus for billing",
    )


def test_names_the_cv_shows_but_never_writes_follow_what_the_user_told():
    told = Evidence(
        label="E4",
        kind="skill",
        name="Spring Boot",
        strength="detailed",
        source="user",
        quote="I used it at Nimbus for billing",
        periods=[],
        based_on=[],
        active=True,
    )
    job = Evidence(
        label="E1",
        kind="experience",
        name="Backend Developer at Nimbus",
        strength="detailed",
        source="cv",
        quote="Backend Developer at Nimbus",
        periods=[],
        based_on=[],
        active=True,
    )
    context = draft_context(
        Job(
            title="Backend Developer",
            company="Acme",
            language="en",
            raw_text="Spring Boot and Java. Plus: GraphQL.",
        ),
        [
            make_requirement(text="GraphQL", required="nice_to_have"),
            make_requirement(text="Spring Boot and Java"),
        ],
        [["GraphQL"], ["Spring Boot", "Java"]],
        [
            RequirementLevel(level="met", reason="", cv_shown={"GraphQL": ["E1"]}),
            RequirementLevel(
                level="met", reason="", cv_shown={"Spring Boot": ["E1"], "Java": ["E1"]}
            ),
        ],
        [told, job],
        WritingStyle(),
        "Skills: Python",
        "en",
        date(2026, 12, 9),
    )

    shown_by = ["Backend Developer at Nimbus"]
    assert additions_of(context) == [
        {"kind": "add", "name": "Spring Boot", "told": "I used it at Nimbus for billing"},
        {"kind": "term", "name": "Java", "told": "", "shown_by": shown_by},  # required first
        {"kind": "term", "name": "GraphQL", "told": "", "shown_by": shown_by},
    ]  # Spring Boot is told: never a term as well
    content = DraftContent(letter=[], answers=[], cv_suggestions=[], summary=[])
    stored = {"content": content.model_dump(), "additions": additions_of(context)}
    result = draft_result(Job(title="Backend Developer", company="Acme"), stored, "hint")
    assert [(s.kind, s.proposed, s.shown_by) for s in result.cv_suggestions] == [
        ("add", "Spring Boot", []),
        ("term", "Java", shown_by),
        ("term", "GraphQL", shown_by),
    ]
