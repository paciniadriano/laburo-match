"""add seniority fit and requirement counts to run_jobs

Revision ID: c3e7a9d1f5b8
Revises: a8d4f6b2c0e3
Create Date: 2026-12-03 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3e7a9d1f5b8"
down_revision: str | Sequence[str] | None = "a8d4f6b2c0e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Existing rows were judged without matching; their screening_hash no longer matches the
    # profile's, so the next search judges them again and fills these.
    op.add_column("run_jobs", sa.Column("seniority_fit", sa.String(), nullable=True))
    op.create_check_constraint(
        op.f("ck_run_jobs_seniority_fit"), "run_jobs", "seniority_fit IN ('under','fit','over')"
    )
    op.add_column(
        "run_jobs",
        sa.Column("requirements_met", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "run_jobs",
        sa.Column("requirements_scored", sa.Integer(), server_default="0", nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("run_jobs", "requirements_scored")
    op.drop_column("run_jobs", "requirements_met")
    op.drop_constraint(op.f("ck_run_jobs_seniority_fit"), "run_jobs", type_="check")
    op.drop_column("run_jobs", "seniority_fit")
