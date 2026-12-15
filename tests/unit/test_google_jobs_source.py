"""The live Google Jobs source: how it asks SerpApi and how it reads every kind of answer.

Answers are the recorded fixtures served by respx: no credit is spent.
"""

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx

from src.core import clock
from src.sources.base import FIXTURES_DIR, SourceQuery, SourceResult
from src.sources.google_jobs import (
    ACCOUNT_URL,
    COUNTER,
    MARKETS,
    SERPAPI_URL,
    GoogleJobsSource,
    build_request,
    date_tokens,
    distinct_roles,
)

RECORDINGS = FIXTURES_DIR / "google_jobs"
FRONTEND = json.loads((RECORDINGS / "search-1.json").read_text())  # 10 jobs, Argentina
PAGE_2 = json.loads((RECORDINGS / "search-1-page-2.json").read_text())  # its next 10 jobs
# The same answer as the last page Google has: no token, so nothing more is asked.
LAST_PAGE = {**FRONTEND, "serpapi_pagination": {}}
EMPTY = json.loads((RECORDINGS / "search-3.json").read_text())  # "no results", status Success
WEEK_ANSWER = json.loads((RECORDINGS / "search-8.json").read_text())  # "last week": 6 jobs
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def _query(*roles: str, country: str = "AR") -> SourceQuery:
    return SourceQuery(max_jobs=500, target_roles=roles, country=country)


# The fields SerpApi's Account API returned on 2026-12-01 (free plan; personal fields left out).
ACCOUNT = {
    "plan_id": "free",
    "plan_renewal_date": "2026-12-18",
    "searches_per_month": 250,
    "plan_searches_left": 235,
    "extra_credits": 0,
    "total_searches_left": 235,
    "this_month_usage": 15,
}
MIN_LEFT = 50


class Quota:
    """Stands in for the database counter: records each reservation, refuses once `room` is used."""

    def __init__(self, room: int = 100) -> None:
        self.room = room
        self.calls: list[tuple[str, int, str]] = []

    async def __call__(self, name: str, cap: int, period: str) -> bool:
        self.calls.append((name, cap, period))
        if self.room <= 0:
            return False
        self.room -= 1
        return True


@pytest.fixture
async def client():
    async with httpx.AsyncClient() as http:
        yield http


@pytest.fixture(autouse=True)
def account(respx_mock: respx.MockRouter) -> respx.Route:
    """A healthy account unless a test says otherwise; the check costs no search."""
    return respx_mock.get(ACCOUNT_URL).respond(json=ACCOUNT)


MAX_PAGES = 3


def _source(
    client: httpx.AsyncClient,
    key: str = "KEY",
    quota: Quota | None = None,
    depth_seconds: float = 10,
):
    return GoogleJobsSource(
        client,
        key,
        quota or Quota(),
        MIN_LEFT,
        max_pages=MAX_PAGES,
        timeout_seconds=20,
        depth_seconds=depth_seconds,
    )


async def _ask_all(source: GoogleJobsSource, query: SourceQuery) -> SourceResult:
    """As the pipeline does the first time: every request is due, none has a state yet."""
    return await source.fetch(query, {key: None for key in source.request_keys(query)})


def test_argentina_is_asked_in_spanish_with_its_country():
    assert build_request("Front-End Developer", "AR") == {
        "engine": "google_jobs",
        "q": "Front-End Developer",
        "location": "Argentina",
        "gl": "ar",
        "hl": "es",
    }


def test_every_market_has_a_location_and_a_two_letter_language():
    for code, (location, hl) in MARKETS.items():
        assert len(code) == 2 and code.isupper() and location
        assert len(hl) == 2 and hl.islower()


def test_roles_are_asked_once_each_ignoring_case_and_spacing():
    # How many roles a search asks for is the plan's decision (`MAX_SEARCHED_ROLES`).
    roles = ("Frontend Dev", "frontend  dev", "React Developer", "UI Engineer", "Designer", "")
    assert distinct_roles(roles) == ["Frontend Dev", "React Developer", "UI Engineer", "Designer"]


