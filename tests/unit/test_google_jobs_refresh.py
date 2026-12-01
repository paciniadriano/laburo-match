"""How Google Jobs keeps a query fresh: a full fetch first, then "last week" with the tokens the
previous answer gave, and a full fetch again when the tokens may have gone stale."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from src.sources.base import FIXTURES_DIR
from src.sources.google_jobs import (
    build_request,
    next_state,
    plan_request,
    request_key,
    week_filter,
)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
RECORDINGS = FIXTURES_DIR / "google_jobs"


def _answer(name: str) -> dict:
    return json.loads((RECORDINGS / f"{name}.json").read_text())


def _option(answer: dict, filter_name: str, option_name: str) -> dict:
    """The option as the recording has it, found by hand for the expected value."""
    group = next(f for f in answer["filters"] if f["name"] == filter_name)
    return next(o for o in group["options"] if o["name"] == option_name)["parameters"]


WEEK = {"q": "Front-End Developer en la última semana", "uds": "TOKEN"}


def _state(**changes: object) -> dict:
    state: dict = {
        "week": WEEK,
        "fetched_at": (NOW - timedelta(days=6)).isoformat(),
        "last_full_at": (NOW - timedelta(days=6)).isoformat(),
        "empty_incrementals": 0,
    }
    return {**state, **changes}


def test_the_key_is_the_role_as_google_matches_it_plus_the_market():
    assert request_key("Front-End  Developer", "AR") == "front-end developer|AR|es"
    assert request_key("front-end developer", "AR") == request_key("Front-End Developer", "AR")


def test_the_week_tokens_come_from_the_date_filter_of_a_full_answer():
    expected = _option(_answer("search-1"), "Fecha de publicación", "Última semana")
    assert week_filter(_answer("search-1"), "es") == {"q": expected["q"], "uds": expected["uds"]}
    assert "en la última semana" in expected["q"]


def test_in_a_week_answer_the_applied_filter_is_not_mistaken_for_the_date_filter():
    # search-8 also lists a filter named "Última semana" whose option of the same name removes
    # the filter (its `q` has no date phrase); the tokens must come from the date filter.
    tokens = week_filter(_answer("search-8"), "es")
    assert tokens is not None and "en la última semana" in tokens["q"]


def test_english_labels_are_read_too():
    tokens = week_filter(_answer("search-7"), "en")
    assert tokens is not None and tokens["uds"]


@pytest.mark.parametrize(("name", "hl"), [("search-1", "pt"), ("search-3", "es")])
def test_without_known_labels_or_without_filters_there_are_no_tokens(name: str, hl: str):
    assert week_filter(_answer(name), hl) is None


def test_a_request_never_asked_is_a_full_fetch():
    assert plan_request("Front-End Developer", "AR", None, NOW) == (
        build_request("Front-End Developer", "AR"),
        False,
    )


def test_a_recent_request_asks_only_for_last_week_with_its_tokens():
    params, incremental = plan_request("Front-End Developer", "AR", _state(), NOW)
    assert incremental
    assert params == {**build_request("Front-End Developer", "AR"), **WEEK}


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
    params, incremental = plan_request("Front-End Developer", "AR", state, NOW)
    assert not incremental
    assert params == build_request("Front-End Developer", "AR")


def test_after_a_full_fetch_the_state_holds_fresh_tokens_and_the_full_date():
    state = next_state(None, _answer("search-1"), "es", incremental=False, found=10, now=NOW)
    assert state["week"] == week_filter(_answer("search-1"), "es")
    assert state["fetched_at"] == state["last_full_at"] == NOW.isoformat()
    assert state["empty_incrementals"] == 0


def test_an_empty_week_keeps_the_previous_tokens_and_counts_the_empty_answer():
    previous = _state(empty_incrementals=1)
    state = next_state(previous, _answer("search-3"), "es", incremental=True, found=0, now=NOW)
    assert state["week"] == WEEK  # an empty answer carries no filters
    assert state["last_full_at"] == previous["last_full_at"]
    assert state["fetched_at"] == NOW.isoformat()
    assert state["empty_incrementals"] == 2


def test_a_week_with_jobs_resets_the_empty_count():
    previous = _state(empty_incrementals=1)
    state = next_state(previous, _answer("search-8"), "es", incremental=True, found=6, now=NOW)
    assert state["empty_incrementals"] == 0
    assert state["week"] == week_filter(_answer("search-8"), "es")
