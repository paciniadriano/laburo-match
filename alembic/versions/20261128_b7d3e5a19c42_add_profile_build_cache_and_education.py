"""add the profile_build cache, the CV document date and education level and status

Revision ID: b7d3e5a19c42
Revises: 321eeebd13a6
Create Date: 2026-11-28 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7d3e5a19c42"
down_revision: str | Sequence[str] | None = "321eeebd13a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("cv_files", sa.Column("document_date", sa.Date(), nullable=True))
    op.add_column("cv_files", sa.Column("profile_build_version", sa.String(), nullable=True))
    op.add_column(
        "cv_files",
        sa.Column("profile_build", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    op.add_column("evidence", sa.Column("education_level", sa.String(), nullable=True))
    op.add_column("evidence", sa.Column("education_status", sa.String(), nullable=True))
    # Autogenerate does not compare CHECK constraints on existing tables: written by hand.
    op.create_check_constraint(
        op.f("ck_evidence_education_level"),
        "evidence",
        "education_level IN ('secondary','technical','bachelor','master','doctorate','course')",
    )
    op.create_check_constraint(
        op.f("ck_evidence_education_status"),
        "evidence",
        "education_status IN ('completed','in_progress','incomplete','unknown')",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(op.f("ck_evidence_education_status"), "evidence", type_="check")
    op.drop_constraint(op.f("ck_evidence_education_level"), "evidence", type_="check")
    op.drop_column("evidence", "education_status")
    op.drop_column("evidence", "education_level")
    op.drop_column("cv_files", "profile_build")
    op.drop_column("cv_files", "profile_build_version")
    op.drop_column("cv_files", "document_date")
