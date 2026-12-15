"""Production auth over real HTTP: only a verified token reaches a tool, and each token is its
own user. Descope is replaced by fixed tokens; what is tested is our side of the contract."""

from datetime import UTC, datetime

import httpx
from fastmcp.server.auth.providers.descope import DescopeProvider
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
