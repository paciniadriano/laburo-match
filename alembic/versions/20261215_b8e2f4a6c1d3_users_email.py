"""users email

Revision ID: b8e2f4a6c1d3
Revises: a4d7c9e1b3f5
Create Date: 2026-12-15 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b8e2f4a6c1d3"
down_revision: str | Sequence[str] | None = "a4d7c9e1b3f5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """The email the user logged in with, when the login token carries it; NULL otherwise
    (the local user, or a token without the claim)."""
    op.add_column("users", sa.Column("email", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "email")
