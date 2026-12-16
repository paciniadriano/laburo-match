"""What the user did with a job: saved it, discarded it or applied to it."""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, CreatedAt

REASON_MAX_CHARS = 500


class Decision(Base):
    """One row per user and job; recording again replaces the status and the reason.

    No history: the latest decision is the one that counts, and a mistake is corrected by
    recording again. `eligibility_wrong` is the user's report that the job's verdict is wrong:
    data for the developer (eval candidates), never read to change a verdict. `fit_wrong` is
    their report that the fit band is too low (`higher`) or too high (`lower`) once the gaps
    were checked with them: data to calibrate the band from, never read to change one.
    """

    __tablename__ = "decisions"
    __table_args__ = (
        CheckConstraint("status IN ('saved','discarded','applied')", name="status"),
        CheckConstraint(f"char_length(reason) <= {REASON_MAX_CHARS}", name="reason_length"),
        CheckConstraint("fit_wrong IN ('','higher','lower')", name="fit_wrong"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id"), primary_key=True)
    status: Mapped[str]
    reason: Mapped[str] = mapped_column(default="")
    eligibility_wrong: Mapped[bool] = mapped_column(default=False)
    fit_wrong: Mapped[str] = mapped_column(default="", server_default="")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[datetime]
