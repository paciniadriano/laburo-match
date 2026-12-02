"""Monthly usage counters for things with a hard cap (SerpApi searches)."""

from sqlalchemy import CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base


class UsageCounter(Base):
    """How much of a capped resource was used in one period.

    The caller names the period: "2026-12" for a calendar month, "2026-12-18" for SerpApi,
    whose quota renews on the account's renewal date. One row per counter and period, so
    reserving is a single atomic statement; a period that has not started has no row yet.
    """

    __tablename__ = "usage_counters"
    __table_args__ = (CheckConstraint("used >= 0", name="used"),)

    name: Mapped[str] = mapped_column(primary_key=True)  # "serpapi"
    period: Mapped[str] = mapped_column(
        primary_key=True
    )  # "2026-12" or a renewal date "2026-12-18"
    used: Mapped[int] = mapped_column(default=0)
