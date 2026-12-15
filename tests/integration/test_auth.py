"""Production auth over real HTTP: only a verified token reaches a tool, and each token is its
own user. Descope is replaced by fixed tokens; what is tested is our side of the contract."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import httpx
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server.auth import RemoteAuthProvider
from fastmcp.server.auth.providers.descope import DescopeProvider
from fastmcp.server.auth.providers.jwt import StaticTokenVerifier
from pydantic import AnyHttpUrl, SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from starlette.applications import Starlette

from src.config.settings import Settings
from src.db.models import Job, User
from src.server import create_mcp_server, http_options, login_for

BASE_URL = "https://laburo.example.com"
PRODUCTION = Settings.from_env_file(None).model_copy(
    update={
        "app_env": "production",
        "public_base_url": BASE_URL,
        "descope_config_url": "https://api.descope.com/v1/apps/agentic/P1/M1/.well-known/openid-configuration",
        "upload_signing_secret": SecretStr("auth-test-secret"),
    }
)
TOKENS = {
    "ana-token": {"client_id": "claude-desktop", "sub": "U-ana"},
    "beto-token": {"client_id": "claude-code", "sub": "U-beto"},
}
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)

Sessions = async_sessionmaker[AsyncSession]


def _fixed_tokens() -> RemoteAuthProvider:
    """Descope's role with two known tokens: FastMCP verifies them the same way."""
    return RemoteAuthProvider(
        token_verifier=StaticTokenVerifier(TOKENS),
        authorization_servers=[AnyHttpUrl("https://auth.example.com")],
        base_url=BASE_URL,
    )


@asynccontextmanager
async def serve(engine: AsyncEngine) -> AsyncIterator[Starlette]:
    """The app as production serves it. Opened inside each test, like the /upload tests: the
    lifespan's cancel scopes must be entered and left by the same task."""
    server = create_mcp_server(PRODUCTION, engine=engine, sources=[], auth=_fixed_tokens())
    app = server.http_app(**http_options(PRODUCTION))
    async with app.router.lifespan_context(app):
        yield app


def _http(app: Starlette, **options: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL, **options)


def _mcp(app: Starlette, token: str) -> Client:
    def factory(
        headers: dict[str, str] | None = None,
        timeout: httpx.Timeout | None = None,
        auth: httpx.Auth | None = None,
        **options: Any,  # the SDK also passes follow_redirects
    ) -> httpx.AsyncClient:
        return _http(app, headers=headers, timeout=timeout, auth=auth, **options)

    transport = StreamableHttpTransport(f"{BASE_URL}/mcp", auth=token, httpx_client_factory=factory)
    return Client(transport)


async def test_a_call_without_a_token_is_refused_and_told_where_to_log_in(engine: AsyncEngine):
    async with serve(engine) as app, _http(app) as http:
        response = await http.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Accept": "application/json, text/event-stream"},
        )

    assert response.status_code == 401
    assert "resource_metadata" in response.headers["www-authenticate"]


async def test_an_unknown_token_is_refused(engine: AsyncEngine):
    async with serve(engine) as app:
        try:
            async with _mcp(app, "stolen-or-made-up"):
                raise AssertionError("connected with a token nobody issued")
        except httpx.HTTPStatusError as error:
            assert error.response.status_code == 401


async def test_health_and_the_upload_page_need_no_login(engine: AsyncEngine):
    """A health probe has no token, and the upload page carries its own signed link."""
    async with serve(engine) as app, _http(app) as http:
        health = await http.get("/health")
        upload = await http.post(
            "/upload", content=b"%PDF", headers={"X-Upload-Token": "not-a-link"}
        )

    assert health.status_code == 200
    assert upload.json()["error_code"] == "UPLOAD_LINK_INVALID"  # our route answered, not OAuth


async def test_each_token_is_its_own_user_and_never_sees_the_others_jobs(
    engine: AsyncEngine, committed_sessions: Sessions
):
    async with serve(engine) as app:
        async with _mcp(app, "ana-token") as ana, _mcp(app, "beto-token") as beto:
            await ana.call_tool("build_profile", {})  # how a new user arrives
            await beto.call_tool("build_profile", {})

            async with committed_sessions() as session:
                owners = dict((await session.execute(select(User.external_id, User.id))).all())
                pasted = Job(
                    source="pasted",
                    external_id="ana-posting",
                    owner_user_id=owners["U-ana"],
                    title="Frontend Engineer",
                    raw_text="React",
                    content_hash="h",
                    first_seen_at=NOW,
                    last_seen_at=NOW,
                )
                session.add(pasted)
                await session.commit()

            mine = await ana.call_tool(
                "record_decision", {"job_id": str(pasted.id), "status": "saved"}
            )
            theirs = await beto.call_tool(
                "record_decision",
                {"job_id": str(pasted.id), "status": "saved"},
                raise_on_error=False,
            )

    assert set(owners) == {"U-ana", "U-beto"}  # no "local" user in production
    assert mine.structured_content is not None and not mine.is_error
    assert theirs.is_error and "[JOB_NOT_FOUND]" in str(theirs.content[0])


def test_production_logs_in_through_descope_and_local_mode_has_no_login():
    assert isinstance(login_for(PRODUCTION), DescopeProvider)
    assert login_for(Settings.from_env_file(None)) is None
