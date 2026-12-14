"""A stored draft as the user reads it: plain text, no evidence labels, and CV suggestions code
builds: what the user told, by the CV's place where they used it, then the names the CV shows
but never writes."""

from datetime import date
from typing import Any

from src.app.drafting.inputs import draft_context
from src.app.drafting.letter import letter_text
from src.app.drafting.result import additions_of, draft_result
from src.db.models import Evidence, Job
from src.models.drafting import CvSuggestionOut, DraftContent, Paragraph, Sentence
from src.models.matching import RequirementLevel
from src.models.profile import WritingStyle
from tests.factories import make_requirement

NIMBUS = "Backend Developer at Nimbus"
POSTING = "Spring Boot, Kafka, Python and Java. Plus: GraphQL. React.js."


def _item(label: str, name: str, **columns: Any) -> Evidence:
    fields: dict[str, Any] = {
        "kind": "skill",
        "strength": "detailed",
        "source": "user",
        "quote": name,
        "periods": [],
        "based_on": [],
        "active": True,
    }
    return Evidence(label=label, name=name, **(fields | columns))


EVIDENCE = [
    _item("E1", NIMBUS, kind="experience", source="cv"),
    _item("E4", "Spring Boot", quote="I used it at Nimbus for billing", based_on=["E1"]),
    _item("E5", "Kafka", quote="Kafka for our events at Nimbus", based_on=["E1"]),
    _item("E6", "Python", quote="I learned it in courses"),
    _item("E7", "React", source="cv"),
]


def _suggestions(
    *requirements: tuple[str, str, dict[str, list[str]]], posting: str = POSTING
) -> list[CvSuggestionOut]:
    """One requirement per (text, necessity, the parts the CV shows with their labels), as the
    stored draft shows them."""
    context = draft_context(
        Job(title="Backend Developer", company="Acme", language="en", raw_text=posting),
        [make_requirement(text=text, required=required) for text, required, _ in requirements],
        [[text] for text, _, _ in requirements],
        [RequirementLevel(level="met", reason="", cv_shown=shown) for _, _, shown in requirements],
        EVIDENCE,
        WritingStyle(),
        "Skills: Java, React",
        "en",
        date(2026, 12, 9),
    )
    content = DraftContent(
        greeting="", sign_off="", signature="", letter=[], answers=[], summary=[]
    )
    stored = {"content": content.model_dump(), "additions": additions_of(context)}
    return draft_result(Job(title="Backend Developer", company="Acme"), stored, "").cv_suggestions


def test_the_draft_reads_as_plain_text():
    content = DraftContent(
        greeting="",
        sign_off="",
        signature="",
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
        summary=["Checkout"],
    )
    job = Job(title="Frontend Developer", company="Acme")

    result = draft_result(job, {"content": content.model_dump(), "checklist": ["Apply"]}, "hint")

    assert result.letter == "Hello,\n\nI built the checkout. It serves 10,000 merchants."
    assert result.cv_suggestions == [] and result.checklist == ["Apply"]


def test_what_the_user_told_comes_by_place_then_the_names_the_cv_never_writes():
    suggestions = _suggestions(
        ("Spring Boot", "required", {}),
        ("Python", "required", {}),
        ("Kafka", "unspecified", {}),
        ("GraphQL", "nice_to_have", {"GraphQL": ["E1"]}),
        ("Java", "required", {"Java": ["E1"]}),  # the CV writes it
        ("React.js", "required", {"React.js": ["E7"]}),  # a variant of React, which it holds
    )

    assert [(s.kind, s.items, s.place) for s in suggestions] == [
        ("add", ["Spring Boot", "Kafka"], NIMBUS),  # one edit of the Nimbus job
        ("add", ["Python"], ""),  # nothing in the CV shows where: a projects or courses section
        ("term", ["GraphQL"], ""),
    ]
    assert suggestions[0].told == [
        "I used it at Nimbus for billing",
        "Kafka for our events at Nimbus",
    ]
    assert suggestions[2].shown_by == [NIMBUS]


def test_the_suggestions_keep_their_cap():
    names = [f"Tool{n}" for n in range(7)]

    suggestions = _suggestions(
        *((name, "required", {name: ["E1"]}) for name in names), posting=" ".join(names)
    )

    assert [s.items for s in suggestions] == [[name] for name in names[:5]]


def test_the_letter_is_laid_out_by_code_greeting_alone_and_the_name_under_the_sign_off():
    content = DraftContent(
        greeting="Hello Acme team,",
        sign_off="Thank you for your time,",
        signature="Martina Sosa",
        letter=[
            Paragraph(sentences=[Sentence(text="I read your posting.", evidence_ids=[], gap="")]),
            Paragraph(
                sentences=[
                    Sentence(text="I built the portal.", evidence_ids=["E1"], gap=""),
                    Sentence(text="It is 40% faster.", evidence_ids=["E1"], gap=""),
                ]
            ),
        ],
        answers=[],
        summary=[],
    )

    assert letter_text(content) == (
        "Hello Acme team,\n\nI read your posting.\n\nI built the portal. It is 40% faster.\n\n"
        "Thank you for your time,\nMartina Sosa"
    )
    emptied = content.model_copy(update={"greeting": "", "sign_off": ""})
    assert letter_text(emptied).startswith("I read your posting.")
    assert letter_text(emptied).endswith("faster.\n\nMartina Sosa")
