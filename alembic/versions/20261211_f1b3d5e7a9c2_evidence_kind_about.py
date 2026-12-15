"""evidence kind about

Revision ID: f1b3d5e7a9c2
Revises: c6e8a0b2d4f7
Create Date: 2026-12-11 18:00:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1b3d5e7a9c2"
down_revision: str | Sequence[str] | None = "c6e8a0b2d4f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KINDS = "'experience','skill','project','education','certification','language','other'"


def upgrade() -> None:
    """The user's "about me" is evidence too: letters cite it, and the checks read its words."""
    # Autogenerate does not compare CHECK constraints: replaced by hand.
    op.drop_constraint(op.f("ck_evidence_kind"), "evidence", type_="check")
    op.create_check_constraint(op.f("ck_evidence_kind"), "evidence", f"kind IN ({_KINDS},'about')")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM evidence WHERE kind = 'about'")
    op.drop_constraint(op.f("ck_evidence_kind"), "evidence", type_="check")
    op.create_check_constraint(op.f("ck_evidence_kind"), "evidence", f"kind IN ({_KINDS})")
