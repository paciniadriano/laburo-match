"""Code decides what part of the model's reading of a CV becomes evidence."""

from datetime import date
from typing import Literal

from src.app.profile.cv_verify import EvidenceDraft, verify_cv_draft
from src.models.cv_profile import (
    Cefr,
    CvExperience,
    CvLanguage,
    CvOtherItem,
    CvProfileDraft,
    CvSkill,
)

TODAY = date(2026, 11, 28)

# Fictional CV text, the way it comes out of a PDF.
CV_TEXT = """Ana Ejemplo
Example City, Example Region, Argentina · DNI 12.345.678
Frontend Developer · Example Fintech · Jun 2019 – Feb 2022
- Built the payments flows in React and Redux.
Freelance Web Developer · Self-employed · Jan 2021 – Dec 2022
- Built websites with React for small businesses.
Systems Engineering, Example University · 2011 – 2017 (incomplete)
- Thesis: a recommender system in Python.
Skills: React, Python, Docker (basic)
English: C1 (Cambridge C1 Advanced)
Inglés avanzado
"""


def _job(title: str, company: str, start: str, end: str, quote: str) -> CvExperience:
    return CvExperience(
        title=title, company=company, start=start, end=end, quote=quote, technologies=[]
    )


def _skill(name: str, strength: str, quote: str, jobs=(), others=()) -> CvSkill:
    return CvSkill(
        name=name,
        strength=strength,  # type: ignore[arg-type]
        quote=quote,
        used_in_experiences=list(jobs),
        used_in_other=list(others),
    )


def _draft(**overrides: object) -> CvProfileDraft:
    base = CvProfileDraft(
        cv_language="en",
        experiences=[
            _job(
                "Frontend Developer",
                "Example Fintech",
                "2019-06",
                "2022-02",
                "Frontend Developer · Example Fintech",
            ),
            _job(
                "Freelance Web Developer",
                "",
                "2021-01",
                "2022-12",
                "Freelance Web Developer · Self-employed",
            ),
        ],
        skills=[],
        other_items=[
            CvOtherItem(
                kind="education",
                name="Systems Engineering",
                start="2011",
                end="2017",
                level="bachelor",
                status="incomplete",
                quote="Systems Engineering, Example University",
                technologies=[],
            ),
        ],
        languages=[],
        suggested_target_roles=["Frontend Engineer"],
        suggested_seniority="mid",
        stated_location="Example City, Example Region, Argentina",
        stated_citizenships=["ar"],
    )
    return base.model_copy(update=overrides)


def _named(evidence: list[EvidenceDraft], name: str) -> EvidenceDraft:
    return next(item for item in evidence if item.name == name)


def test_an_item_whose_quote_is_not_in_the_cv_is_dropped():
    draft = _draft(skills=[_skill("Kubernetes", "detailed", "Ran Kubernetes clusters", jobs=[0])])

    result = verify_cv_draft(draft, CV_TEXT, TODAY)

    assert "Kubernetes" not in {item.name for item in result.evidence}
    assert result.inferred.dropped_unverified == 1


def test_a_skill_rests_on_the_kept_jobs_that_use_it_and_copies_no_dates():
    # Position 7 does not exist: only items that survived verification can support a skill.
    draft = _draft(
        skills=[_skill("React", "detailed", "Built the payments flows in React", jobs=[0, 1, 7])]
    )

    react = _named(verify_cv_draft(draft, CV_TEXT, TODAY).evidence, "React")

    # Its years are computed from these jobs when needed, so a corrected job corrects it.
    assert react.based_on == ["experience:0", "experience:1"]
    assert react.periods == []


def test_a_technology_an_item_names_rests_on_that_item():
    # Read item by item, so a long skills list cannot lose a job's whole "Tech stack:" line.
    jobs = _draft().experiences
    jobs[0] = jobs[0].model_copy(update={"technologies": ["React", "Redux"]})
    studies = _draft().other_items
    studies[0] = studies[0].model_copy(update={"technologies": ["Python"]})
    draft = _draft(
        experiences=jobs,
        other_items=studies,
        skills=[_skill("React", "mention", "Skills: React, Python")],
    )

    evidence = verify_cv_draft(draft, CV_TEXT, TODAY).evidence

    react = _named(evidence, "React")  # the skills list's mention, upgraded and tied
    assert (react.strength, react.based_on) == ("detailed", ["experience:0"])
    assert _named(evidence, "Redux").based_on == ["experience:0"]
    assert _named(evidence, "Python").based_on == ["other:0"]


def test_a_technology_not_written_as_is_or_of_a_dropped_item_is_left_out():
    jobs = _draft().experiences
    jobs[0] = jobs[0].model_copy(update={"technologies": ["ReactJS"]})  # the CV says "React"
    jobs[1] = jobs[1].model_copy(update={"quote": "Not in the CV", "technologies": ["React"]})
    draft = _draft(experiences=jobs)

    result = verify_cv_draft(draft, CV_TEXT, TODAY)

    assert [item.name for item in result.evidence if item.kind == "skill"] == []
    assert result.inferred.dropped_unverified == 1  # the job; a technology is never counted


def test_an_item_with_a_personal_identifier_is_dropped_even_if_verbatim():
    draft = _draft(
        other_items=[
            CvOtherItem(
                kind="other",
                name="Identity",
                start="",
                end="",
                level="",
                status="",
                quote="DNI 12.345.678",
                technologies=[],
            ),
        ]
    )

    result = verify_cv_draft(draft, CV_TEXT, TODAY)

    assert all("12.345.678" not in item.quote for item in result.evidence)
    assert result.inferred.dropped_personal == 1


