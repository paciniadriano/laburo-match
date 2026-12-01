"""How Google Jobs keeps a query fresh: a full fetch first, then "last week" with the tokens the
previous answer gave (plus "last month" after a gap of over two weeks), and a full fetch again
when the tokens may have gone stale."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from src.sources.base import FIXTURES_DIR
from src.sources.google_jobs import (
    build_request,
    date_tokens,
    next_state,
    plan_request,
    request_key,
)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
RECORDINGS = FIXTURES_DIR / "google_jobs"


def _answer(name: str) -> dict:
    return json.loads((RECORDINGS / f"{name}.json").read_text())


def _option(answer: dict, filter_name: str, option_name: str) -> dict:
    """The option as the recording has it, found by hand for the expected value."""
    group = next(f for f in answer["filters"] if f["name"] == filter_name)
    return next(o for o in group["options"] if o["name"] == option_name)["parameters"]


WEEK = {"q": "Front-End Developer en la última semana", "uds": "WEEK-TOKEN"}
MONTH = {"q": "Front-End Developer en el último mes", "uds": "MONTH-TOKEN"}
FULL = build_request("Front-End Developer", "AR")


def _state(**changes: object) -> dict:
    state: dict = {
        "week": WEEK,
        "month": MONTH,
        "fetched_at": (NOW - timedelta(days=6)).isoformat(),
        "last_full_at": (NOW - timedelta(days=6)).isoformat(),
        "empty_incrementals": 0,
    }
    return {**state, **changes}


def test_the_key_is_the_role_as_google_matches_it_plus_the_market():
    assert request_key("Front-End  Developer", "AR") == "front-end developer|AR|es"
    assert request_key("front-end developer", "AR") == request_key("Front-End Developer", "AR")


def test_the_week_and_month_tokens_come_from_the_date_filter_of_a_full_answer():
    answer = _answer("search-1")
    week = _option(answer, "Fecha de publicación", "Última semana")
    month = _option(answer, "Fecha de publicación", "Último mes")
    assert date_tokens(answer, "es") == {
        "week": {"q": week["q"], "uds": week["uds"]},
        "month": {"q": month["q"], "uds": month["uds"]},
    }
    assert "en la última semana" in week["q"] and "en el último mes" in month["q"]


def test_in_a_week_answer_the_applied_filter_is_not_mistaken_for_the_date_filter():
    # search-8 also lists a filter named "Última semana" whose option of the same name removes
    # the filter (its `q` has no date phrase); the tokens must come from the date filter.
    tokens = date_tokens(_answer("search-8"), "es")
    assert "en la última semana" in tokens["week"]["q"]


def test_english_labels_are_read_too():
    tokens = date_tokens(_answer("search-7"), "en")
    assert tokens["week"]["uds"] and tokens["month"]["uds"]


@pytest.mark.parametrize(("name", "hl"), [("search-1", "pt"), ("search-3", "es")])
def test_without_known_labels_or_without_filters_there_are_no_tokens(name: str, hl: str):
    assert date_tokens(_answer(name), hl) == {}


def test_a_request_never_asked_is_a_full_fetch():
    assert plan_request("Front-End Developer", "AR", None, NOW) == [(FULL, False)]


def test_a_recent_request_asks_only_for_last_week_with_its_tokens():
    assert plan_request("Front-End Developer", "AR", _state(), NOW) == [({**FULL, **WEEK}, True)]


@pytest.mark.parametrize("gap_days", [7, 10, 14])
def test_up_to_two_weeks_without_a_search_last_week_is_enough(gap_days: int):
    state = _state(fetched_at=(NOW - timedelta(days=gap_days)).isoformat())
    assert plan_request("Front-End Developer", "AR", state, NOW) == [({**FULL, **WEEK}, True)]


@pytest.mark.parametrize("gap_days", [15, 21, 25, 30])
def test_after_over_two_weeks_last_month_is_asked_too_to_cover_the_gap(gap_days: int):
    state = _state(fetched_at=(NOW - timedelta(days=gap_days)).isoformat())
    assert plan_request("Front-End Developer", "AR", state, NOW) == [
        ({**FULL, **WEEK}, True),
        ({**FULL, **MONTH}, True),
    ]


def test_without_month_tokens_a_long_gap_asks_last_week_only():
    state = _state(month=None, fetched_at=(NOW - timedelta(days=21)).isoformat())
    assert plan_request("Front-End Developer", "AR", state, NOW) == [({**FULL, **WEEK}, True)]


@pytest.mark.parametrize(
    "state",
    [
        _state(week=None),  # the last answer gave no tokens (no labels for its language)
        _state(last_full_at=(NOW - timedelta(days=31)).isoformat()),  # undated jobs, new tokens
        _state(fetched_at=(NOW - timedelta(days=31)).isoformat()),  # tokens may have expired
        _state(empty_incrementals=2),  # two empty weeks in a row: maybe the tokens stopped working
    ],
)
def test_a_full_fetch_comes_back_when_the_week_filter_may_not_be_enough(state: dict):
    assert plan_request("Front-End Developer", "AR", state, NOW) == [(FULL, False)]


def test_after_a_full_fetch_the_state_holds_fresh_tokens_and_the_full_date():
    state = next_state(None, [_answer("search-1")], "es", incremental=False, found=10, now=NOW)
    tokens = date_tokens(_answer("search-1"), "es")
    assert (state["week"], state["month"]) == (tokens["week"], tokens["month"])
    assert state["fetched_at"] == state["last_full_at"] == NOW.isoformat()
    assert state["empty_incrementals"] == 0


def test_an_empty_week_keeps_the_previous_tokens_and_counts_the_empty_answer():
    previous = _state(empty_incrementals=1)
    state = next_state(previous, [_answer("search-3")], "es", incremental=True, found=0, now=NOW)
    assert (state["week"], state["month"]) == (WEEK, MONTH)  # an empty answer has no filters
    assert state["last_full_at"] == previous["last_full_at"]
    assert state["fetched_at"] == NOW.isoformat()
    assert state["empty_incrementals"] == 2


def test_a_week_with_jobs_resets_the_empty_count():
    previous = _state(empty_incrementals=1)
    state = next_state(previous, [_answer("search-8")], "es", incremental=True, found=6, now=NOW)
    assert state["empty_incrementals"] == 0
    assert state["week"] == date_tokens(_answer("search-8"), "es")["week"]


def test_with_two_answers_the_tokens_come_from_whichever_has_them():
    answers = [_answer("search-3"), _answer("search-8")]  # an empty week, then a month answer
    state = next_state(_state(), answers, "es", incremental=True, found=6, now=NOW)
    assert state["week"] == date_tokens(_answer("search-8"), "es")["week"]
