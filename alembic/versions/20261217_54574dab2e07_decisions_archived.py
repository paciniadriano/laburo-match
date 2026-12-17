"""decisions archived

Revision ID: 54574dab2e07
Revises: d47cee6768d5
Create Date: 2026-12-17 12:00:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "54574dab2e07"
down_revision: str | Sequence[str] | None = "d47cee6768d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """The user's 'discarded' decision is now 'archived': a job they no longer want in the
    list to review, not interested or just done with it. The old check would reject the new
    value, so it goes first and comes back with the new one after the rows are renamed."""
    op.drop_constraint(op.f("ck_decisions_status"), "decisions", type_="check")
    op.execute("UPDATE decisions SET status = 'archived' WHERE status = 'discarded'")
    op.create_check_constraint(
        op.f("ck_decisions_status"), "decisions", "status IN ('saved','archived','applied')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_decisions_status"), "decisions", type_="check")
    op.execute("UPDATE decisions SET status = 'discarded' WHERE status = 'archived'")
    op.create_check_constraint(
        op.f("ck_decisions_status"), "decisions", "status IN ('saved','discarded','applied')"
    )
