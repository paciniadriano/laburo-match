import re
from pathlib import Path

import pytest

from src.app.matching.explain import REASON_TEXT, _years, not_stated, verdict_line
from src.config.constants import AVOIDED_STACK, PREFILTER_REASON_TEXT
from src.db.models import Job, RunJob
from tests.factories import make_facts, make_requirement, make_restriction

LEVEL_CODE = Path(__file__).resolve().parents[2] / "src" / "app" / "matching"


def test_every_reason_the_level_code_can_give_has_words():
    """A new reason code without words would show the code itself to the user."""
    source = "".join((LEVEL_CODE / name).read_text() for name in ("levels.py", "code_types.py"))
    codes = set(re.findall(r'"([a-z]+_[a-z_]+)"', source)) | set(
        re.findall(r'reason="([a-z]+)"', source)
    )

    assert codes and codes <= set(REASON_TEXT), codes - set(REASON_TEXT)


def _job(modality: str = "unknown", residence: str = "", office: str = "") -> Job:
    return Job(modality=modality, residence_text=residence, office_text=office)


@pytest.mark.parametrize(
    ("facts", "job", "expected"),
    [
        (make_facts(work_modality="unknown"), _job(),
         "Whether the job is remote, hybrid or on-site"),
        (make_facts(), _job("remote"), "From which countries you may work"),
        (make_facts(work_modality="hybrid"), _job(), "Where the office is"),
        (make_facts(requirements=[make_requirement(required="unspecified")]), _job("remote"),
         "Which requirements are mandatory"),
    ],
)  # fmt: skip
def test_what_the_posting_leaves_unsaid(facts, job, expected):  # type: ignore[no-untyped-def]
    assert expected in not_stated(facts, job)


def test_what_the_source_declares_is_not_unsaid():
    """Get on Board's own fields answer where to work from and where the office is."""
    remote = not_stated(make_facts(), _job("remote", residence="anywhere"))
    hybrid = not_stated(make_facts(work_modality="hybrid"), _job("hybrid", office="Santiago"))
    restricted = not_stated(make_facts(restrictions=[make_restriction()]), _job("remote"))

    assert "From which countries you may work" not in remote + restricted
    assert "Where the office is" not in hybrid


def test_years_column_says_when_the_cv_shows_no_years():
    assert _years(2.6667, 5, "partial") == "2.7 of 5 years"
    assert _years(None, 3, "partial") == "asks for 3 years; your CV does not show how many"
    assert _years(None, 3, "missing") == "asks for 3 years"
    assert _years(None, 0, "missing") == ""


def test_a_job_left_out_for_an_avoided_technology_still_says_whether_the_user_fits():
    """It was judged, unlike a prefilter discard: the verdict line keeps what the user may want
    to know about a posting they paste on purpose."""
    row = RunJob(
        prefilter_reason=AVOIDED_STACK,
        eligibility="eligible",
        fit_band="medium",
        requirements_met=3,
        requirements_scored=5,
        gaps=[],
    )

    line = verdict_line(row, PREFILTER_REASON_TEXT[AVOIDED_STACK])

    assert line.startswith("Left out of your list: Requires a technology you said you do not")
    assert "You may apply; medium fit." in line


def test_a_level_the_job_site_declares_is_not_unsaid():
    job = _job("remote")
    job.declared_seniority = "senior"

    assert "The seniority it is for" in not_stated(make_facts(), _job("remote"))
    assert "The seniority it is for" not in not_stated(make_facts(), job)


def test_a_cv_skill_and_a_told_one_of_the_same_name_are_named_once():
    from src.app.matching.explain import requirement_rows
    from src.db.models import Evidence
    from src.models.matching import RequirementLevel

    node_cv = Evidence(label="E103", kind="skill", name="Node.js")
    node_told = Evidence(label="E74", kind="skill", name="Node.js")
    level = RequirementLevel(level="missing", reason="", related=["E103", "E74"])

    [row] = requirement_rows(
        [make_requirement(text="Backend with Node.js")], [level], [node_cv, node_told]
    )

    assert row.argue_with == ["Node.js"]
