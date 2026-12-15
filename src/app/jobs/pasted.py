"""Jobs the user pastes: cleaned, stored privately, the same text stored once per user.

The text is untrusted, so it is cleaned before anything reads it: HTML (a page's source copied
whole) becomes plain text, invisible characters that could hide instructions from a person
reading the posting are removed, and the size is capped. The link is only a reference for
applying; the server never opens it.
"""

import re
from datetime import datetime
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.jobs.store import job_content_hash
from src.config.constants import (
    JOB_TEXT_MAX_CHARS,
    PASTED_COMPANY_MAX_CHARS,
    PASTED_SOURCE,
    PASTED_TITLE_MAX_CHARS,
    PASTED_URL_MAX_CHARS,
)
from src.core.errors import InvalidInputError
from src.core.text import has_word, visible_text
from src.db.models import Job
from src.sources.html_text import html_to_text

_HTML_TAG = re.compile(r"<\s*(p|div|br|li|ul|ol|h[1-6]|span|table|tr|td|strong|b)\b", re.I)
_URL_ONLY = re.compile(r"^\s*(https?://|www\.)\S+\s*$", re.I)
_BLANK_RUNS = re.compile(r"\n{3,}")

PASTE_THE_TEXT = "Paste the posting text; the server does not open links."


def clean_pasted_text(text: str) -> str:
    """Plain, visible text, at most the size extraction reads."""
    if _HTML_TAG.search(text):
        text = html_to_text(text)
    lines = [line.rstrip() for line in visible_text(text).split("\n")]
    return _BLANK_RUNS.sub("\n\n", "\n".join(lines)).strip()[:JOB_TEXT_MAX_CHARS]


def checked_text(text: str) -> str:
    """The cleaned text, or the reason it cannot be a posting."""
    cleaned = clean_pasted_text(text)
    if not cleaned or _URL_ONLY.match(cleaned):
        raise InvalidInputError(PASTE_THE_TEXT)
    return cleaned


def checked_url(url: str) -> str:
    """An http(s) link kept as a reference, or "" when none was given."""
    url = url.strip()
    if not url:
        return ""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or len(url) > PASTED_URL_MAX_CHARS:
        raise InvalidInputError("The url must be an http(s) link to the posting, or empty.")
    return url


def checked_company(company: str, text: str) -> str:
    """The employer's name the host read in the posting, kept only when the text writes it (whole
    words, case and accents ignored): the letter greets the company by it, so a name the host
    guessed or invented must never reach it."""
    name = " ".join(company.split())[:PASTED_COMPANY_MAX_CHARS]
    return name if name and has_word(text, (name,)) else ""


def split_title(text: str) -> tuple[str, str]:
    """(title, body): the first line names the job in nearly every posting people paste.
    Together they are exactly the pasted text, which is what the model reads."""
    first, _, rest = text.partition("\n")
    if len(first) <= PASTED_TITLE_MAX_CHARS:
        return first.strip(), rest.strip()
    return first[:PASTED_TITLE_MAX_CHARS].rstrip() + "…", text


async def store_pasted_job(
    session: AsyncSession, user_id: UUID, text: str, url: str, now: datetime, company: str = ""
) -> UUID:
    """The user's private job for this text: the one stored before when the same text comes
    again (a link or company given now fills in a missing one), else a new one."""
    title, body = split_title(text)
    content_hash = job_content_hash(title, body)
    statement = insert(Job).values(
        source=PASTED_SOURCE,
        external_id=content_hash,
        owner_user_id=user_id,
        url=url,
        apply_url=url,
        title=title,
        company=company,
        raw_text=body,
        content_hash=content_hash,
        first_seen_at=now,
        last_seen_at=now,
    )
    statement = statement.on_conflict_do_update(
        index_elements=["owner_user_id", "content_hash"],
        index_where=Job.owner_user_id.is_not(None),
        set_={
            "url": func.coalesce(func.nullif(statement.excluded.url, ""), Job.url),
            "apply_url": func.coalesce(
                func.nullif(statement.excluded.apply_url, ""), Job.apply_url
            ),
            "company": func.coalesce(func.nullif(statement.excluded.company, ""), Job.company),
            "last_seen_at": now,
        },
    ).returning(Job.id)
    return (await session.execute(statement)).scalar_one()
