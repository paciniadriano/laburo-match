"""CV upload through the signed link: not an MCP tool, but the same shape as one.

The browser that posts the PDF has no MCP session, so the signed token is the only thing that
says whose CV it is; a form field never could.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile.cv.intake import StoredCv, store_cv
from src.config.settings import Settings
from src.core.errors import UploadLinkInvalidError
from src.core.security import verify_upload_token
from src.db.models import User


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
