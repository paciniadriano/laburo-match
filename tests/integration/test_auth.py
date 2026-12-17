"""Production auth over real HTTP: only a verified token reaches a tool, and each token is its
own user. Descope is replaced by fixed tokens; what is tested is our side of the contract."""

from datetime import UTC, datetime

import httpx
import pytest
from fastmcp.server.auth.providers.descope import DescopeProvider
from fastmcp.server.auth.providers.jwt import JWTVerifier
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.config.settings import Settings
from src.db.models import Job, User
from src.server import login_for
from tests.production_app import PRODUCTION, mcp, plain_http, serve

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)

Sessions = async_sessionmaker[AsyncSession]


async def test_a_call_without_a_token_is_refused_and_told_where_to_log_in(engine: AsyncEngine):
    async with serve(engine) as app, plain_http(app) as http:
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
            async with mcp(app, "stolen-or-made-up"):
                raise AssertionError("connected with a token nobody issued")
        except httpx.HTTPStatusError as error:
            assert error.response.status_code == 401


async def test_health_and_the_upload_page_need_no_login(engine: AsyncEngine):
    """A health probe has no token, and the upload page carries its own signed link."""
    async with serve(engine) as app, plain_http(app) as http:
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
        async with mcp(app, "ana-token") as ana, mcp(app, "beto-token") as beto:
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
                "record_decision", {"job_ids": [str(pasted.id)], "status": "saved"}
            )
            theirs = await beto.call_tool(
                "record_decision",
                {"job_ids": [str(pasted.id)], "status": "saved"},
                raise_on_error=False,
            )

    assert set(owners) == {"U-ana", "U-beto"}  # no "local" user in production
    assert mine.structured_content is not None and not mine.is_error
    assert theirs.is_error and "[JOB_NOT_FOUND]" in str(theirs.content[0])


def test_production_logs_in_through_descope_and_local_mode_has_no_login():
    assert isinstance(login_for(PRODUCTION), DescopeProvider)
    assert login_for(Settings.from_env_file(None)) is None


def test_a_project_discovery_url_verifies_tokens_against_that_projects_issuer_and_keys():
    """New Descope projects issue MCP tokens from the project itself (no `/agentic/` in the
    URL), on a regional domain; the values below are what that discovery document published."""
    url = "https://api.sae1.descope.com/v1/apps/Psae13NWNfXhSDtV5vzBqfM2II7ZnxXN"
    settings = PRODUCTION.model_copy(
        update={"descope_config_url": f"{url}/.well-known/openid-configuration"}
    )

    login = login_for(settings)

    assert isinstance(login, DescopeProvider)
    verifier = login.token_verifier
    assert isinstance(verifier, JWTVerifier)
    assert verifier.issuer == url
    assert verifier.jwks_uri == (
        "https://api.sae1.descope.com/Psae13NWNfXhSDtV5vzBqfM2II7ZnxXN/.well-known/jwks.json"
    )
    assert verifier.audience == "Psae13NWNfXhSDtV5vzBqfM2II7ZnxXN"


def test_a_descope_url_of_another_shape_stops_startup():
    settings = PRODUCTION.model_copy(update={"descope_config_url": "https://example.com/x"})

    with pytest.raises(ValueError, match="DESCOPE_CONFIG_URL"):
        login_for(settings)


async def test_the_login_email_is_kept_when_the_token_carries_it(
    engine: AsyncEngine, committed_sessions: Sessions
):
    async with serve(engine) as app:
        async with mcp(app, "ana-token") as ana, mcp(app, "beto-token") as beto:
            await ana.call_tool("build_profile", {})
            await beto.call_tool("build_profile", {})  # his token has no email claim

    async with committed_sessions() as session:
        emails = dict((await session.execute(select(User.external_id, User.email))).all())

    assert emails == {"U-ana": "ana@example.com", "U-beto": None}


async def test_a_token_without_the_email_never_erases_the_one_stored(
    engine: AsyncEngine, committed_sessions: Sessions
):
    async with committed_sessions() as session:
        session.add(User(external_id="U-beto", email="beto@example.com"))
        await session.commit()

    async with serve(engine) as app, mcp(app, "beto-token") as beto:
        await beto.call_tool("build_profile", {})

    async with committed_sessions() as session:
        stored = await session.scalar(select(User.email).where(User.external_id == "U-beto"))

    assert stored == "beto@example.com"


async def test_the_upload_page_posts_through_a_proxy_that_ends_https(engine: AsyncEngine):
    """Azure's ingress ends TLS: the browser's origin is https while the request reaches the app
    as http, so the guard must trust the public origin by name, never by the request's scheme."""
    public = PRODUCTION.public_base_url
    behind_proxy = public.replace("https://", "http://")
    async with (
        serve(engine) as app,
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=behind_proxy) as http,
    ):
        own_page = await http.post("/upload", content=b"%PDF", headers={"Origin": public})
        other_site = await http.post(
            "/upload", content=b"%PDF", headers={"Origin": "https://evil.example"}
        )

    assert own_page.status_code != 403, own_page.text
    assert own_page.json()["error_code"]
    assert other_site.status_code == 403
