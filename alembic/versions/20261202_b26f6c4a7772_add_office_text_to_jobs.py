"""add office_text to jobs

Revision ID: b26f6c4a7772
Revises: 0584358e9268
Create Date: 2026-12-02 17:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b26f6c4a7772"
down_revision: str | Sequence[str] | None = "0584358e9268"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Existing rows get "": the next search that sees them again fills in the real value.
    op.add_column("jobs", sa.Column("office_text", sa.String(), server_default="", nullable=False))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("jobs", "office_text")
