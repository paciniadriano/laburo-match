"""decisions fit_wrong

Revision ID: d47cee6768d5
Revises: b8e2f4a6c1d3
Create Date: 2026-12-16 17:52:29

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d47cee6768d5"
down_revision: str | Sequence[str] | None = "b8e2f4a6c1d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """The user's report that a job's fit band should be higher or lower ('' = none); every
    decision already stored has no report."""
    op.add_column(
        "decisions", sa.Column("fit_wrong", sa.String(), server_default="", nullable=False)
    )
    op.create_check_constraint(
        op.f("ck_decisions_fit_wrong"), "decisions", "fit_wrong IN ('','higher','lower')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_decisions_fit_wrong"), "decisions", type_="check")
    op.drop_column("decisions", "fit_wrong")
