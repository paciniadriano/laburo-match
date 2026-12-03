"""add requirement split to job_extractions

Revision ID: f2a6c8e4b1d9
Revises: b26f6c4a7772
Create Date: 2026-12-03 10:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f2a6c8e4b1d9"
down_revision: str | Sequence[str] | None = "b26f6c4a7772"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Existing rows have no split yet: the first screening that needs one computes it.
    op.add_column("job_extractions", sa.Column("split", postgresql.JSONB(), nullable=True))
    op.add_column(
        "job_extractions",
        sa.Column("split_version_hash", sa.String(), server_default="", nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("job_extractions", "split_version_hash")
    op.drop_column("job_extractions", "split")
