"""jobs.source: structural rules instead of a fixed list of sources

Revision ID: a1c5d9e3f7b2
Revises: d4a8f2c6e1b7
Create Date: 2026-12-01 09:00:00
"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a1c5d9e3f7b2"
down_revision: str | Sequence[str] | None = "d4a8f2c6e1b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(op.f("ck_jobs_source"), "jobs", type_="check")
    op.create_check_constraint(
        op.f("ck_jobs_source_format"), "jobs", "source ~ '^[a-z][a-z0-9_]*$'"
    )
    op.create_check_constraint(
        op.f("ck_jobs_source_pasted_iff_owned"),
        "jobs",
        "(source = 'pasted') = (owner_user_id IS NOT NULL)",
    )


def downgrade() -> None:
    """Downgrade schema. Fails if a source outside the old list has stored jobs."""
    op.drop_constraint(op.f("ck_jobs_source_pasted_iff_owned"), "jobs", type_="check")
    op.drop_constraint(op.f("ck_jobs_source_format"), "jobs", type_="check")
    op.create_check_constraint(
        op.f("ck_jobs_source"), "jobs", "source IN ('google_jobs','getonbrd','pasted')"
    )
