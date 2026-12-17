"""jobs declared details

Revision ID: 8c1f4e2b9a73
Revises: 54574dab2e07
Create Date: 2026-12-17 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8c1f4e2b9a73"
down_revision: str | Sequence[str] | None = "54574dab2e07"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """How the person is hired and what else the source declares. Jobs stored before this get
    them the next time their source returns them: a refresh rewrites every declared column."""
    op.add_column(
        "jobs",
        sa.Column("employment_type", sa.String(), server_default="unknown", nullable=False),
    )
    op.add_column(
        "jobs", sa.Column("declared_text", sa.String(), server_default="", nullable=False)
    )
    op.create_check_constraint(
        op.f("ck_jobs_employment_type"),
        "jobs",
        "employment_type IN ('full_time','part_time','freelance','internship','unknown')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_jobs_employment_type"), "jobs", type_="check")
    op.drop_column("jobs", "declared_text")
    op.drop_column("jobs", "employment_type")
