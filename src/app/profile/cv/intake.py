"""The only way a CV enters the system: the upload page and the seed both call `store_cv`.

Cheap checks run before any process starts; the text is checked before any LLM call; and the
same PDF uploaded twice changes nothing, so evidence already extracted from it is kept.
"""

import hashlib
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile.cv.extract import read_pdf
from src.app.profile.cv.hidden_links import with_hidden_links
from src.app.profile.cv.repeated_blocks import drop_repeated_blocks
from src.app.profile.cv.text_quality import ensure_readable
from src.app.profile.store import bump_profile_version, ensure_profile, refresh_completeness
from src.config.constants import CV_MAX_BYTES
from src.core.errors import CvNotPdfError, CvTooLargeError
from src.db.models import CvFile, Evidence, User

PDF_MAGIC = b"%PDF-"


@dataclass(frozen=True)
class StoredCv:
    user_id: UUID
    cv_file_id: UUID
    page_count: int
    replaced_previous: bool  # an older CV was active and is not anymore
    unchanged: bool  # the same PDF was already the active CV


def check_pdf_bytes(content: bytes) -> None:
    """Size and magic bytes: the file name and Content-Type are the sender's choice, not these."""
    if len(content) > CV_MAX_BYTES:
        raise CvTooLargeError(CV_MAX_BYTES // (1024 * 1024))
    if not content.startswith(PDF_MAGIC):
        raise CvNotPdfError()


async def read_cv_pages(content: bytes) -> tuple[list[str], date | None]:
    """The cleaned text of each page and the date the PDF was saved, or an error when the file
    is not a readable PDF. The one path to a CV's text: the upload and the profile eval both
    take it, so what the eval measures is what the model reads in production."""
    check_pdf_bytes(content)
    pdf = await read_pdf(content)
    pages = drop_repeated_blocks(pdf.pages)
    ensure_readable(pages)
    return with_hidden_links(pages, pdf.links), pdf.document_date


async def store_cv(session: AsyncSession, user_id: UUID, content: bytes) -> StoredCv:
    """Validate, read and store a CV as the user's only active one. The caller commits."""
    # 1. Reject what is cheap to reject, then read the text and judge it, all before writing.
    # The stored text is the cleaned one: the model reads it and quotes are checked against it.
    pages, document_date = await read_cv_pages(content)
    sha256 = hashlib.sha256(content).hexdigest()

    # 2. One upload per user at a time: a second one waits here and then sees the first.
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())
    await ensure_profile(session, user_id)
    active = await session.scalar(select(CvFile).where(CvFile.user_id == user_id, CvFile.active))
    if active is not None and active.sha256 == sha256:
        return StoredCv(
            user_id, active.id, active.page_count, replaced_previous=False, unchanged=True
        )

    # 3. A new CV replaces the old one, and what was read from the old one stops counting.
    if active is not None:
        active.active = False
        await session.execute(
            update(Evidence)
            .where(Evidence.user_id == user_id, Evidence.source == "cv", Evidence.active)
            .values(active=False)
        )
        await session.flush()  # the old row must be inactive before the new active one exists

    cv = CvFile(
        user_id=user_id,
        content=content,
        sha256=sha256,
        page_count=len(pages),
        extracted_text="\n".join(pages),
        document_date=document_date,
    )
    session.add(cv)
    await session.flush()
    await bump_profile_version(session, user_id)
    await refresh_completeness(session, user_id)
    return StoredCv(
        user_id, cv.id, cv.page_count, replaced_previous=active is not None, unchanged=False
    )
