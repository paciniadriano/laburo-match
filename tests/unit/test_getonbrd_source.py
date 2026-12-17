from datetime import UTC, datetime

import httpx
import pytest
import respx

from src.sources.base import RequestAnswer, SourceQuery, SourceResult
from src.sources.getonbrd import (
    ALWAYS,
    BASE_URL,
    CATEGORY_WORDS,
    MAX_PAGES_PER_CATEGORY,
    OUT_OF_TIME,
    TOO_MANY_PAGES,
    GetOnBoardSource,
    categories_for,
    declared_offices,
    declared_residence,
    declared_salary,
    normalize_modality,
    page_params,
    parse_job,
)
from tests.factories import gob_item, gob_page

JOBS_URL = f"{BASE_URL}/categories/programming/jobs"
QUERY = SourceQuery(max_jobs=500)


async def _fetch(source: GetOnBoardSource, query: SourceQuery) -> SourceResult:
    """As a search asks it when every category of the query is due."""
    return await source.fetch(query, dict.fromkeys(source.request_keys(query)))


class Sleeps:
    """Records waits instead of sleeping, so retry tests run instantly."""

    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


class FakeTimer:
    """A clock the fake API moves forward, so time-limit tests run instantly."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
async def client():
    async with httpx.AsyncClient() as http:
        yield http


async def test_a_job_is_normalized_with_attribution_and_the_fixture_text_layout(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(JOBS_URL).respond(json=gob_page([gob_item("tech-lead-ff58")]))

    result = await _fetch(GetOnBoardSource(client), QUERY)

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

    (job,) = (await _fetch(GetOnBoardSource(client), QUERY)).jobs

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

    result = await _fetch(GetOnBoardSource(client), QUERY)

    assert [job.external_id for job in result.jobs] == ["a", "b"]
    first, second = (call.request.url.params for call in route.calls)
    assert (first["page"], second["page"]) == ("1", "2")
    assert first["per_page"] == "120"
    assert first["expand"] == '["company","location_tenants","location_regions","location_cities"]'


async def test_every_due_category_is_read_whole_however_many_jobs_the_search_asks_for(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    """A category cut short is not answered, so under the 24-hour rule its jobs would stop
    showing as if Get on Board no longer listed them: the source reads whole categories."""
    qa = respx_mock.get(f"{BASE_URL}/categories/sysadmin-devops-qa/jobs").mock(
        side_effect=[
            httpx.Response(200, json=gob_page([gob_item("q1"), gob_item("q2")], 1, 2)),
            httpx.Response(200, json=gob_page([gob_item("q3")], 2, 2)),
        ]
    )
    respx_mock.get(JOBS_URL).respond(json=gob_page([gob_item("p1")]))
    query = SourceQuery(max_jobs=2, target_roles=("QA Engineer",))

    result = await _fetch(GetOnBoardSource(client), query)

    assert qa.call_count == 2
    assert {job.external_id for job in result.jobs} == {"q1", "q2", "q3", "p1"}
    assert set(result.answered) == {"sysadmin-devops-qa", "programming"}
    assert result.warnings == []


async def test_a_category_past_the_page_limit_says_so_and_is_not_answered(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(JOBS_URL).respond(json=gob_page([gob_item("a")], total_pages=99))

    result = await _fetch(GetOnBoardSource(client), QUERY)

    assert route.call_count == MAX_PAGES_PER_CATEGORY
    assert result.answered == {}
    assert result.warnings == [TOO_MANY_PAGES.format(category="programming")]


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

    result = await _fetch(GetOnBoardSource(client, sleep=sleeps), QUERY)

    assert sleeps.waits == [7.0]
    assert len(result.jobs) == 1
    assert result.warnings == []


async def test_a_429_without_retry_after_uses_the_default_wait_and_gives_up_after_two_retries(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(JOBS_URL).respond(429)
    sleeps = Sleeps()

    result = await _fetch(GetOnBoardSource(client, sleep=sleeps), QUERY)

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

    result = await _fetch(GetOnBoardSource(client), QUERY)

    assert [job.external_id for job in result.jobs] == ["a"]
    assert result.warnings == ["did not answer in time."]
    # Half a category proves nothing about the jobs it did not reach: not answered.
    assert result.answered == {}


async def test_a_category_read_in_full_is_answered_with_every_job_it_returned(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(JOBS_URL).mock(
        side_effect=[
            httpx.Response(200, json=gob_page([gob_item("a")], page=1, total_pages=2)),
            httpx.Response(200, json=gob_page([gob_item("b")], page=2, total_pages=2)),
        ]
    )

    result = await _fetch(GetOnBoardSource(client), QUERY)

    assert result.answered == {"programming": RequestAnswer(("a", "b"), {})}


async def test_only_the_due_categories_are_asked(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    qa = respx_mock.get(f"{BASE_URL}/categories/sysadmin-devops-qa/jobs").respond(
        json=gob_page([gob_item("qa")])
    )
    query = SourceQuery(max_jobs=50, target_roles=("QA Engineer",))
    source = GetOnBoardSource(client)

    result = await source.fetch(query, {"sysadmin-devops-qa": None})  # programming is fresh

    assert source.request_keys(query) == ["sysadmin-devops-qa", "programming"]
    assert qa.call_count == 1  # and no route for programming: asking it would raise
    assert list(result.answered) == ["sysadmin-devops-qa"]


async def test_a_key_that_is_not_one_of_its_categories_is_never_requested(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    # No routes: any request would raise, so reaching the end proves none was sent.
    result = await GetOnBoardSource(client).fetch(QUERY, {"../../admin": None})

    assert result.jobs == [] and result.answered == {}
    assert "unknown category" in result.warnings[0]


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

    result = await _fetch(GetOnBoardSource(client), QUERY)

    assert result.jobs == []
    assert expected in result.warnings[0]


async def test_a_network_error_becomes_a_warning(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(JOBS_URL).mock(side_effect=httpx.ConnectError("no route"))

    result = await _fetch(GetOnBoardSource(client), QUERY)

    assert result.jobs == []
    assert "ConnectError" in result.warnings[0]


async def test_a_malformed_job_is_skipped_and_counted_without_losing_the_others(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    broken = {"id": "x", "attributes": {"title": "No link"}, "links": {}}
    respx_mock.get(JOBS_URL).respond(json=gob_page([gob_item("ok"), broken, "garbage"]))

    result = await _fetch(GetOnBoardSource(client), QUERY)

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

    result = await _fetch(
        GetOnBoardSource(client), SourceQuery(max_jobs=50, target_roles=("QA Engineer",))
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
        (  # no country named: the regions are where candidates must reside
            {
                "remote_modality": "remote_local",
                "location_tenants": {"data": []},
                "location_regions": _tenants("Sudamérica", "Centroamérica"),
            },
            "Sudamérica, Centroamérica",
        ),
        (  # countries named: they are the list, the broader regions are not added
            {
                "remote_modality": "remote_local",
                "location_tenants": _tenants("Chile"),
                "location_regions": _tenants("Sudamérica"),
            },
            "Chile",
        ),
        ({"remote_modality": "hybrid", "location_tenants": _tenants("Chile")}, ""),
    ],
)
def test_who_may_apply_is_read_from_the_declared_policy(attributes: dict, expected: str):
    assert declared_residence(attributes) == expected


def test_a_parsed_job_carries_who_may_apply():
    job = parse_job(gob_item(remote_modality="remote_local", location_tenants=_tenants("Chile")))
    assert job is not None and (job.modality, job.residence_text) == ("remote", "Chile")


def _cities(*places: tuple[str, str]) -> dict[str, object]:
    """`location_cities` as the API expands it."""
    return {
        "data": [
            {"id": str(n), "type": "tenant_city", "attributes": {"name": name, "country": country}}
            for n, (name, country) in enumerate(places, start=1)
        ]
    }


def test_every_page_asks_for_the_office_cities():
    assert "location_cities" in str(page_params(1)["expand"])


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        (
            {"remote_modality": "hybrid", "location_cities": _cities(("Santiago", "Chile"))},
            "Santiago, Chile",
        ),
        (  # several offices: any of them
            {
                "remote_modality": "no_remote",
                "location_cities": _cities(("Santiago", "Chile"), ("Valparaíso", "Chile")),
            },
            "Santiago, Chile; Valparaíso, Chile",
        ),
        (  # a remote job has no office to go to
            {"remote_modality": "fully_remote", "location_cities": _cities(("Lima", "Peru"))},
            "",
        ),
        (  # cities not expanded: not declared, never guessed
            {"remote_modality": "hybrid", "location_cities": {"data": [{"id": 1}]}},
            "",
        ),
        ({"remote_modality": "hybrid"}, ""),
    ],
)
def test_the_office_of_a_hybrid_or_on_site_job_is_read_from_the_declared_cities(
    attributes: dict, expected: str
):
    assert declared_offices(attributes) == expected


def test_a_parsed_job_carries_its_declared_office():
    job = parse_job(
        gob_item(remote_modality="hybrid", location_cities=_cities(("Montevideo", "Uruguay")))
    )
    assert job is not None and job.office_text == "Montevideo, Uruguay"


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        ({"min_salary": 1500, "max_salary": 2000}, "USD 1,500–2,000 gross per month"),
        ({"min_salary": 3000, "max_salary": 3000}, "USD 3,000 gross per month"),
        ({"min_salary": 1200}, "from USD 1,200 gross per month"),
        ({"max_salary": 900}, "up to USD 900 gross per month"),
        ({"min_salary": None, "max_salary": 0}, ""),  # not declared
        ({"min_salary": "1500"}, ""),  # not a number: never guessed
        ({}, ""),
    ],
)
def test_the_pay_is_read_from_the_declared_range(attributes: dict, expected: str):
    assert declared_salary(attributes) == expected


def test_a_parsed_job_carries_its_declared_pay():
    job = parse_job(gob_item(min_salary=900, max_salary=1200))
    assert job is not None and job.salary_text == "USD 900–1,200 gross per month"


async def test_no_page_starts_after_the_time_limit_and_what_was_not_read_stays_unconfirmed(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    timer = FakeTimer()

    def slow_page(request: httpx.Request) -> httpx.Response:
        timer.now += 7  # each page takes 7 s
        return httpx.Response(200, json=gob_page([gob_item(request.url.path.split("/")[-2])]))

    route = respx_mock.get(url__regex=rf"{BASE_URL}/categories/.+/jobs").mock(side_effect=slow_page)
    query = SourceQuery(max_jobs=500, target_roles=("QA Engineer", "Data Analyst"))
    assert categories_for(query.target_roles) == (
        "sysadmin-devops-qa",
        "data-science-analytics",
        ALWAYS,
    )

    result = await _fetch(GetOnBoardSource(client, fetch_seconds=12, timer=timer), query)

    assert route.call_count == 2  # programming would have started at 14 s
    assert list(result.answered) == ["sysadmin-devops-qa", "data-science-analytics"]
    assert result.warnings == [OUT_OF_TIME]  # its jobs stay hidden, and the user is told


async def test_a_429_is_not_waited_out_when_the_wait_does_not_fit_in_the_time_left(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    timer = FakeTimer()

    def limited(request: httpx.Request) -> httpx.Response:
        timer.now += 10
        return httpx.Response(429, headers={"Retry-After": "7"})

    route = respx_mock.get(JOBS_URL).mock(side_effect=limited)
    sleeps = Sleeps()
    source = GetOnBoardSource(client, fetch_seconds=12, sleep=sleeps, timer=timer)

    result = await _fetch(source, QUERY)

    assert (route.call_count, sleeps.waits) == (1, [])  # 7 s of wait with 2 s left
    assert result.answered == {}
    assert "limiting requests" in result.warnings[0]


@pytest.mark.parametrize(
    ("modality", "expected"),
    [
        ({"data": {"id": 1, "type": "modality"}}, "full_time"),  # as the jobs carry it
        ({"data": {"id": "2", "type": "modality"}}, "part_time"),  # as its own list writes it
        ({"data": {"id": 3, "type": "modality"}}, "freelance"),
        ({"data": {"id": 4, "type": "modality"}}, "internship"),
        ({"data": {"id": 99, "type": "modality"}}, "unknown"),
        (None, "unknown"),
    ],
)
def test_how_the_person_is_hired_is_read_from_its_id(modality: object, expected: str):
    job = parse_job(gob_item(modality=modality))
    assert job is not None and job.employment_type == expected


def test_the_perks_and_what_the_company_says_of_itself_become_declared_lines():
    company = {
        "data": {
            "attributes": {
                "name": "Acme",
                "description": "<p>We build   maps</p>",
                "long_description": "<p>for public hospitals.</p>",
                "projects": "Misión del cargo: another job's text",
                "benefits": "Modelo híbrido: another job's text",
            }
        }
    }
    perks = ["flexible_hours", "remote_full", "vacation_over_legal", "pet_friendly"]
    job = parse_job(gob_item(perks=perks, company=company))

    assert job is not None and job.declared_details.splitlines() == [
        "Perks: flexible hours, more vacation days than the law requires, pet friendly",
        "About the company: We build maps for public hospitals.",
    ]


def test_a_job_with_no_perks_and_a_company_that_says_nothing_declares_no_lines():
    job = parse_job(gob_item())
    assert job is not None and job.declared_details == ""


@pytest.mark.parametrize(
    ("seniority", "expected"),
    [
        ({"data": {"id": 1, "type": "seniority"}}, "intern"),  # "Sin experiencia"
        ({"data": {"id": 2, "type": "seniority"}}, "junior"),
        ({"data": {"id": "3", "type": "seniority"}}, "mid"),  # "Semi Senior"
        ({"data": {"id": 4, "type": "seniority"}}, "senior"),
        ({"data": {"id": 5, "type": "seniority"}}, "staff"),  # "Expert"
        ({"data": {"id": 99, "type": "seniority"}}, None),
        (None, None),
    ],
)
def test_the_declared_level_is_read_from_its_id(seniority: object, expected: str | None):
    job = parse_job(gob_item(seniority=seniority))
    assert job is not None and job.declared_seniority == expected
