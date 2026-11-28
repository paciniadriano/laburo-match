"""evidence rests on other items (based_on), open periods count until counted_until, no stored years

Revision ID: d4a8f2c6e1b7
Revises: b7d3e5a19c42
Create Date: 2026-11-28 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4a8f2c6e1b7"
down_revision: str | Sequence[str] | None = "b7d3e5a19c42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "evidence",
        sa.Column(
            "based_on",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
    )
    op.add_column("evidence", sa.Column("counted_until", sa.Date(), nullable=True))
    # Years are computed from the periods when needed; a stored copy went stale.
    op.drop_column("evidence", "years")


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column("evidence", sa.Column("years", sa.Double(), nullable=True))
    op.drop_column("evidence", "counted_until")
    op.drop_column("evidence", "based_on")
