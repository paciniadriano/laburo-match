"""The query index: what each source request returned, shared by every user.

A source that declares `refresh_days` is asked at most that often per request; in between, a
search reads here what the request found last time. Nothing in these tables names a source's
own parameters: the request key and the state are built and read by the adapter alone.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, UuidPk


class SourceRequest(Base):
    """One request a source can be asked, its last successful answer and the source's state."""

    __tablename__ = "source_requests"
    __table_args__ = (UniqueConstraint("source", "request_key"),)

    id: Mapped[UuidPk]
    source: Mapped[str]
    request_key: Mapped[str]  # built by the adapter: "front-end developer|ar|es"
    last_fetched_at: Mapped[datetime]
    # Opaque to everything but the adapter (Google Jobs keeps its date-filter tokens here).
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")


class SourceRequestJob(Base):
    """A job a request returned. `first_seen_at` says how many new jobs each refresh brings."""

    __tablename__ = "source_request_jobs"

    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_requests.id", ondelete="CASCADE"), primary_key=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    first_seen_at: Mapped[datetime]