async def test_the_request_carries_the_key_and_the_postings_are_read(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    result = await _ask_all(_source(client), _query("Front-End Developer"))
    assert result.warnings == []
    assert len(result.jobs) == 10
    params = route.calls.last.request.url.params
    assert (params["api_key"], params["hl"], params["gl"]) == ("KEY", "es", "ar")


async def test_one_search_per_distinct_role_and_a_shared_posting_is_kept_once(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    result = await _ask_all(
        _source(client), _query("Front-End Developer", "front-end developer", "React Developer")
    )
    assert sorted(call.request.url.params["q"] for call in route.calls) == [
        "Front-End Developer",
        "React Developer",
    ]
    assert len(result.jobs) == 10  # both answers hold the same 10 postings


async def test_no_results_is_zero_jobs_not_a_failure(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(SERPAPI_URL).respond(json=EMPTY)
    result = await _ask_all(_source(client), _query("AI Engineer"))
    assert (result.jobs, result.warnings) == ([], [])


async def test_a_refused_search_is_a_warning_and_the_other_roles_still_count(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["q"] == "Broken":
            return httpx.Response(200, json={"error": "Invalid location parameter."})
        return httpx.Response(200, json=LAST_PAGE)

    respx_mock.get(SERPAPI_URL).mock(side_effect=answer)
    result = await _ask_all(_source(client), _query("Front-End Developer", "Broken"))
    assert len(result.jobs) == 10
    assert result.warnings == ["'Broken': refused the search: Invalid location parameter."]


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(401), "answered HTTP 401."),
        (httpx.Response(200, text="<html>"), "returned an unreadable answer."),
    ],
)
async def test_a_bad_answer_is_a_warning_that_never_shows_the_key(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient, response: httpx.Response, expected: str
):
    respx_mock.get(SERPAPI_URL).mock(return_value=response)
    result = await _ask_all(_source(client, "SECRET"), _query("Dev"))
    assert result.warnings == [f"'Dev': {expected}"]
    assert "SECRET" not in result.warnings[0]


async def test_a_429_is_not_retried_because_it_means_the_quota_is_spent(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).respond(429)
    result = await _ask_all(_source(client), _query("Dev"))
    assert route.call_count == 1
    assert result.jobs == [] and len(result.warnings) == 1


async def test_a_timeout_is_a_warning(respx_mock: respx.MockRouter, client: httpx.AsyncClient):
    respx_mock.get(SERPAPI_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    result = await _ask_all(_source(client), _query("Dev"))
    assert result.warnings == ["'Dev': did not answer in time."]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (_query("Dev", country="JP"), "is not available for your country yet."),
        (_query("Dev", country=""), "is not available for your country yet."),
        (_query(), "needs a target role to search for."),
    ],
)
async def test_nothing_is_spent_when_google_cannot_be_asked_well(
    respx_mock: respx.MockRouter,
    client: httpx.AsyncClient,
    account: respx.Route,
    query: SourceQuery,
    expected: str,
):
    route = respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    result = await _ask_all(_source(client), query)
    assert route.call_count == 0 and account.call_count == 0
    assert (result.jobs, result.warnings) == ([], [expected])


# --- the quota: the account says how much is left, the counter guards concurrent searches ----


async def test_each_search_reserves_against_the_plan_period_with_the_reserve_kept(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient, account: respx.Route
):
    respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    quota = Quota()
    await _ask_all(_source(client, quota=quota), _query("Front-End Developer", "React Developer"))
    assert account.call_count == 1  # once per search, not per request
    assert account.calls.last.request.url.params["api_key"] == "KEY"
    # cap = 250 a month minus the 50 kept in reserve; the period is named by the renewal date
    assert quota.calls == [(COUNTER, 200, "2026-12-18")] * 2


async def test_below_the_reserve_google_is_skipped_and_nothing_is_spent(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient, account: respx.Route
):
    account.respond(json={**ACCOUNT, "plan_searches_left": 49})
    route = respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    quota = Quota()
    result = await _ask_all(_source(client, quota=quota), _query("Dev"))
    assert route.call_count == 0 and quota.calls == []
    assert result.warnings == [
        "only 49 searches left until 2026-12-18 (50 kept in reserve); skipped."
    ]


async def test_paid_extra_credits_are_never_counted_as_room(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient, account: respx.Route
):
    account.respond(json={**ACCOUNT, "plan_searches_left": 0, "extra_credits": 500})
    route = respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    result = await _ask_all(_source(client), _query("Dev"))
    assert route.call_count == 0 and len(result.warnings) == 1


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401),
        httpx.Response(200, json={"plan_searches_left": "lots"}),
        httpx.Response(200, json={**ACCOUNT, "plan_renewal_date": ""}),
    ],
)
async def test_an_account_that_cannot_be_read_skips_google_instead_of_spending_blind(
    respx_mock: respx.MockRouter,
    client: httpx.AsyncClient,
    account: respx.Route,
    response: httpx.Response,
):
    account.mock(return_value=response)
    route = respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    result = await _ask_all(_source(client), _query("Dev"))
    assert route.call_count == 0 and result.jobs == []
    assert len(result.warnings) == 1 and result.warnings[0].startswith("could not check")


async def test_an_account_check_that_times_out_skips_google(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient, account: respx.Route
):
    account.mock(side_effect=httpx.ReadTimeout("slow"))
    route = respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    result = await _ask_all(_source(client, "SECRET"), _query("Dev"))
    assert route.call_count == 0
    assert result.warnings == [
        "could not check the search quota (did not answer in time.); skipped."
    ]


