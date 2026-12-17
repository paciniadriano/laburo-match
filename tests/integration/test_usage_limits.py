"""Production's daily limits, over real HTTP with two users: what a model answer is charged to,
which tools a spent day stops (and which it never stops), and the counts of searches, new CVs
and accounts. Local mode has none of them."""

from datetime import UTC, datetime
from typing import Any

from fastmcp import Client
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.config.settings import Settings
from src.core import clock
from src.core.security import sign_upload_token, user_hash
from src.core.spending import ALL_USERS, charge
from src.core.usage import add_usage, used
from src.db.models import Job, User
from src.llm.backend import Usage
from tests.conftest import SAMPLE_CV
from tests.factories import make_diff, sample_reading
from tests.fakes.fake_llm import FakeLLM
from tests.production_app import PRODUCTION, mcp, plain_http, serve

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
DAY = "2026-12-15"
SECRET = PRODUCTION.upload_signing_secret.get_secret_value()
ANA = f"cost:{user_hash('U-ana', SECRET)}"
TWO_COLUMN = SAMPLE_CV.parent / "hard" / "two_column.pdf"

Sessions = async_sessionmaker[AsyncSession]


def _limits(**changes: Any) -> Settings:
    return PRODUCTION.model_copy(update=changes)


async def _error(client: Client, tool: str, arguments: dict[str, Any]) -> str:
    """The error code a call answered with, or "" if it succeeded."""
    result = await client.call_tool(tool, arguments, raise_on_error=False)
    if not result.is_error:
        return ""
    text = str(result.content[0])
    return text[text.index("[") + 1 : text.index("]")]


async def _preview(client: Client) -> str:
    return await _error(client, "update_profile", {"change": "I live in Argentina"})


async def test_a_model_answer_is_charged_to_its_user_and_to_the_server(
    engine: AsyncEngine, committed_sessions: Sessions, fake_llm: FakeLLM
):
    fake_llm.script("profile_update_parse", make_diff(constraints={"country": "AR"}))

    with clock.freeze(NOW):
        async with serve(engine) as app, mcp(app, "ana-token") as ana:
            await ana.call_tool("build_profile", {})
            assert await _preview(ana) == ""

    # FakeLLM answers with 100 input and 20 output tokens on the base model: 20 microdollars.
    assert await used(committed_sessions, ANA, DAY) == 20
    assert await used(committed_sessions, ALL_USERS, DAY) == 20


async def test_a_spent_day_stops_what_uses_the_model_but_never_listing_or_saving(
    engine: AsyncEngine, committed_sessions: Sessions
):
    with clock.freeze(NOW):
        async with serve(engine) as app, mcp(app, "ana-token") as ana:
            await ana.call_tool("build_profile", {})
            await add_usage(committed_sessions, (ANA,), DAY, 500_000)  # $0.50: her whole day
            async with committed_sessions() as session:
                owner = await session.scalar(select(User.id).where(User.external_id == "U-ana"))
                job = Job(
                    source="pasted",
                    external_id="ana-posting",
                    owner_user_id=owner,
                    title="Frontend Engineer",
                    raw_text="React",
                    content_hash="h",
                    first_seen_at=NOW,
                    last_seen_at=NOW,
                )
                session.add(job)
                await session.commit()

            refused = await _preview(ana)
            saved = await _error(
                ana, "record_decision", {"job_ids": [str(job.id)], "status": "saved"}
            )

    assert (refused, saved) == ("USAGE_LIMIT", "")


async def test_the_servers_ceiling_stops_everyone_whatever_is_left_of_their_own_day(
    engine: AsyncEngine, committed_sessions: Sessions
):
    with clock.freeze(NOW):
        async with serve(engine) as app, mcp(app, "beto-token") as beto:
            await beto.call_tool("build_profile", {})
            await add_usage(committed_sessions, (ALL_USERS,), DAY, 1_500_000)  # $1.50

            assert await _preview(beto) == "SERVICE_PAUSED"


async def test_the_day_renews_at_midnight_utc(
    engine: AsyncEngine, committed_sessions: Sessions, fake_llm: FakeLLM
):
    await add_usage(committed_sessions, (ANA,), "2026-12-14", 500_000)  # yesterday, all spent
    fake_llm.script("profile_update_parse", make_diff(constraints={"country": "AR"}))

    with clock.freeze(NOW):
        async with serve(engine) as app, mcp(app, "ana-token") as ana:
            await ana.call_tool("build_profile", {})
            assert await _preview(ana) == ""


async def test_searches_past_the_daily_count_are_refused(engine: AsyncEngine):
    with clock.freeze(NOW):
        async with (
            serve(engine, _limits(user_daily_searches=1)) as app,
            mcp(app, "ana-token") as ana,
        ):
            await ana.call_tool("build_profile", {})
            first = await _error(ana, "search_jobs", {})  # counted, though the profile is not ready
            second = await _error(ana, "search_jobs", {})

    assert (first, second) == ("PROFILE_REQUIRED", "USAGE_LIMIT")


async def test_accounts_past_the_limit_are_refused_and_existing_ones_still_work(
    engine: AsyncEngine,
):
    async with serve(engine, _limits(max_users=1)) as app:
        async with mcp(app, "ana-token") as ana, mcp(app, "beto-token") as beto:
            assert await _error(ana, "build_profile", {}) == ""
            assert await _error(beto, "build_profile", {}) == "SERVER_FULL"
            assert await _error(ana, "build_profile", {}) == ""


async def test_new_cvs_past_the_daily_count_are_not_stored_but_the_same_pdf_again_is_free(
    engine: AsyncEngine, committed_sessions: Sessions, fake_llm: FakeLLM
):
    fake_llm.script("profile_build", sample_reading())

    async with serve(engine, _limits(user_daily_cv_uploads=1)) as app:
        async with mcp(app, "ana-token") as ana:
            await ana.call_tool("build_profile", {})
        async with committed_sessions() as session:
            owner = await session.scalar(select(User.id).where(User.external_id == "U-ana"))
        assert owner is not None
        with clock.freeze(NOW):
            token = sign_upload_token(owner, SECRET, NOW)
            async with plain_http(app) as http:

                async def upload(pdf: bytes) -> tuple[int, str]:
                    response = await http.post(
                        "/upload",
                        content=pdf,
                        headers={"Content-Type": "application/pdf", "X-Upload-Token": token},
                    )
                    return response.status_code, response.json().get("error_code", "")

                first = await upload(SAMPLE_CV.read_bytes())
                again = await upload(SAMPLE_CV.read_bytes())
                another = await upload(TWO_COLUMN.read_bytes())

    assert first == (200, "") and again == (200, "")
    assert another == (429, "USAGE_LIMIT")


async def test_local_mode_records_and_limits_nothing(committed_sessions: Sessions):
    """No payer outside production: a model answer is charged to no one."""
    await charge("gpt-6-luna", Usage(input_tokens=1_000_000, output_tokens=0))

    assert await used(committed_sessions, ALL_USERS, DAY) == 0
