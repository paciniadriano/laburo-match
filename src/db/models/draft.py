"""The application draft of one job for one user, and the lease that lets one call work on it."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, CreatedAt, UuidPk


class Draft(Base):
    """One row per user and job. `version` grows with each generation (the first, then one per
    round of feedback); the workflow of a version runs on the LangGraph thread
    `{id}:{version}`.

    `lease_until` in the future means a call is working on the draft right now; anyone else is
    told to call again. A call that dies leaves it to expire, and the next call resumes the
    thread from its checkpoint.
    """

    __tablename__ = "drafts"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id"),
        CheckConstraint("status IN ('in_progress','done','failed')", name="status"),
    )

    id: Mapped[UuidPk]
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"))
    version: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(default="in_progress")
    lease_until: Mapped[datetime | None]
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # the finished draft
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[datetime]
