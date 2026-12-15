"""run_jobs prefilter detail

Revision ID: a4d7c9e1b3f5
Revises: f1b3d5e7a9c2
Create Date: 2026-12-15 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a4d7c9e1b3f5"
down_revision: str | Sequence[str] | None = "f1b3d5e7a9c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """The concrete value behind a discard ("crypto", "Java, PHP"), so the card can say it.
    Rows judged before keep "" and show the reason in general words."""
    op.add_column(
        "run_jobs",
        sa.Column("prefilter_detail", sa.String(), server_default="", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("run_jobs", "prefilter_detail")
