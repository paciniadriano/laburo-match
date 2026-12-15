"""The one shared HTTP client. Created at startup and closed at shutdown, never per request."""

import httpx

from src.config.settings import Settings


def make_http_client(settings: Settings) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        # Every call has a deadline: a slow third party must not hold a tool call hostage.
        timeout=httpx.Timeout(
            settings.http_timeout_seconds, connect=settings.http_connect_timeout_seconds
        ),
        # A generic client name only: no contact details or user data in outbound headers.
        headers={"User-Agent": "laburo-match"},
    )
