"""Years are computed when needed from current periods; overlapping time counts once."""

from datetime import date

import pytest

from src.app.profile.evidence import content_hash, union_years, years_of
from src.db.models import Evidence

TODAY = date(2026, 11, 28)


def _d(value: str) -> date:
    return date.fromisoformat(value)


def test_overlapping_periods_are_counted_once():
    # Two jobs overlapping for one year: 2019-2022 and 2021-2024 cover 5 years, not 6.
    periods = [(_d("2019-01-01"), _d("2022-01-01")), (_d("2021-01-01"), _d("2024-01-01"))]
    assert union_years(periods) == 5.0


def test_adjacent_and_disjoint_periods_add_up():
    adjacent = [(_d("2019-06-01"), _d("2022-03-01")), (_d("2022-03-01"), _d("2026-11-22"))]
    assert union_years(adjacent) == pytest.approx(7.48, abs=0.01)
    disjoint = [(_d("2020-01-01"), _d("2021-01-01")), (_d("2023-01-01"), _d("2024-01-01"))]
    assert union_years(disjoint) == pytest.approx(2.0, abs=0.01)


def test_a_period_inside_another_adds_nothing():
    outer = (_d("2019-01-01"), _d("2024-01-01"))
    assert union_years([outer, (_d("2020-01-01"), _d("2021-01-01"))]) == union_years([outer])


def test_no_periods_means_zero_years():
    assert union_years([]) == 0.0


def _item(label: str, kind: str, **fields: object) -> Evidence:
    base: dict[str, object] = {"periods": [], "based_on": [], "counted_until": None, "active": True}
    return Evidence(label=label, kind=kind, name=label, **(base | fields))


def _years(item: Evidence, *others: Evidence) -> float | None:
    by_label = {row.label: row for row in (item, *others)}
    return years_of(item, by_label, TODAY)


def test_a_skill_takes_its_years_from_the_jobs_it_rests_on_counting_overlaps_once():
    job_a = _item("E1", "experience", periods=[["2019-01-01", "2022-01-01"]])
    job_b = _item("E2", "experience", periods=[["2021-01-01", "2024-01-01"]])
    react = _item("E3", "skill", based_on=["E1", "E2"])

    assert _years(react, job_a, job_b) == 5.0


def test_correcting_a_job_corrects_every_skill_used_there():
    job = _item("E1", "experience", periods=[["2012-03-01", "2026-11-28"]])
    php = _item("E2", "skill", based_on=["E1"])
    assert _years(php, job) == pytest.approx(14.74, abs=0.01)

    job.periods = [["2012-03-01", "2015-07-01"]]  # "I left in June 2015"

    assert _years(php, job) == pytest.approx(3.33, abs=0.01)


def test_an_unconfirmed_ongoing_job_counts_until_the_cv_was_saved():
    job = _item("E1", "experience", periods=[["2011-05-01", None]], counted_until=_d("2014-02-06"))

    assert _years(job) == pytest.approx(2.77, abs=0.01)  # not 15 years


def test_a_confirmed_ongoing_job_keeps_growing():
    job = _item("E1", "experience", periods=[["2022-03-01", None]], counted_until=None)

    assert years_of(job, {}, date(2026, 3, 1)) == pytest.approx(4.0, abs=0.01)
    assert years_of(job, {}, date(2027, 3, 1)) == pytest.approx(5.0, abs=0.01)


def test_studies_prove_a_skill_but_add_no_years():
    degree = _item("E1", "education", periods=[["2011-03-01", "2017-01-01"]])
    python = _item("E2", "skill", based_on=["E1"])

    assert _years(python, degree) is None


def test_an_inactive_job_adds_no_years():
    old_job = _item("E1", "experience", periods=[["2015-01-01", "2020-01-01"]], active=False)
    skill = _item("E2", "skill", based_on=["E1"])

    assert _years(skill, old_job) is None


def test_nothing_counts_after_today():
    job = _item("E1", "experience", periods=[["2025-11-28", "2027-01-01"]])

    assert _years(job) == pytest.approx(1.0, abs=0.01)


def _hash(**changes: object) -> str:
    fields: dict[str, object] = {
        "kind": "skill",
        "name": "React",
        "strength": "detailed",
        "periods": [["2019-06-01", "2022-03-01"]],
        "quote": "x",
        "based_on": ["E1"],
        "counted_until": None,
    }
    return content_hash(**(fields | changes))  # pyright: ignore[reportArgumentType]


def test_content_hash_is_stable():
    assert _hash() == _hash()


@pytest.mark.parametrize(
    "change",
    [
        {"name": "Vue"},
        {"strength": "weak"},
        {"quote": "y"},
        {"kind": "project"},
        {"periods": []},
        {"based_on": ["E1", "E2"]},
        {"cefr": "C1"},
        {"education_status": "completed"},
        {"education_level": "master"},
        {"counted_until": date(2014, 2, 6)},
    ],
)
def test_content_hash_changes_when_any_field_changes(change: dict[str, object]):
    assert _hash(**change) != _hash()
