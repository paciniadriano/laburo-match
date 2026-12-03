"""What the LLM said about the user's evidence: the links of each atom, cached per user."""

import uuid
from typing import Any

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, CreatedAt


class AtomLink(Base):
    """The evidence items one atom ("React") is linked to, for one user.

    Valid as is while the linking setup (`version_hash`) and the evidence as the model sees it
    (`evidence_hash`: labels, names, the CV's words) are unchanged. Levels are not stored: they
    are computed when read, from the evidence as it is that day, so a date correction or an
    ongoing job's growing years never need the model again.
    """

    __tablename__ = "atom_links"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    atom_key: Mapped[str] = mapped_column(primary_key=True)
    version_hash: Mapped[str] = mapped_column(primary_key=True)
    evidence_hash: Mapped[str] = mapped_column(primary_key=True)
    # [{"evidence_id": "E5", "relation": "direct", "content_hash": "..."}]: the content hash of
    # each linked item when it was linked, so a later evidence change can tell whether the
    # links of a `met` atom still hold.
    links: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    created_at: Mapped[CreatedAt]
