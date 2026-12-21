"""The letter as the user sent it.

Users often change the letter by hand before sending it. When they paste it back, it is kept
word for word next to the system's letter, and every reader of a sent letter (style examples,
the learned length, the sign-off, the draft shown again) reads it instead: it is the best
example of their voice there is, and the length they actually send. A pasted letter identical
to the system's is not kept, so a letter sent as written never passes for the user's voice.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.drafting.lease import draft_lease
from src.app.drafting.letter import letter_text
from src.app.drafting.store import SENT_LETTER, read_draft, save_finished
from src.config.constants import SENT_LETTER_MAX_CHARS
from src.core.text import visible_text
from src.models.drafting import DraftContent

_MAX_SIGN_OFF_WORDS = 6  # "Muchas gracias por tu tiempo," fits; a sentence of the body does not


def with_sent_letter(stored: dict[str, Any], pasted: str) -> dict[str, Any]:
    """The stored draft with the user's letter kept: cleaned of invisible characters (as a
    pasted posting is), and left out when it is the system's letter with other spacing."""
    text = visible_text(pasted)[:SENT_LETTER_MAX_CHARS].strip()
    kept = {key: value for key, value in stored.items() if key != SENT_LETTER}
    system = letter_text(DraftContent.model_validate(stored["content"]))
    if text.split() != system.split():
        kept[SENT_LETTER] = text
    return kept


def hand_written(stored: dict[str, Any]) -> tuple[str, str] | None:
    """(the system's letter, the letter they sent) when they changed it by hand, else None:
    what they added is their own writing (`habits`)."""
    if not stored.get(SENT_LETTER):
        return None
    return letter_text(DraftContent.model_validate(stored["content"])), stored[SENT_LETTER]


def letter_as_sent(stored: dict[str, Any]) -> str:
    """The user's letter when they pasted one back, else the system's."""
    return stored.get(SENT_LETTER) or letter_text(DraftContent.model_validate(stored["content"]))


def is_edited(stored: dict[str, Any]) -> bool:
    return bool(stored.get(SENT_LETTER))


def sign_off_as_sent(stored: dict[str, Any]) -> str:
    """The sign-off the user sent: in their pasted letter, the short line just above the line
    with their signature ("" when the signature is not there to find it by: a body sentence
    must never pass for a sign-off); else the system's."""
    content = DraftContent.model_validate(stored["content"])
    if not is_edited(stored):
        return content.sign_off.strip()
    signature = content.signature.strip().casefold()
    lines = [line.strip() for line in stored[SENT_LETTER].splitlines() if line.strip()]
    for index in range(len(lines) - 1, 0, -1):
        if signature and lines[index].casefold() == signature:
            above = lines[index - 1]
            return above if len(above.split()) <= _MAX_SIGN_OFF_WORDS else ""
    return ""


async def keep_sent_letter(
    sessions: async_sessionmaker[AsyncSession],
    draft_id: UUID,
    pasted: str,
    now: datetime,
    lease_seconds: float,
) -> dict[str, Any] | None:
    """The stored draft with the user's letter kept, or None while another call holds the draft
    or a new version is being written: that version would replace what is stored here. Under the
    draft's lease, like every other write of a draft."""
    async with draft_lease(sessions, draft_id, now, lease_seconds) as held:
        if not held:
            return None
        async with sessions() as session:
            draft = await read_draft(session, draft_id)
            if draft.status != "done":
                return None
            await save_finished(session, draft, with_sent_letter(draft.content, pasted), now)
            await session.commit()
            return draft.content
