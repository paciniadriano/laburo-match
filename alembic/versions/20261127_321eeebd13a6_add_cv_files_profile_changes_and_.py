"""add cv files, profile changes and language evidence

Revision ID: 321eeebd13a6
Revises: 4f2b8c1d7e93
Create Date: 2026-11-27 18:03:39

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "321eeebd13a6"
down_revision: str | Sequence[str] | None = "4f2b8c1d7e93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "cv_files",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("sha256", sa.String(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column("extracted_text", sa.String(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_cv_files_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cv_files")),
    )
    op.create_index(
        "uq_cv_files_user_id_active",
        "cv_files",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("active"),
    )

    op.create_table(
        "profile_changes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("base_profile_version", sa.Integer(), nullable=False),
        sa.Column("diff", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending','applied','superseded','stale')",
            name=op.f("ck_profile_changes_status"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_profile_changes_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_profile_changes")),
    )
    op.create_index(
        "uq_profile_changes_user_id_pending",
        "profile_changes",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )

    op.add_column("evidence", sa.Column("language", sa.String(), nullable=True))
    op.add_column("evidence", sa.Column("cefr", sa.String(), nullable=True))
    op.add_column("evidence", sa.Column("level_source", sa.String(), nullable=True))
    op.add_column("evidence", sa.Column("cv_file_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_evidence_cv_file_id_cv_files"),
        "evidence",
        "cv_files",
        ["cv_file_id"],
        ["id"],
        ondelete="CASCADE",
    )
    # Autogenerate does not compare CHECK constraints on existing tables: written by hand.
    op.create_check_constraint(
        op.f("ck_evidence_cefr"), "evidence", "cefr IN ('A1','A2','B1','B2','C1','C2')"
    )
    op.create_check_constraint(
        op.f("ck_evidence_level_source"),
        "evidence",
        "level_source IN ('certificate','self_assessed','user_confirmed')",
    )
    op.create_check_constraint(
        op.f("ck_evidence_language_named"),
        "evidence",
        "kind <> 'language' OR language IS NOT NULL",
    )

    op.add_column(
        "profiles",
        sa.Column(
            "contact",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("profiles", "contact")
    op.drop_constraint(op.f("ck_evidence_language_named"), "evidence", type_="check")
    op.drop_constraint(op.f("ck_evidence_level_source"), "evidence", type_="check")
    op.drop_constraint(op.f("ck_evidence_cefr"), "evidence", type_="check")
    op.drop_constraint(op.f("fk_evidence_cv_file_id_cv_files"), "evidence", type_="foreignkey")
    op.drop_column("evidence", "cv_file_id")
    op.drop_column("evidence", "level_source")
    op.drop_column("evidence", "cefr")
    op.drop_column("evidence", "language")
    op.drop_index("uq_profile_changes_user_id_pending", table_name="profile_changes")
    op.drop_table("profile_changes")
    op.drop_index("uq_cv_files_user_id_active", table_name="cv_files")
    op.drop_table("cv_files")