async def test_a_full_counter_stops_that_search_and_keeps_what_others_found(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    result = await _ask_all(
        _source(client, quota=Quota(room=1)), _query("Front-End Dev", "React Dev")
    )
    assert route.call_count == 1
    assert len(result.jobs) == 10
    assert len(result.warnings) == 1
    assert result.warnings[0].endswith(": search limit for this period reached; skipped.")


# --- behind the query index ------------------------------------------------------------------


def test_one_request_key_per_distinct_role_and_none_without_a_market():
    source = _source(httpx.AsyncClient())
    assert source.request_keys(_query("Front-End Developer", "frontend  developer", "QA")) == [
        "frontend developer|AR|es",
        "qa|AR|es",
    ]
    assert source.request_keys(_query("Dev", country="JP")) == []


async def test_only_the_due_keys_are_asked(respx_mock: respx.MockRouter, client: httpx.AsyncClient):
    route = respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    query = _query("Front-End Developer", "React Developer")
    await _source(client).fetch(query, {"react developer|AR|es": None})
    assert [call.request.url.params["q"] for call in route.calls] == ["React Developer"]


async def test_a_first_answer_comes_back_with_its_jobs_and_a_state_holding_the_week_tokens(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    with clock.freeze(NOW):
        result = await _ask_all(_source(client), _query("Front-End Developer"))
    answer = result.answered["frontend developer|AR|es"]
    assert len(answer.external_ids) == 10
    assert answer.state["week"] == date_tokens(FRONTEND, "es")["week"]
    assert answer.state["last_full_at"] == NOW.isoformat()


async def test_a_due_key_with_tokens_asks_only_for_last_week(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).respond(json=WEEK_ANSWER)
    week = date_tokens(FRONTEND, "es")["week"]
    state = {
        "week": week,
        "fetched_at": (NOW - timedelta(days=6)).isoformat(),
        "last_full_at": (NOW - timedelta(days=6)).isoformat(),
        "empty_incrementals": 0,
    }
    with clock.freeze(NOW):
        result = await _source(client).fetch(
            _query("Front-End Developer"), {"frontend developer|AR|es": state}
        )
    params = route.calls.last.request.url.params
    assert (params["q"], params["uds"]) == (week["q"], week["uds"])
    answer = result.answered["frontend developer|AR|es"]
    assert answer.state["last_full_at"] == state["last_full_at"]  # still the old full fetch
    assert len(answer.external_ids) == 6


async def test_a_key_that_failed_is_left_out_of_the_answers_so_it_stays_due(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["q"] == "Broken":
            return httpx.Response(200, json={"error": "Invalid location parameter."})
        return httpx.Response(200, json=LAST_PAGE)

    respx_mock.get(SERPAPI_URL).mock(side_effect=answer)
    result = await _ask_all(_source(client), _query("Front-End Developer", "Broken"))
    assert list(result.answered) == ["frontend developer|AR|es"]


async def test_no_results_is_an_answer_so_the_key_is_fresh_until_next_week(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(SERPAPI_URL).respond(json=EMPTY)
    result = await _ask_all(_source(client), _query("AI Engineer"))
    assert result.answered["ai engineer|AR|es"].external_ids == ()


def _state_fetched(days_ago: int) -> dict:
    tokens = date_tokens(FRONTEND, "es")
    return {
        **tokens,
        "fetched_at": (NOW - timedelta(days=days_ago)).isoformat(),
        "last_full_at": (NOW - timedelta(days=days_ago)).isoformat(),
        "empty_incrementals": 0,
    }


async def test_after_a_long_gap_the_key_asks_last_month_with_one_search(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).respond(json=LAST_PAGE)
    quota = Quota()
    with clock.freeze(NOW):
        result = await _source(client, quota=quota).fetch(
            _query("Front-End Developer"), {"frontend developer|AR|es": _state_fetched(21)}
        )
    month = date_tokens(FRONTEND, "es")["month"]
    assert [call.request.url.params["uds"] for call in route.calls] == [month["uds"]]
    assert len(quota.calls) == 1
    assert "frontend developer|AR|es" in result.answered


# --- depth: more pages of a role while Google still has them ---------------------------------


def _page(answer: dict, token: str) -> dict:
    """A recorded answer whose next page is named by `token` ("" = Google offers none)."""
    return {**answer, "serpapi_pagination": {"next_page_token": token} if token else {}}


def _pages(*answers: dict):
    """Serve page 1 to a request without a token and page N to the token "pN"."""

    def answer(request: httpx.Request) -> httpx.Response:
        token = request.url.params.get("next_page_token", "p1")
        return httpx.Response(200, json=answers[int(token[1:]) - 1])

    return answer


async def test_a_full_page_with_a_token_asks_the_next_page_with_the_same_query(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).mock(
        side_effect=_pages(_page(FRONTEND, "p2"), _page(PAGE_2, ""))
    )
    quota = Quota()
    result = await _ask_all(_source(client, quota=quota), _query("Front-End Developer"))
    first, second = (call.request.url.params for call in route.calls)
    assert "next_page_token" not in first
    assert second["next_page_token"] == "p2"
    assert {k: v for k, v in second.items() if k != "next_page_token"} == dict(first)
    assert len(quota.calls) == 2  # every page is a search: each one is reserved
    assert len(result.jobs) == 20
    assert len(result.answered["frontend developer|AR|es"].external_ids) == 20


async def test_a_short_page_ends_the_role_even_when_google_offers_a_token(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    # A "last week" answer came with 6 jobs and still a token: a short page means nothing more.
    route = respx_mock.get(SERPAPI_URL).mock(
        side_effect=_pages(_page(FRONTEND, "p2"), _page(WEEK_ANSWER, "p3"), _page(PAGE_2, ""))
    )
    result = await _ask_all(_source(client), _query("Front-End Developer"))
    assert route.call_count == 2
    assert result.warnings == []


async def test_a_role_never_asks_more_than_max_pages(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    always_full = [_page(FRONTEND, f"p{n + 2}") for n in range(MAX_PAGES + 2)]
    route = respx_mock.get(SERPAPI_URL).mock(side_effect=_pages(*always_full))
    result = await _ask_all(_source(client), _query("Front-End Developer"))
    assert route.call_count == MAX_PAGES
    assert len(result.answered["frontend developer|AR|es"].external_ids) == 10  # same 10 jobs


async def test_each_role_pages_on_its_own(respx_mock: respx.MockRouter, client: httpx.AsyncClient):
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["q"] == "QA":
            return httpx.Response(200, json=EMPTY)
        return _pages(_page(FRONTEND, "p2"), _page(PAGE_2, ""))(request)

    route = respx_mock.get(SERPAPI_URL).mock(side_effect=answer)
    await _ask_all(_source(client), _query("Front-End Developer", "QA"))
    asked = sorted(
        (call.request.url.params["q"], call.request.url.params.get("next_page_token", ""))
        for call in route.calls
    )
    assert asked == [("Front-End Developer", ""), ("Front-End Developer", "p2"), ("QA", "")]


async def test_a_failed_later_page_keeps_what_came_and_the_key_counts_as_answered(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    def answer(request: httpx.Request) -> httpx.Response:
        if "next_page_token" in request.url.params:
            return httpx.Response(503)
        return httpx.Response(200, json=_page(FRONTEND, "p2"))

    respx_mock.get(SERPAPI_URL).mock(side_effect=answer)
    with clock.freeze(NOW):
        result = await _ask_all(_source(client), _query("Front-End Developer"))
    assert len(result.jobs) == 10
    assert result.warnings == ["'Front-End Developer' page 2: answered HTTP 503."]
    answer_ = result.answered["frontend developer|AR|es"]
    assert len(answer_.external_ids) == 10
    assert answer_.state["week"] == date_tokens(FRONTEND, "es")["week"]  # from page 1


async def test_a_full_counter_stops_the_paging_and_keeps_page_one(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).mock(
        side_effect=_pages(_page(FRONTEND, "p2"), _page(PAGE_2, ""))
    )
    result = await _ask_all(_source(client, quota=Quota(room=1)), _query("Front-End Developer"))
    assert route.call_count == 1
    assert len(result.jobs) == 10
    assert result.warnings == [
        "'Front-End Developer' page 2: search limit for this period reached; skipped."
    ]
    assert "frontend developer|AR|es" in result.answered


async def test_no_page_starts_once_the_time_for_paging_is_used(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).mock(
        side_effect=_pages(_page(FRONTEND, "p2"), _page(PAGE_2, ""))
    )
    result = await _ask_all(_source(client, depth_seconds=0), _query("Front-End Developer"))
    assert route.call_count == 1
    assert result.warnings == []  # Google may have more; nothing went wrong


async def test_a_date_filtered_answer_pages_with_its_filter(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).mock(
        side_effect=_pages(_page(FRONTEND, "p2"), _page(PAGE_2, ""))
    )
    with clock.freeze(NOW):
        await _source(client).fetch(
            _query("Front-End Developer"), {"frontend developer|AR|es": _state_fetched(21)}
        )
    month = date_tokens(FRONTEND, "es")["month"]
    assert [call.request.url.params["uds"] for call in route.calls] == [month["uds"]] * 2
