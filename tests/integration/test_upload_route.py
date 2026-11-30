"""`/upload` over HTTP, through the real app with the Host/Origin guard on."""

import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.config.constants import CV_MAX_BYTES
from src.config.settings import Settings
from src.core import clock
from src.core.security import sign_upload_token
from src.db.models import CvFile, Evidence, User
from src.server import create_mcp_server, http_options
from tests.conftest import SAMPLE_CV
from tests.factories import sample_reading
from tests.fakes.fake_llm import FakeLLM

SECRET = "route-test-secret"
SETTINGS = Settings.from_env_file(None).model_copy(
    update={"upload_signing_secret": SecretStr(SECRET)}
)
SCANNED = SAMPLE_CV.parent / "hard" / "scanned.pdf"


@asynccontextmanager
async def serve(engine: AsyncEngine) -> AsyncIterator[httpx.AsyncClient]:
    """The app as `make dev` serves it. Opened inside each test: the lifespan's cancel scopes
    must be entered and left by the same task, which a pytest fixture does not guarantee."""
    app = create_mcp_server(SETTINGS, engine=engine, sources=[]).http_app(**http_options(SETTINGS))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as http:
            yield http


@pytest.fixture
async def user(committed_sessions: async_sessionmaker[AsyncSession]) -> uuid.UUID:
    async with committed_sessions() as session:
        row = User(external_id="local")
        session.add(row)
        await session.commit()
        return row.id


async def _post(
    client: httpx.AsyncClient, content: bytes, token: str, **headers: str
) -> httpx.Response:
    return await client.post(
        "/upload",
        content=content,
        headers={"Content-Type": "application/pdf", "X-Upload-Token": token, **headers},
    )


async def test_the_page_runs_only_its_own_script(engine: AsyncEngine):
    async with serve(engine) as client:
        response = await client.get("/upload")

        assert response.status_code == 200
        csp = response.headers["content-security-policy"]
        nonce = re.search(r"'nonce-([^']+)'", csp)
        assert nonce is not None
        assert f'<script nonce="{nonce.group(1)}">' in response.text
        assert "__NONCE__" not in response.text
        assert "connect-src 'self'" in csp and "frame-ancestors 'none'" in csp
        assert response.headers["referrer-policy"] == "no-referrer"


async def test_a_valid_link_stores_the_cv_for_its_user(
    engine: AsyncEngine,
    user: uuid.UUID,
    committed_sessions: async_sessionmaker[AsyncSession],
):
    async with serve(engine) as client:
        token = sign_upload_token(user, SECRET, clock.now())

        first = await _post(client, SAMPLE_CV.read_bytes(), token, Origin="http://localhost:8000")
        again = await _post(client, SAMPLE_CV.read_bytes(), token)

        assert (first.status_code, first.json()["status"]) == (200, "stored")
        assert again.json()["status"] == "unchanged"
        async with committed_sessions() as session:
            owners = await session.scalars(select(CvFile.user_id).where(CvFile.active))
            assert list(owners) == [user]


async def test_an_uploaded_cv_is_read_right_away_and_only_once(
    engine: AsyncEngine,
    user: uuid.UUID,
    committed_sessions: async_sessionmaker[AsyncSession],
    fake_llm: FakeLLM,
):
    fake_llm.script("profile_build", sample_reading())  # one answer: a second reading fails
    async with serve(engine) as client:
        token = sign_upload_token(user, SECRET, clock.now())

        first = await _post(client, SAMPLE_CV.read_bytes(), token)
        again = await _post(client, SAMPLE_CV.read_bytes(), token)

    assert first.json()["read"] is True and again.json()["read"] is True
    assert "It has been read." in first.json()["message"]
    assert len(fake_llm.calls_for("profile_build")) == 1
    async with committed_sessions() as session:
        labels = await session.scalars(select(Evidence.label).where(Evidence.user_id == user))
        assert len(list(labels)) == 5


async def test_a_failed_reading_never_loses_the_cv(
    engine: AsyncEngine,
    user: uuid.UUID,
    committed_sessions: async_sessionmaker[AsyncSession],
    fake_llm: FakeLLM,
):
    fake_llm.script("profile_build", RuntimeError("provider down"))
    async with serve(engine) as client:
        token = sign_upload_token(user, SECRET, clock.now())

        response = await _post(client, SAMPLE_CV.read_bytes(), token)

    assert (response.status_code, response.json()["read"]) == (200, False)
    assert "It will be read in the chat." in response.json()["message"]
    async with committed_sessions() as session:
        cv = await session.scalar(select(CvFile).where(CvFile.user_id == user, CvFile.active))
        assert cv is not None and cv.profile_build is None  # stored, waiting to be read


async def test_an_expired_or_forged_link_is_refused(engine: AsyncEngine, user: uuid.UUID):
    async with serve(engine) as client:
        expired = sign_upload_token(user, SECRET, clock.now() - timedelta(minutes=16))
        forged = sign_upload_token(user, "not-the-server-secret", clock.now())

        for token, code in [
            (expired, "UPLOAD_LINK_EXPIRED"),
            (forged, "UPLOAD_LINK_INVALID"),
            ("", "UPLOAD_LINK_INVALID"),
        ]:
            response = await _post(client, SAMPLE_CV.read_bytes(), token)
            assert (response.status_code, response.json()["error_code"]) == (401, code)


async def test_a_link_for_a_deleted_account_is_refused(engine: AsyncEngine):
    async with serve(engine) as client:
        token = sign_upload_token(uuid.uuid4(), SECRET, clock.now())
        response = await _post(client, SAMPLE_CV.read_bytes(), token)
        assert response.json()["error_code"] == "UPLOAD_LINK_INVALID"


@pytest.mark.parametrize(
    ("content", "status", "code"),
    [
        (b"<html>not a pdf</html>", 422, "CV_NOT_PDF"),
        (SCANNED.read_bytes(), 422, "CV_SCANNED"),
        (b"%PDF-1.7" + b"0" * CV_MAX_BYTES, 413, "CV_TOO_LARGE"),
    ],
    ids=["not-pdf", "scanned", "oversize"],
)
async def test_rejected_files_say_why(
    engine: AsyncEngine, user: uuid.UUID, content: bytes, status: int, code: str
):
    async with serve(engine) as client:
        response = await _post(client, content, sign_upload_token(user, SECRET, clock.now()))
        assert (response.status_code, response.json()["error_code"]) == (status, code)
        assert response.json()["message"]  # a sentence the user can act on


@pytest.mark.parametrize(
    ("headers", "status"),
    [({"Host": "evil.example"}, 421), ({"Origin": "http://evil.example"}, 403)],
    ids=["foreign-host", "foreign-origin"],
)
async def test_the_host_origin_guard_covers_the_upload_route(
    engine: AsyncEngine, user: uuid.UUID, headers: dict[str, str], status: int
):
    async with serve(engine) as client:
        # DNS rebinding or a foreign page posting to localhost: refused before the route runs.
        token = sign_upload_token(user, SECRET, clock.now())
        response = await _post(client, SAMPLE_CV.read_bytes(), token, **headers)
        assert response.status_code == status
        assert "error_code" not in response.text  # FastMCP's guard answered, not our route
