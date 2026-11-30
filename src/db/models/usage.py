"""Monthly usage counters for things with a hard cap (SerpApi searches)."""

from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base


class UsageCounter(Base):
    """How much of a capped resource was used in one calendar month (UTC).

    One row per counter and month, so reserving is a single atomic statement; a month that
    has not started has no row yet.
    """

    __tablename__ = "usage_counters"
    __table_args__ = (CheckConstraint("used >= 0", name="used"),)

    name: Mapped[str] = mapped_column(primary_key=True)  # "serpapi"
    period: Mapped[str] = mapped_column(primary_key=True)  # "2026-12"
    used: Mapped[int] = mapped_column(default=0)
