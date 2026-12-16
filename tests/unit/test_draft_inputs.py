"""What the draft tasks read: evidence by label, a job's years never rounded up, the job's
requirements with how the candidate meets them, and the gaps a letter may argue."""

from datetime import date
from typing import Any

from src.app.drafting.inputs import draft_context
from src.config.constants import LETTER_MAX_WORDS
from src.db.models import Evidence, Job
from src.models.matching import RequirementLevel
from src.models.profile import WritingStyle
from tests.factories import make_requirement

TODAY = date(2026, 12, 8)


def _item(label: str, kind: str, name: str, **columns: Any) -> Evidence:
    fields: dict[str, Any] = {"strength": "detailed", "periods": [], "based_on": [], "quote": ""}
    fields |= {"source": "cv", "active": True} | columns
    return Evidence(label=label, kind=kind, name=name, **fields)


JOB_ITEM = _item(
    "E1",
    "experience",
    "Frontend Engineer at Nimbus",
    periods=[["2022-01-01", "2026-12-01"]],  # 4.91 years: shown as 4.9
    quote="Built the checkout in React",
)
REACT = _item("E2", "skill", "React", based_on=["E1"], quote="React")
DOCKER = _item("E3", "skill", "Docker", strength="weak", quote="Docker (basic)")
SPRING = _item("E4", "skill", "Spring Boot", source="user", quote="used it at Nimbus")
OLD = _item("E5", "skill", "jQuery", active=False)

POSTING = Job(title="Frontend Developer", company="Acme", language="es", raw_text="Buscamos…")


def _context(style: WritingStyle | None = None, examples: tuple[str, ...] = (), sign_off: str = ""):
    requirements = [
        make_requirement(text="React", min_years=3),
        make_requirement(text="Kubernetes or ECS", required="nice_to_have"),
    ]
    atoms = [["React"], ["Kubernetes", "ECS"]]
    levels = [
        RequirementLevel(level="met", reason="", years=4.96, evidence=["E1", "E2"]),
        RequirementLevel(level="missing", reason="", missing=["Kubernetes", "ECS"], related=["E3"]),
    ]
    return draft_context(
        POSTING,
        requirements,
        atoms,
        levels,
        [JOB_ITEM, REACT, DOCKER, SPRING, OLD],
        style or WritingStyle(),
        "CV text",
        "en",
        TODAY,
        examples,
        sign_off,
    )


def test_the_sections_come_in_the_order_the_prompts_describe():
    text = _context().text

    headers = [line for line in text.splitlines() if line.startswith("## ")]
    assert headers == [
        "## EVIDENCE",
        "## INTRODUCTION",
        "## STYLE",
        "## JOB",
        "## CV",
        "## POSTING",
    ]


def test_the_letters_the_user_corrected_come_last_and_only_when_there_are_any():
    text = _context(examples=("Hola equipo de Nimbus:", "Hi Orbit team,")).text

    headers = [line for line in text.splitlines() if line.startswith("## ")]
    assert headers[-2:] == ["## POSTING", "## STYLE EXAMPLES"]
    assert text.endswith("## STYLE EXAMPLES\nHola equipo de Nimbus:\n\n---\n\nHi Orbit team,")


def test_a_jobs_years_are_never_rounded_up():
    context = _context()

    assert context.job_years == {"E1": 4.9}
    assert "E1 | experience | Frontend Engineer at Nimbus | 4.9 years; ended 2026-12 | Built" in (
        context.text
    )
    assert "years asked 3, counted 4.9" in context.text  # 4.96 counted, shown as 4.9


def test_the_introduction_gives_the_years_of_every_job_together_and_the_main_jobs():
    # The model never adds years up: 2016–2019 and 2019–2022 overlap in nothing, 2022 on with
    # Nimbus; the latest job is the one that ends last, the longest the one with most years.
    pampa = _item("E6", "experience", "Developer at Pampa", periods=[["2016-06-01", "2022-01-01"]])
    delta = _item("E7", "experience", "Intern at Delta", periods=[["2016-01-01", "2016-07-01"]])
    context = draft_context(
        POSTING, [], [], [], [JOB_ITEM, pampa, delta], WritingStyle(), "CV", "en", TODAY
    )

    assert context.total_years == 10.9  # 2016-01-01 to 2026-12-01, the overlap counted once
    assert "Years of work in total: 10.9" in context.text
    assert "Latest job: E1 | Frontend Engineer at Nimbus" in context.text
    assert "Longest job: E6 | Developer at Pampa | 5.5 years" in context.text


