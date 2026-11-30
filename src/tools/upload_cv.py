"""CV upload through the signed link: not an MCP tool, but the same shape as one.

The browser that posts the PDF has no MCP session, so the signed token is the only thing that
says whose CV it is; a form field never could.

Reading the CV with the model takes 15-25 s, and a long CV could pass a host's 60 s cut, so it
happens here, after the upload, where a browser waits with no such limit. `build_profile` then
finds the result stored and answers at once.
"""

import logging
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.profile.build import build_from_cv
from src.app.profile.cv.intake import StoredCv, store_cv
from src.config.settings import Settings
from src.core.errors import UploadLinkInvalidError
from src.core.security import verify_upload_token
from src.db.models import User

logger = logging.getLogger(__name__)


async def upload_cv_tool(
    session: AsyncSession, settings: Settings, token: str, content: bytes, now: datetime
) -> StoredCv:
    # 1. Whose CV: only the signed token can say.
    user_id: UUID = verify_upload_token(
        token, settings.upload_signing_secret.get_secret_value(), now
    )
    if await session.get(User, user_id) is None:  # a link outliving its account
        raise UploadLinkInvalidError()

    # 2. Check, read and store it as the user's only active CV. The caller commits.
    return await store_cv(session, user_id, content)


async def read_uploaded_cv(sessions: async_sessionmaker[AsyncSession], user_id: UUID) -> int | None:
    """Read the stored CV with the model; the number of evidence items, or None if it failed.

    Its own transaction, after the upload committed: a provider outage must not lose the CV.
    `build_profile` retries a reading that failed, and a CV already read costs nothing here.
    """
    try:
        async with sessions() as session:
            built = await build_from_cv(session, user_id)
            await session.commit()
    except Exception:
        logger.exception("reading the uploaded CV failed; build_profile will retry")
        return None
    return built.evidence_stored if built else None
