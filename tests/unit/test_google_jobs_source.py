"""The live Google Jobs source: how it asks SerpApi and how it reads every kind of answer.

Answers are the recorded fixtures served by respx: no credit is spent.
"""

import json

import httpx
import pytest
import respx

from src.sources.base import FIXTURES_DIR, SourceQuery
from src.sources.google_jobs import (
    MARKETS,
    MAX_ROLES,
    SERPAPI_URL,
    GoogleJobsSource,
    build_request,
    distinct_roles,
)

RECORDINGS = FIXTURES_DIR / "google_jobs"
FRONTEND = json.loads((RECORDINGS / "search-1.json").read_text())  # 10 jobs, Argentina
EMPTY = json.loads((RECORDINGS / "search-3.json").read_text())  # "no results", status Success


def _query(*roles: str, country: str = "AR") -> SourceQuery:
    return SourceQuery(max_jobs=500, target_roles=roles, country=country)


@pytest.fixture
async def client():
    async with httpx.AsyncClient() as http:
        yield http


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


def test_roles_are_asked_once_each_ignoring_case_and_spacing_and_capped():
    roles = ("Frontend Dev", "frontend  dev", "React Developer", "UI Engineer", "Designer", "")
    assert distinct_roles(roles) == ["Frontend Dev", "React Developer", "UI Engineer"]
    assert len(distinct_roles(roles)) == MAX_ROLES


async def test_the_request_carries_the_key_and_the_postings_are_read(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).respond(json=FRONTEND)
    result = await GoogleJobsSource(client, "KEY").fetch(_query("Front-End Developer"))
    assert result.warnings == []
    assert len(result.jobs) == 10
    params = route.calls.last.request.url.params
    assert (params["api_key"], params["hl"], params["gl"]) == ("KEY", "es", "ar")


async def test_one_search_per_distinct_role_and_a_shared_posting_is_kept_once(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).respond(json=FRONTEND)
    result = await GoogleJobsSource(client, "KEY").fetch(
        _query("Front-End Developer", "front-end developer", "React Developer")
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
    result = await GoogleJobsSource(client, "KEY").fetch(_query("AI Engineer"))
    assert (result.jobs, result.warnings) == ([], [])


async def test_a_refused_search_is_a_warning_and_the_other_roles_still_count(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["q"] == "Broken":
            return httpx.Response(200, json={"error": "Invalid location parameter."})
        return httpx.Response(200, json=FRONTEND)

    respx_mock.get(SERPAPI_URL).mock(side_effect=answer)
    result = await GoogleJobsSource(client, "KEY").fetch(_query("Front-End Developer", "Broken"))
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
    result = await GoogleJobsSource(client, "SECRET").fetch(_query("Dev"))
    assert result.warnings == [f"'Dev': {expected}"]
    assert "SECRET" not in result.warnings[0]


async def test_a_429_is_not_retried_because_it_means_the_quota_is_spent(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(SERPAPI_URL).respond(429)
    result = await GoogleJobsSource(client, "KEY").fetch(_query("Dev"))
    assert route.call_count == 1
    assert result.jobs == [] and len(result.warnings) == 1


async def test_a_timeout_is_a_warning(respx_mock: respx.MockRouter, client: httpx.AsyncClient):
    respx_mock.get(SERPAPI_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    result = await GoogleJobsSource(client, "KEY").fetch(_query("Dev"))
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
    respx_mock: respx.MockRouter, client: httpx.AsyncClient, query: SourceQuery, expected: str
):
    route = respx_mock.get(SERPAPI_URL).respond(json=FRONTEND)
    result = await GoogleJobsSource(client, "KEY").fetch(query)
    assert route.call_count == 0
    assert (result.jobs, result.warnings) == ([], [expected])
