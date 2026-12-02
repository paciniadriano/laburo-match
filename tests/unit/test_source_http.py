"""`get_json`: the HTTP behaviour every source shares, beyond what the Get on Board tests cover."""

import httpx
import pytest
import respx

from src.sources.http import get_json

URL = "https://api.example.com/search"
SECRET = "sk-very-secret-key"


class Sleeps:
    def __init__(self) -> None:
        self.waits: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


@pytest.fixture
async def client():
    async with httpx.AsyncClient(timeout=10.0) as http:
        yield http


async def test_by_default_a_429_is_not_retried(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    # A source whose 429 means a spent quota must not pay for the same refusal again.
    route = respx_mock.get(URL).respond(429, headers={"Retry-After": "1"})
    sleeps = Sleeps()

    payload, warning = await get_json(client, URL, {"q": "dev"}, sleep=sleeps)

    assert (payload, route.call_count, sleeps.waits) == (None, 1, [])
    assert warning is not None and "limiting requests" in warning


async def test_a_long_retry_after_is_capped(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    respx_mock.get(URL).mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "3600"}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    sleeps = Sleeps()

    payload, warning = await get_json(client, URL, {}, retries_on_429=1, sleep=sleeps)

    assert (payload, warning, sleeps.waits) == ({"ok": True}, None, [30.0])


async def test_a_slow_source_can_extend_the_shared_clients_deadline(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient
):
    route = respx_mock.get(URL).respond(json={})

    await get_json(client, URL, {}, timeout_seconds=60.0)
    await get_json(client, URL, {})

    extended, default = (call.request.extensions["timeout"]["read"] for call in route.calls)
    assert (extended, default) == (60.0, 10.0)


@pytest.mark.parametrize(
    "outcome",
    [
        httpx.ConnectError(f"cannot reach {URL}?api_key={SECRET}"),
        httpx.ReadTimeout(f"{URL}?api_key={SECRET}"),
        httpx.Response(401, json={"error": f"Invalid API key {SECRET}"}),
        httpx.Response(429),
    ],
    ids=["network_error", "timeout", "rejected", "rate_limited"],
)
async def test_a_warning_never_carries_the_url_its_parameters_or_the_answer(
    respx_mock: respx.MockRouter, client: httpx.AsyncClient, outcome: Exception | httpx.Response
):
    # Warnings reach the person and the host model: an API key in the query must stay out.
    respx_mock.get(URL).mock(side_effect=[outcome])

    payload, warning = await get_json(client, URL, {"api_key": SECRET})

    assert payload is None and warning
    assert SECRET not in warning and "example.com" not in warning
