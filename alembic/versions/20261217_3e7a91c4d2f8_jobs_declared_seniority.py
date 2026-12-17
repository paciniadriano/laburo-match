"""jobs declared seniority, run_jobs without seniority_fit

Revision ID: 3e7a91c4d2f8
Revises: 8c1f4e2b9a73
Create Date: 2026-12-17 21:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3e7a91c4d2f8"
down_revision: str | Sequence[str] | None = "8c1f4e2b9a73"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LEVELS = "declared_seniority IN ('intern','junior','mid','senior','staff','lead')"


def upgrade() -> None:
    """The level a source declares on its form, for the seniority floor and the card. The
    comparison of the job's level with the user's (`seniority_fit`) is gone: the card names the
    level the employer wrote and the user compares. Dropped in the same deploy, with no user
    on the server (user decision, 2026-12-17): an old revision still running would fail
    writing the column."""
    op.add_column("jobs", sa.Column("declared_seniority", sa.String(), nullable=True))
    op.create_check_constraint(op.f("ck_jobs_declared_seniority"), "jobs", _LEVELS)
    op.drop_constraint(op.f("ck_run_jobs_seniority_fit"), "run_jobs", type_="check")
    op.drop_column("run_jobs", "seniority_fit")


def downgrade() -> None:
    op.add_column("run_jobs", sa.Column("seniority_fit", sa.String(), nullable=True))
    op.create_check_constraint(
        op.f("ck_run_jobs_seniority_fit"), "run_jobs", "seniority_fit IN ('under','fit','over')"
    )
    op.drop_constraint(op.f("ck_jobs_declared_seniority"), "jobs", type_="check")
    op.drop_column("jobs", "declared_seniority")
