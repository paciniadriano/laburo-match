"""The application checklist: each item appears only when its data exists."""

from typing import Any

from src.app.drafting.checklist import application_checklist
from src.app.eligibility.result import DISCLAIMER
from src.db.models import Job, RunJob
from src.models.drafting import Answer, DraftContent, Paragraph, Sentence
from src.models.matching import Gap

JOB = Job(url="https://www.getonbrd.com/jobs/acme", apply_url="", salary_text="")


def _row(**columns: Any) -> RunJob:
    fields: dict[str, Any] = {
        "eligibility": "eligible",
        "recruiter_questions": [],
        "flags": [],
        "gaps": [],
        "eligibility_reason": "",
    }
    return RunJob(**(fields | columns))


def _draft(*sentences: Sentence, answers: list[Answer] | None = None) -> DraftContent:
    return DraftContent(
        greeting="",
        sign_off="",
        signature="",
        letter=[Paragraph(sentences=list(sentences))],
        answers=answers or [],
        summary=[],
    )


PLAIN = _draft(Sentence(text="Hello,", evidence_ids=[], gap=""))


def test_with_nothing_to_add_only_the_apply_route_remains():
    assert application_checklist(JOB, _row(), "", PLAIN) == [
        "Apply at https://www.getonbrd.com/jobs/acme."
    ]


def test_the_apply_route_prefers_the_jobs_own_link_and_names_a_stated_email():
    job = Job(url="https://www.getonbrd.com/jobs/acme", apply_url="https://acme.com/careers")

    [route] = application_checklist(job, _row(), "jobs@acme.com", PLAIN)

    assert route == "Apply at https://acme.com/careers (the posting also gives jobs@acme.com)."


def test_a_doubtful_verdict_brings_its_questions_and_the_disclaimer():
    row = _row(eligibility="doubtful", recruiter_questions=["Can I work from Argentina?"])

    items = application_checklist(JOB, row, "", PLAIN)

    assert items[1:] == ["Ask the recruiter: Can I work from Argentina?", DISCLAIMER]
    # An eligible verdict asks nothing, even if questions were stored.
    assert len(application_checklist(JOB, _row(recruiter_questions=["?"]), "", PLAIN)) == 1


def test_pay_and_the_cards_notes_appear_when_they_exist():
    job = Job(url="https://x", apply_url="", salary_text="USD 1,500–2,000 gross per month")
    row = _row(flags=["Contractor"])

    items = application_checklist(job, row, "", PLAIN)

    assert items[1:] == [
        "Pay, as the source declares it: USD 1,500–2,000 gross per month.",
        "Note: Contractor",
    ]


def test_placeholders_and_argued_gaps_come_from_the_draft():
    draft = _draft(
        Sentence(
            text="I have not used Kubernetes, but I run Docker.",
            evidence_ids=["E3"],
            gap="Kubernetes",
        ),
        answers=[
            Answer(
                question="Salary?",
                sentences=[Sentence(text="[To fill in: Salary?]", evidence_ids=[], gap="")],
            )
        ],
    )

    items = application_checklist(JOB, _row(), "", draft)

    assert items[1] == "Fill in the parts of the draft in [brackets]: only you can answer them."
    assert items[2].startswith("Prepare for the interview: expect questions about Kubernetes,")


def test_the_interview_item_adds_the_jobs_main_gaps_after_the_argued_one():
    draft = _draft(Sentence(text="I run Docker.", evidence_ids=["E3"], gap="Kubernetes"))
    gaps = [
        Gap(text=text, required="required", level="missing", reason="no_evidence").model_dump()
        for text in ("Contentful.", "Kubernetes", "GraphQL", "Terraform")
    ]

    [_, interview] = application_checklist(JOB, _row(gaps=gaps), "", draft)

    assert "expect questions about Kubernetes; Contentful; GraphQL, which" in interview


def test_a_job_the_verdict_rules_out_is_drafted_with_the_verdict_first():
    row = _row(eligibility="not_eligible", eligibility_reason="It asks for US residence.")

    items = application_checklist(JOB, row, "", PLAIN)

    assert items[0] == (
        "The verdict says you cannot apply from where you are: It asks for US residence. "
        + DISCLAIMER
    )
    assert items[1].startswith("Apply at ")


def test_a_part_of_a_requirement_also_listed_is_not_named_twice():
    # Carried from phase 6: the argued part and the requirement that holds it were both named.
    draft = _draft(Sentence(text="I run Docker.", evidence_ids=["E3"], gap="Kubernetes"))
    gaps = [
        Gap(text=text, required="required", level="missing", reason="no_evidence").model_dump()
        for text in ("Kubernetes or ECS in production", "GraphQL")
    ]

    [_, interview] = application_checklist(JOB, _row(gaps=gaps), "", draft)

    assert "expect questions about Kubernetes or ECS in production; GraphQL, which" in interview


def test_a_requirement_partly_met_names_only_what_is_missing():
    # "React, Next.js and TypeScript" read as if React were missing to a React developer.
    whole = "React, Next.js and TypeScript in production"
    draft = _draft(Sentence(text="I built React apps.", evidence_ids=["E3"], gap=whole))
    gaps = [
        Gap(
            text=whole,
            required="required",
            level="partial",
            reason="some_parts_short",
            missing=["Next.js"],
        ).model_dump(),
        Gap(
            text="AWS Bedrock, Azure AI Foundry or Vertex AI",
            required="required",
            level="missing",
            reason="no_evidence",
            missing=["AWS Bedrock", "Azure AI Foundry", "Vertex AI"],
        ).model_dump(),  # missing whole: the requirement keeps its "or"
    ]

    [_, interview] = application_checklist(JOB, _row(gaps=gaps), "", draft)

    assert (
        "expect questions about Next.js; AWS Bedrock, Azure AI Foundry or Vertex AI, which"
        in interview
    )
