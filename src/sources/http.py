"""One GET for every source: the answer as a JSON object, or a warning a person can read.

A source must never fail the search, so nothing here raises for an HTTP problem: a timeout, a
network error, a status other than 200 or an answer that is not a JSON object all become a
warning. Warnings say what happened, never the URL or its parameters: some carry an API key.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

import httpx

DEFAULT_BACKOFF_SECONDS = 5.0  # when a 429 does not say how long to wait
MAX_BACKOFF_SECONDS = 30.0  # a longer Retry-After would outlast the tool call anyway

Sleep = Callable[[float], Awaitable[None]]


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    params: Mapping[str, str | int],
    *,
    retries_on_429: int = 0,
    timeout_seconds: float | None = None,
    sleep: Sleep = asyncio.sleep,
    time_left: Callable[[], float] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """`(payload, None)` on success, `(None, warning)` otherwise.

    `retries_on_429` is the source's choice: a rate limit that clears in seconds is worth
    waiting for, a spent quota is not. `timeout_seconds` overrides the shared client's deadline for
    sources known to answer slowly; None keeps the client's. `time_left` is the source's own
    time limit: a 429 is waited out only if the wait fits in it, since a call that waits past
    it would keep the user waiting for an answer that comes too late anyway.
    """
    deadline = httpx.USE_CLIENT_DEFAULT if timeout_seconds is None else timeout_seconds
    for attempt in range(retries_on_429 + 1):
        try:
            response = await client.get(url, params=params, timeout=deadline)
        except httpx.TimeoutException:
            return None, "did not answer in time."
        except httpx.HTTPError as error:
            return None, f"request failed ({type(error).__name__})."
        if response.status_code == 429 and attempt < retries_on_429:
            backoff = _backoff_seconds(response)
            if time_left is None or backoff <= time_left():
                await sleep(backoff)
                continue
        return _read(response)
    raise AssertionError("unreachable: the last attempt always returns")


def _read(response: httpx.Response) -> tuple[dict[str, Any] | None, str | None]:
    if response.status_code == 429:
        return None, "it is limiting requests; try again in a few minutes."
    if response.status_code != 200:
        return None, f"answered HTTP {response.status_code}."
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        return None, "returned an unreadable answer."
    return payload, None


def _backoff_seconds(response: httpx.Response) -> float:
    try:
        return min(float(response.headers["Retry-After"]), MAX_BACKOFF_SECONDS)
    except KeyError, ValueError:
        return DEFAULT_BACKOFF_SECONDS
