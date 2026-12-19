"""The profile_build runner on the fictional sample CV with a scripted model: no cost, and it
shows both measurement points (what the model proposed, what code kept)."""

import json

from evals.eligibility_run import DATASETS
from evals.suites.profile_build import CvScore, Run, format_report, run_items
from src.models.cv_profile import CvExperience, CvProfileDraft, CvSkill
from tests.fakes.fake_llm import FakeLLM

ITEMS = json.loads((DATASETS / "dev" / "profile_build.json").read_text())["items"]
SAMPLE = [item for item in ITEMS if item["cv"] == "data/samples/sample_cv.pdf"]
SUMMARY = "Frontend engineer with 8+ years building web products"


def draft(experiences: list[CvExperience], skills: list[CvSkill]) -> CvProfileDraft:
    return CvProfileDraft(
        cv_language="en",
        experiences=experiences,
        skills=skills,
        other_items=[],
        languages=[],
        suggested_target_roles=[],
        suggested_seniority="",
        stated_location="",
        stated_citizenships=["AR", "IT"],
    )


def nimbus(company: str = "Nimbus Logistics") -> CvExperience:
    return CvExperience(
        title="Senior Frontend Engineer",
        company=company,
        start="2022-03",
        end="present",
        quote="Senior Frontend Engineer",
        technologies=[],
    )


def react() -> CvSkill:
    return CvSkill(
        name="React",
        strength="detailed",
        quote=SUMMARY,
        used_in_experiences=[0],
        used_in_other=[],
    )


async def test_a_good_reading_scores_and_a_leak_is_split_between_model_and_code(
    fake_llm: FakeLLM,
):
    leaky = CvSkill(
        name="DNI 12.345.678",
        strength="mention",
        quote=SUMMARY,
        used_in_experiences=[],
        used_in_other=[],
    )
    fake_llm.script("profile_build", draft([nimbus()], [react(), leaky]))

    run = await run_items(SAMPLE, concurrency=1)

    (score,) = run.scores
    assert [e.complete for e in score.experiences][0] is True  # Nimbus: company, title, period
    assert sum(e.found for e in score.experiences) == 1  # the other three jobs were not read
    assert score.skills[0] == 1  # React
    assert score.quotes == (3, 3)
    assert score.leaked_by_model == ["12.345.678"]  # the model proposed it...
    assert score.leaked_kept == []  # ...and code dropped it: the gate passes
    assert "must be 0): PASS" in format_report(run)


def test_the_report_fails_the_gate_when_a_personal_identifier_is_kept():
    score = CvScore(
        cv="x.pdf",
        layout="single column",
        experiences=[],
        skills=(0, 0),
        missing_skills=[],
        languages=(0, 0),
        citizenships_ok=True,
        quotes=(0, 0),
        leaked_by_model=["12.345.678"],
        leaked_kept=["12.345.678"],
    )

    text = format_report(Run(scores=[score]))

    assert "must be 0): FAIL 1" in text
    assert "LEAK KEPT: 12.345.678" in text
