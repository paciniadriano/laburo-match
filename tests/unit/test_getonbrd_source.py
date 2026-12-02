from datetime import UTC, datetime

import httpx
import pytest
import respx

from src.sources.base import SourceQuery
from src.sources.getonbrd import (
    ALWAYS,
    BASE_URL,
    CATEGORY_WORDS,
    GetOnBoardSource,
    categories_for,
    declared_residence,
    normalize_modality,
    parse_job,
)
from tests.factories import gob_item, gob_page

JOBS_URL = f"{BASE_URL}/categories/programming/jobs"
QUERY = SourceQuery(max_jobs=500)


class Sleeps:
    """Records waits instead of sleeping, so retry tests run instantly."""

    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


@pytest.fixture
async def client():
    async with httpx.AsyncClient() as http:
        yield http


async def test_a_job_is_normalized_with_attribution_and_the_fixture_text_layout(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(JOBS_URL).respond(json=gob_page([gob_item("tech-lead-ff58")]))

    result = await GetOnBoardSource(client).fetch(QUERY)

    (job,) = result.jobs
    assert result.warnings == []
    assert (job.source, job.external_id, job.title) == (
        "getonbrd",
        "tech-lead-ff58",
        "Frontend Engineer",
    )
    assert job.company == "Acme"
    assert job.url == "https://www.getonbrd.com/jobs/tech-lead-ff58"  # the attribution link
    assert job.apply_url == job.url  # applicants are sent to Get on Board
    assert job.location_text == "Chile"
    assert job.language == "es"
    assert job.posted_at == datetime.fromtimestamp(1795535105, UTC)
    assert job.body == (
        "[description_headline]\nRequirements\n\n"
        "[description]\nReact experience\n- TypeScript\n\n"
        "[projects]\nWe build payments.\n\n"
        "[functions]\n- Build UIs\n\n"
        "[desirable]\nGraphQL\n\n"
        "[benefits]\n- Remote work"
    )


async def test_sections_without_text_are_left_out(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(JOBS_URL).respond(json=gob_page([gob_item(desirable="", benefits=None)]))

    (job,) = (await GetOnBoardSource(client).fetch(QUERY)).jobs

    assert "[desirable]" not in job.body
    assert "[benefits]" not in job.body


async def test_pages_are_requested_one_at_a_time_until_the_last(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(JOBS_URL).mock(
        side_effect=[
            httpx.Response(200, json=gob_page([gob_item("a")], page=1, total_pages=2)),
            httpx.Response(200, json=gob_page([gob_item("b")], page=2, total_pages=2)),
        ]
    )

    result = await GetOnBoardSource(client).fetch(QUERY)

    assert [job.external_id for job in result.jobs] == ["a", "b"]
    first, second = (call.request.url.params for call in route.calls)
    assert (first["page"], second["page"]) == ("1", "2")
    assert first["per_page"] == "120"
    assert first["expand"] == '["company","location_tenants"]'


async def test_it_stops_asking_for_pages_once_it_has_enough_jobs(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(JOBS_URL).respond(
        json=gob_page([gob_item("a"), gob_item("b"), gob_item("c")], total_pages=9)
    )

    result = await GetOnBoardSource(client).fetch(SourceQuery(max_jobs=2))

    assert [job.external_id for job in result.jobs] == ["a", "b"]
    assert route.call_count == 1


async def test_a_429_waits_for_retry_after_and_tries_again(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(JOBS_URL).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(200, json=gob_page([gob_item("a")])),
        ]
    )
    sleeps = Sleeps()

    result = await GetOnBoardSource(client, sleep=sleeps).fetch(QUERY)

    assert sleeps.waits == [7.0]
    assert len(result.jobs) == 1
    assert result.warnings == []


async def test_a_429_without_retry_after_uses_the_default_wait_and_gives_up_after_two_retries(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(JOBS_URL).respond(429)
    sleeps = Sleeps()

    result = await GetOnBoardSource(client, sleep=sleeps).fetch(QUERY)

    assert route.call_count == 3  # the first try plus two retries
    assert sleeps.waits == [5.0, 5.0]
    assert result.jobs == []
    assert "limiting requests" in result.warnings[0]


async def test_a_timeout_on_a_later_page_keeps_what_was_already_fetched(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(JOBS_URL).mock(
        side_effect=[
            httpx.Response(200, json=gob_page([gob_item("a")], page=1, total_pages=2)),
            httpx.ReadTimeout("slow"),
        ]
    )

    result = await GetOnBoardSource(client).fetch(QUERY)

    assert [job.external_id for job in result.jobs] == ["a"]
    assert result.warnings == ["did not answer in time."]


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(500), "HTTP 500"),
        (httpx.Response(200, text="<html>maintenance</html>"), "unreadable"),
        (httpx.Response(200, json=["not", "an", "object"]), "unreadable"),
    ],
    ids=["server_error", "not_json", "wrong_shape"],
)
async def test_a_bad_answer_becomes_a_warning_not_an_exception(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient, response: httpx.Response, expected: str
):
    respx_mock.get(JOBS_URL).mock(return_value=response)

    result = await GetOnBoardSource(client).fetch(QUERY)

    assert result.jobs == []
    assert expected in result.warnings[0]


async def test_a_network_error_becomes_a_warning(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(JOBS_URL).mock(side_effect=httpx.ConnectError("no route"))

    result = await GetOnBoardSource(client).fetch(QUERY)

    assert result.jobs == []
    assert "ConnectError" in result.warnings[0]


async def test_a_malformed_job_is_skipped_and_counted_without_losing_the_others(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    broken = {"id": "x", "attributes": {"title": "No link"}, "links": {}}
    respx_mock.get(JOBS_URL).respond(json=gob_page([gob_item("ok"), broken, "garbage"]))

    result = await GetOnBoardSource(client).fetch(QUERY)

    assert [job.external_id for job in result.jobs] == ["ok"]
    assert result.warnings == ["2 malformed job(s) skipped."]


@pytest.mark.parametrize(
    ("roles", "expected"),
    [
        (("Frontend Developer",), ("programming",)),
        (("QA Automation Engineer",), ("sysadmin-devops-qa", "programming")),
        (("Analista de Datos",), ("data-science-analytics", "programming")),
        (("Diseñadora UX/UI",), ("design-ux", "programming")),
        (
            ("Machine Learning Engineer", "DevOps"),
            (
                "sysadmin-devops-qa",
                "machine-learning-ai",
                "programming",
            ),
        ),
        ((), ("programming",)),
    ],
)
def test_categories_follow_the_roles_and_programming_is_always_asked_last(roles, expected):
    assert categories_for(roles) == expected


def test_only_known_category_names_ever_reach_the_url():
    hostile = ("../../admin qa", "programming/../x", "data?page=1")

    assert set(categories_for(hostile)) <= {ALWAYS, *CATEGORY_WORDS}


async def test_each_category_of_the_roles_is_fetched_and_a_job_in_two_is_returned_once(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(JOBS_URL).respond(json=gob_page([gob_item("same"), gob_item("dev")]))
    respx_mock.get(f"{BASE_URL}/categories/sysadmin-devops-qa/jobs").respond(
        json=gob_page([gob_item("qa"), gob_item("same")])
    )

    result = await GetOnBoardSource(client).fetch(
        SourceQuery(max_jobs=50, target_roles=("QA Engineer",))
    )

    # The role's own category first, so a full search trims the catch-all, not the QA jobs.
    assert [job.external_id for job in result.jobs] == ["qa", "same", "dev"]


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ("fully_remote", "remote"),
        ("remote_local", "remote"),  # never read as "you must live here"
        ("hybrid", "hybrid"),
        ("no_remote", "onsite"),
        ("something_new", "unknown"),
        (None, "unknown"),
    ],
)
def test_the_declared_modality_is_normalized(declared: object, expected: str):
    assert normalize_modality(declared) == expected


def test_a_parsed_job_carries_the_declared_modality():
    job = parse_job(gob_item(remote_modality="hybrid"))
    assert job is not None and job.modality == "hybrid"


def _tenants(*names: str) -> dict[str, object]:
    return {
        "data": [{"id": n.lower(), "type": "country", "attributes": {"name": n}} for n in names]
    }


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        ({"remote_modality": "fully_remote"}, "anywhere"),  # "reside anywhere in the world"
        (
            {"remote_modality": "remote_local", "location_tenants": _tenants("Chile", "Argentina")},
            "Chile, Argentina",  # "candidates must reside in Chile or Argentina"
        ),
        (  # an old recording without expanded names: not declared, never guessed
            {"remote_modality": "remote_local", "location_tenants": {"data": [{"id": 1}]}},
            "",
        ),
        ({"remote_modality": "hybrid", "location_tenants": _tenants("Chile")}, ""),
    ],
)
def test_who_may_apply_is_read_from_the_declared_policy(attributes: dict, expected: str):
    assert declared_residence(attributes) == expected


def test_a_parsed_job_carries_who_may_apply():
    job = parse_job(gob_item(remote_modality="remote_local", location_tenants=_tenants("Chile")))
    assert job is not None and (job.modality, job.residence_text) == ("remote", "Chile")
