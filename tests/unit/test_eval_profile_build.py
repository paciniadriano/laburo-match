"""The profile_build metrics on hand-made readings: each rule fails alone."""

from datetime import date

from evals.metrics.profile_build import (
    ExperienceScore,
    citizenships_match,
    language_recall,
    leaks,
    score_attribution,
    score_experiences,
    skill_recall,
)
from src.app.profile.cv_verify import EvidenceDraft

AS_OF = date(2026, 11, 30)
NIMBUS = {
    "company": "Nimbus",
    "title": "Senior Frontend Engineer",
    "start": "2022-03",
    "end": "present",
}
PAMPA = {"company": "Pampa", "title": "Frontend Developer", "start": "2019-06", "end": "2022-02"}


def job(name: str, start: date, end: date | None) -> EvidenceDraft:
    return EvidenceDraft(
        kind="experience", name=name, quote="q", strength="detailed", periods=[(start, end)]
    )


NIMBUS_READ = job("Senior Frontend Engineer at Nimbus Logistics", date(2022, 3, 1), None)
PAMPA_READ = job("Frontend Developer at Pampa Fintech", date(2019, 6, 1), date(2022, 3, 1))


def test_a_full_match_counts_the_company_by_containment():
    scores = score_experiences([NIMBUS, PAMPA], [NIMBUS_READ, PAMPA_READ], AS_OF)
    assert all(score.complete for score in scores)


def test_a_wrong_date_leaves_the_company_found_but_the_job_incomplete():
    wrong_end = job("Frontend Developer at Pampa Fintech", date(2019, 6, 1), date(2022, 5, 1))
    (score,) = score_experiences([PAMPA], [wrong_end], AS_OF)
    assert (score.found, score.title_ok, score.period_ok, score.complete) == (
        True,
        True,
        False,
        False,
    )


def test_an_open_job_must_stay_open():
    closed = job("Senior Frontend Engineer at Nimbus", date(2022, 3, 1), date(2024, 1, 1))
    (score,) = score_experiences([NIMBUS], [closed], AS_OF)
    assert not score.period_ok


def test_a_wrong_title_is_caught_apart_from_company_and_period():
    other = job("Backend Developer at Pampa", date(2019, 6, 1), date(2022, 3, 1))
    (score,) = score_experiences([PAMPA], [other], AS_OF)
    assert (score.found, score.title_ok, score.period_ok) == (True, False, True)


def test_a_missing_company_scores_nothing_and_a_read_job_is_used_once():
    assert score_experiences([NIMBUS], [], AS_OF) == [
        ExperienceScore("Nimbus", False, False, False)
    ]
    twice = score_experiences([NIMBUS, NIMBUS], [NIMBUS_READ], AS_OF)
    assert [score.found for score in twice] == [True, False]


def skill(name: str) -> EvidenceDraft:
    return EvidenceDraft(kind="skill", name=name, quote="q", strength="mention")


def test_skills_match_ignoring_case_and_punctuation():
    found, total = skill_recall(["Next.js", "Vue.js", "Docker"], [skill("NextJS"), skill("docker")])
    assert (found, total) == (2, 3)


def test_languages_and_citizenships():
    read = [
        EvidenceDraft(kind="language", name="Inglés", quote="q", strength="mention", language="en")
    ]
    assert language_recall([{"language": "en"}, {"language": "pt"}], read) == (1, 2)
    assert citizenships_match(["AR", "IT"], ["IT", "AR"])
    assert not citizenships_match(["AR", "IT"], ["AR"])


def test_a_personal_identifier_is_found_however_it_is_punctuated():
    personal = ["12.345.678", "martina.sosa@example.com", "555-0100"]
    texts = [("Nimbus", "DNI 12345678 in the header"), ("React", "Martina.Sosa@example.com")]
    assert leaks(personal, texts) == ["12.345.678", "martina.sosa@example.com"]
    assert leaks(personal, [("React", "built a library used by 4 teams")]) == []


def test_a_job_without_an_employer_is_matched_by_its_title():
    freelance = {
        "company": "",
        "title": "Freelance Web Developer",
        "start": "2018-01",
        "end": "2020-12",
    }
    read = job("Freelance Web Developer", date(2018, 1, 1), date(2021, 1, 1))
    (score,) = score_experiences([freelance], [read], AS_OF)
    assert score.complete


def tied_skill(name: str, *based_on: str) -> EvidenceDraft:
    return EvidenceDraft(
        kind="skill", name=name, quote=name, strength="detailed", based_on=list(based_on)
    )


CORVID_READ = EvidenceDraft(
    kind="experience",
    name="Backend Engineer at Corvid Labs",
    quote="q",
    strength="detailed",
    ref="experience:0",
)
ALTAMAR_READ = EvidenceDraft(
    kind="experience",
    name="Developer at Altamar",
    quote="q",
    strength="detailed",
    ref="experience:1",
)


def test_a_technology_must_rest_on_every_item_whose_line_names_it():
    labels = [
        {"item": "Corvid Labs", "skills": ["Go", "Docker"]},
        {"item": "Altamar", "skills": ["Docker"]},
    ]
    evidence = [
        CORVID_READ,
        ALTAMAR_READ,
        tied_skill("Go", "experience:0"),
        tied_skill("Docker", "experience:1"),  # rests on Altamar, not on Corvid
    ]
    score = score_attribution(labels, [], evidence)
    assert score.tied == (2, 3)
    assert score.misses == ["Docker not tied to Corvid Labs"]


def test_a_technology_only_in_the_skills_section_rests_on_nothing():
    evidence = [CORVID_READ, tied_skill("Python", "experience:0"), tied_skill("Figma")]
    score = score_attribution([], ["Python", "Figma"], evidence)
    assert score.tied == (1, 2)
    assert score.misses == ["Python tied to an item"]


def test_a_technology_not_read_at_all_is_a_miss_and_names_compare_loosely():
    labels = [{"item": "corvid labs", "skills": ["Node.js", "gRPC", "HP QTP|QuickTest"]}]
    evidence = [
        CORVID_READ,
        tied_skill("NodeJS", "experience:0"),
        tied_skill("QuickTest", "experience:0"),
    ]
    assert score_attribution(labels, [], evidence).misses == ["gRPC not read"]