def test_a_language_listed_twice_is_one_item_and_the_certificate_wins():
    draft = _draft(
        languages=[
            CvLanguage(
                language="en",
                name="Inglés",
                stated_level="avanzado",
                certificate="",
                cefr_estimate="C1",
                quote="Inglés avanzado",
            ),
            CvLanguage(
                language="EN",
                name="English",
                stated_level="C1",
                certificate="Cambridge C1 Advanced",
                cefr_estimate="C1",
                quote="English: C1 (Cambridge C1 Advanced)",
            ),
        ]
    )

    languages = [e for e in verify_cv_draft(draft, CV_TEXT, TODAY).evidence if e.kind == "language"]

    assert len(languages) == 1
    assert (languages[0].language, languages[0].level_source) == ("en", "certificate")


def test_a_skill_from_studies_is_real_evidence_without_professional_years():
    draft = _draft(
        skills=[_skill("Python", "detailed", "a recommender system in Python", others=[0])]
    )

    python = _named(verify_cv_draft(draft, CV_TEXT, TODAY).evidence, "Python")

    assert python.strength == "detailed"
    # It rests on the degree, which proves the skill but adds no years of professional work.
    assert (python.based_on, python.periods) == (["other:0"], [])


def test_detailed_without_any_kept_support_becomes_a_mention():
    # It points to a job that does not exist (position 7) instead of a real one.
    draft = _draft(skills=[_skill("React", "detailed", "Skills: React", jobs=[7])])

    assert _named(verify_cv_draft(draft, CV_TEXT, TODAY).evidence, "React").strength == "mention"


def test_a_skill_listed_twice_is_merged_and_keeps_the_strongest_reading():
    draft = _draft(
        skills=[
            _skill("React", "mention", "Skills: React"),
            _skill("react", "detailed", "Built websites with React", jobs=[1]),
        ]
    )

    skills = [e for e in verify_cv_draft(draft, CV_TEXT, TODAY).evidence if e.kind == "skill"]

    assert len(skills) == 1
    assert (skills[0].strength, skills[0].quote) == ("detailed", "Built websites with React")
    assert skills[0].based_on == ["experience:1"]


def test_education_keeps_its_level_and_status():
    education = _named(verify_cv_draft(_draft(), CV_TEXT, TODAY).evidence, "Systems Engineering")

    assert (education.education_level, education.education_status) == ("bachelor", "incomplete")


def test_inferred_fields_are_cleaned():
    draft = _draft(
        stated_location="Calle Falsa 123, Example City",
        stated_citizenships=["ar", "AR", "Argentine"],
    )

    inferred = verify_cv_draft(draft, CV_TEXT, TODAY).inferred

    assert inferred.stated_location == "Example City"
    assert inferred.stated_citizenships == ["AR"]
    assert inferred.suggested_seniority == "mid"


def test_present_in_an_old_cv_means_the_day_it_was_saved():
    saved = date(2014, 2, 6)
    draft = _draft(
        other_items=[],
        experiences=[
            _job(
                "Frontend Developer",
                "Example Fintech",
                "2011-05",
                "present",
                "Frontend Developer · Example Fintech",
            ),
        ],
    )

    result = verify_cv_draft(draft, CV_TEXT, today=TODAY, document_date=saved)

    job = _named(result.evidence, "Frontend Developer at Example Fintech")
    # Still open, counted until the day the CV was saved (2.8 years, not 15) until confirmed.
    assert (job.periods, job.counted_until) == ([(date(2011, 5, 1), None)], saved)
    assert result.inferred.counted_until == saved


def test_a_saved_date_older_than_the_cv_itself_is_a_placeholder():
    # Some PDF tools write 2000-01-01 for reproducible builds; this CV mentions 2019 to 2022.
    result = verify_cv_draft(_draft(), CV_TEXT, today=TODAY, document_date=date(2000, 1, 1))

    assert result.inferred.counted_until == TODAY
    job = _named(result.evidence, "Frontend Developer at Example Fintech")
    assert job.periods == [(date(2019, 6, 1), date(2022, 3, 1))]


def _english(certificate: str, stated: str, estimate: Cefr | Literal[""]) -> CvProfileDraft:
    return _draft(
        languages=[
            CvLanguage(
                language="en",
                name="English",
                stated_level=stated,
                certificate=certificate,
                cefr_estimate=estimate,
                quote="English: C1 (Cambridge C1 Advanced)",
            ),
        ]
    )


def test_a_certificate_the_table_knows_beats_the_models_reading():
    english = _named(
        verify_cv_draft(_english("B2 First", "", "C1"), CV_TEXT, TODAY).evidence, "English"
    )

    assert (english.cefr, english.level_source) == ("B2", "certificate")


def test_a_score_in_the_stated_level_still_counts():
    english = _named(
        verify_cv_draft(_english("IELTS", "8.5", ""), CV_TEXT, TODAY).evidence, "English"
    )

    assert english.cefr == "C2"


def test_an_unknown_certificate_keeps_the_models_reading():
    draft = _english("International English Test", "B2", "B2")

    english = _named(verify_cv_draft(draft, CV_TEXT, TODAY).evidence, "English")

    assert (english.cefr, english.level_source) == ("B2", "certificate")
