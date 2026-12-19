"""`build_profile` the way a host calls it: through an MCP client, against a real database."""

import json
from typing import Any

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.app.profile.build import build_from_cv
from src.app.profile.cv.intake import store_cv
from src.app.profile.seed import seed_sample_profile
from src.app.profile.store import ensure_user
from src.config.settings import Settings
from src.core import clock
from src.core.security import verify_upload_token
from src.db.models import User
from src.server import create_mcp_server
from tests.conftest import SAMPLE_CV, SAMPLE_EVIDENCE
from tests.factories import sample_reading
from tests.fakes.fake_llm import FakeLLM

Sessions = async_sessionmaker[AsyncSession]
SECRET = "tool-test-secret"
SETTINGS = Settings.from_env_file(None).model_copy(
    update={"upload_signing_secret": SecretStr(SECRET)}
)


async def _call(engine: AsyncEngine, **arguments: Any) -> dict[str, Any]:
    async with Client(create_mcp_server(SETTINGS, engine=engine, sources=[])) as client:
        result = await client.call_tool("build_profile", arguments)
    assert result.structured_content is not None
    return result.structured_content


async def _upload(sessions: Sessions, read_it: bool) -> None:
    """The local user uploads the sample CV; `read_it` as /upload does right after."""
    async with sessions() as session:
        user_id = await ensure_user(session, "local")
        await store_cv(session, user_id, SAMPLE_CV.read_bytes())
        await session.commit()
    if read_it:
        async with sessions() as session:
            await build_from_cv(session, user_id)
            await session.commit()


async def test_a_new_user_gets_an_upload_link_only_they_can_use(
    engine: AsyncEngine, committed_sessions: Sessions
):
    result = await _call(engine)

    assert result["status"] == "upload_needed"
    assert result["upload_url"].startswith("http://localhost:8000/upload#t=")
    async with committed_sessions() as session:
        user_id = await session.scalar(select(User.id).where(User.external_id == "local"))
    token = result["upload_url"].split("#t=", 1)[1]
    assert verify_upload_token(token, SECRET, clock.now()) == user_id
    assert "call build_profile again" in result["next_step_hint"]
    # A file attached to the chat never reaches the server: the host must not offer it.
    assert "attached to the chat never does" in result["next_step_hint"]


async def test_without_a_signing_secret_the_host_is_told_what_to_configure(
    engine: AsyncEngine,
):
    unconfigured = SETTINGS.model_copy(update={"upload_signing_secret": SecretStr("")})

    async with Client(create_mcp_server(unconfigured, engine=engine, sources=[])) as client:
        with pytest.raises(ToolError) as caught:
            await client.call_tool("build_profile", {})

    assert "[UPLOAD_NOT_CONFIGURED]" in str(caught.value)
    assert "UPLOAD_SIGNING_SECRET" in str(caught.value)


async def test_a_cv_read_at_upload_is_reviewed_without_calling_the_model(
    engine: AsyncEngine, committed_sessions: Sessions, fake_llm: FakeLLM
):
    fake_llm.script("profile_build", sample_reading())
    await _upload(committed_sessions, read_it=True)
    calls_after_upload = len(fake_llm.calls)

    first = await _call(engine)
    second = await _call(engine)

    assert len(fake_llm.calls) == calls_after_upload  # no LLM call from build_profile
    assert first == second
    assert first["status"] == "ready"
    jobs = {line["name"]: line for line in first["experiences"]}
    assert jobs["Senior Frontend Engineer at Nimbus Logistics"]["ongoing"] is True
    assert [skill["name"] for skill in first["top_skills"]][0] == "React"
    assert first["vague_mentions"][0]["name"] == "Docker"
    assert first["suggested"]["citizenships"] == ["AR", "IT"]
    # A new profile has nothing saved ("never asked" is None, not empty) and every suggestion open.
    assert first["saved"]["preferences"]["target_roles"] is None
    assert first["suggested"]["target_roles"] != []
    assert "Show this summary briefly" in first["next_step_hint"]
    assert first["missing_required_fields"] == [
        "country",
        "work_authorizations",
        "accepted_modalities",
        "target_roles",
    ]
    questions = " ".join(first["questions"])
    assert "Are you still working as Senior Frontend Engineer at Nimbus Logistics?" in questions
    assert "English C1 (from a certificate)" in questions
    assert "The CV suggests: Senior Frontend Engineer." in questions
    assert first["items_dropped"] == 1  # the DNI item


async def test_a_reading_that_failed_at_upload_happens_here(
    engine: AsyncEngine, committed_sessions: Sessions, fake_llm: FakeLLM
):
    await _upload(committed_sessions, read_it=False)
    fake_llm.script("profile_build", sample_reading())

    result = await _call(engine)

    assert result["status"] == "ready"
    assert len(fake_llm.calls_for("profile_build")) == 1


async def test_a_user_replacing_their_cv_gets_a_new_link(
    engine: AsyncEngine, committed_sessions: Sessions, fake_llm: FakeLLM
):
    fake_llm.script("profile_build", sample_reading())
    await _upload(committed_sessions, read_it=True)

    result = await _call(engine, new_upload_link=True)

    assert result["status"] == "upload_needed"


async def test_the_seeded_profile_is_reviewed_without_calling_the_model(
    engine: AsyncEngine, committed_sessions: Sessions, fake_llm: FakeLLM
):
    async with committed_sessions() as session:
        sample = json.loads(SAMPLE_EVIDENCE.read_text())
        await seed_sample_profile(session, sample, SAMPLE_CV.read_bytes(), max_job_age_days=30)
        await session.commit()

    result = await _call(engine)  # nothing scripted: any LLM call would fail the test

    assert result["status"] == "ready"
    assert len(result["experiences"]) == 4
    assert result["missing_required_fields"] == []
    assert fake_llm.calls == []


async def test_the_review_shows_what_is_saved_and_suggests_only_what_is_still_open(
    engine: AsyncEngine, committed_sessions: Sessions, fake_llm: FakeLLM
):
    async with committed_sessions() as session:
        sample = json.loads(SAMPLE_EVIDENCE.read_text())
        await seed_sample_profile(session, sample, SAMPLE_CV.read_bytes(), max_job_age_days=30)
        await session.commit()

    result = await _call(engine)

    saved = result["saved"]
    assert saved["constraints"]["country"] == "AR"
    assert saved["preferences"]["target_roles"] == ["Frontend Engineer", "Full-Stack Developer"]
    # The CV's roles are not offered again: the profile already has the user's own.
    assert result["suggested"]["target_roles"] == []
    assert result["suggested"]["citizenships"] == []  # AR is saved as the only citizenship