def test_without_dated_jobs_there_is_no_introduction():
    context = draft_context(POSTING, [], [], [], [REACT], WritingStyle(), "CV", "en", TODAY)

    assert "## INTRODUCTION" not in context.text and context.total_years is None


def test_evidence_lines_say_where_a_skill_was_used_how_basic_it_is_and_who_said_it():
    context = _context()

    assert "E2 | skill | React | used at E1 | React" in context.text
    assert "E3 | skill | Docker | basic | Docker (basic)" in context.text
    assert "E4 | skill | Spring Boot | told by the user | used it at Nimbus" in context.text
    assert "jQuery" not in context.text and set(context.evidence) == {"E1", "E2", "E3", "E4"}


def test_requirements_cite_labels_and_only_unmet_ones_are_gaps():
    context = _context()

    assert "- [required] React: met; evidence E1, E2; years asked 3, counted 4.9" in context.text
    assert "missing parts: Kubernetes, ECS; related (hints): E3" in context.text
    assert context.gaps == ("Kubernetes or ECS", "Kubernetes", "ECS")
    assert context.atoms == ("React", "Kubernetes", "ECS")


def test_the_style_is_passed_and_where_the_user_may_work_is_not():
    # A draft never states authorization or location: a model without them cannot.
    text = _context(WritingStyle(tone="casual", signature="Ana")).text

    assert "Tone casual" in text and "Signature: Ana" in text
    assert f"Length: at most {LETTER_MAX_WORDS} words" in text
    assert "Citizenships" not in text and "authorization" not in text.lower()


def test_the_sign_off_of_the_corrected_letters_is_a_fact_of_the_style():
    text = _context(sign_off="Thank you for your time,").text

    style = text.split("## STYLE\n")[1].split("\n\n")[0]
    assert style.endswith(
        "Sign-off in their corrected letters in this language: Thank you for your time, "
        "(unless the style notes say otherwise)"
    )
    assert "Sign-off" not in _context().text


def test_their_own_paragraphs_show_their_voice_before_the_letters_they_corrected():
    told = " ".join(["Llevé el checkout de punta a punta y aprendí a hablar con negocio."] * 3)
    short = _item("E6", "skill", "Python", source="user", quote="Python lo usé en Publicis")
    long_told = _item("E7", "skill", "Payments", source="user", quote=told)
    about = _item("E8", "about", "About me", source="user", quote="Armo sitios que usa gente.")
    cv_long = _item("E9", "project", "Shop", quote=told)  # the CV's words are a résumé's
    context = draft_context(
        POSTING,
        [],
        [],
        [],
        [JOB_ITEM, short, long_told, about, cv_long],
        WritingStyle(),
        "CV",
        "es",
        TODAY,
        ("Hola equipo:",),
    )

    headers = [line for line in context.text.splitlines() if line.startswith("## ")]
    assert headers[-3:] == ["## POSTING", "## THEIR WRITING", "## STYLE EXAMPLES"]
    own = context.text.split("## THEIR WRITING\n")[1].split("\n\n## ")[0]
    assert own == f"Armo sitios que usa gente.\n\n---\n\n{told}"  # about first; no short answer


def test_without_paragraphs_of_their_own_there_is_no_such_section():
    assert "## THEIR WRITING" not in _context().text


def test_a_job_line_says_whether_it_ended_whatever_the_cv_still_says():
    # The CV said "2024 – Present" after the user ended the job, and the letter spoke of it in
    # the present tense: the line carries the end the profile holds now.
    ended = _item(
        "E1",
        "experience",
        "Lead Engineer at Svitla",
        periods=[["2024-07-01", "2026-08-01"]],
        quote="2024 – Present",
    )
    ongoing = _item(
        "E6", "experience", "Engineer at Kopius", periods=[["2025-01-01", None]], quote="Kopius"
    )
    unconfirmed = _item(
        "E7",
        "experience",
        "Developer at PSF",
        periods=[["2019-01-01", None]],
        counted_until=date(2021, 3, 1),
        quote="PSF",
    )
    text = draft_context(
        POSTING, [], [], [], [ended, ongoing, unconfirmed], WritingStyle(), "CV", "en", TODAY
    ).text

    assert "E1 | experience | Lead Engineer at Svitla | 2.0 years; ended 2026-08 |" in text
    assert "E6 | experience | Engineer at Kopius | 1.9 years; ongoing |" in text
    assert "E7 | experience | Developer at PSF | 2.1 years; not confirmed as ongoing |" in text
