"""Who the user is: account, profile and CV evidence."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, LargeBinary, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, CreatedAt, UuidPk


class User(Base):
    __tablename__ = "users"

    id: Mapped[UuidPk]
    # The subject claim from the auth provider; "local" when there is no auth.
    external_id: Mapped[str] = mapped_column(unique=True)
    # The email the user logged in with, from the token's `email` claim; None for the local
    # user or a token without it. So the owner can tell who a user is; never logged or traced.
    email: Mapped[str | None]
    created_at: Mapped[CreatedAt]


class Profile(Base):
    """One row per user. The JSONB blocks are validated by Pydantic models, not by the database."""

    __tablename__ = "profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    constraints: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    preferences: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    exclusions: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    writing_style: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    contact: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # Every write is `UPDATE ... WHERE profile_version = :expected` (optimistic concurrency).
    profile_version: Mapped[int] = mapped_column(default=1)
    schema_version: Mapped[int] = mapped_column(default=1)
    is_complete: Mapped[bool] = mapped_column(default=False)


class Evidence(Base):
    """One item of the user's background (E1, E2...). The LLM refers to it only by `label`."""

    __tablename__ = "evidence"
    __table_args__ = (
        UniqueConstraint("user_id", "label"),
        Index("ix_evidence_user_id_active", "user_id", "active"),
        CheckConstraint(
            "kind IN ('experience','skill','project','education','certification',"
            "'language','other','about')",
            name="kind",
        ),
        CheckConstraint("strength IN ('detailed','mention','weak')", name="strength"),
        CheckConstraint("source IN ('cv','user')", name="source"),
        CheckConstraint("cefr IN ('A1','A2','B1','B2','C1','C2')", name="cefr"),
        CheckConstraint(
            "level_source IN ('certificate','self_assessed','user_confirmed')",
            name="level_source",
        ),
        CheckConstraint("kind <> 'language' OR language IS NOT NULL", name="language_named"),
        CheckConstraint(
            "education_level IN ('secondary','technical','bachelor','master','doctorate','course')",
            name="education_level",
        ),
        CheckConstraint(
            "education_status IN ('completed','in_progress','incomplete','unknown')",
            name="education_status",
        ),
    )

    id: Mapped[UuidPk]
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    label: Mapped[str]  # "E1"
    kind: Mapped[str]
    name: Mapped[str]
    normalized_name: Mapped[str]
    # The item's own [[start, end], ...] as ISO dates; end null while it is still going on.
    # A CV skill has none: it rests on the jobs in `based_on`. Years are never stored: they are
    # computed when needed (`app.profile.evidence.years_of`), counting overlaps once.
    periods: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    # Labels of the items this one rests on: the jobs, studies and projects that use a skill.
    # A correction to a job reaches every skill used there; only jobs add years.
    based_on: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    # For an open period: the last day it counts until the user confirms it is still going on
    # (an old CV's "present" meant the day it was saved). NULL: it counts until today.
    counted_until: Mapped[date | None]
    quote: Mapped[str] = mapped_column(default="")
    strength: Mapped[str]
    source: Mapped[str] = mapped_column(default="cv")
    content_hash: Mapped[str]
    active: Mapped[bool] = mapped_column(default=True)
    # Language items only: which language, its CEFR level and where that level came from.
    language: Mapped[str | None]
    cefr: Mapped[str | None]
    level_source: Mapped[str | None]
    # Education items only: a course never satisfies a degree, an incomplete degree is not one.
    education_level: Mapped[str | None]
    education_status: Mapped[str | None]
    # NULL for evidence the user added in conversation. Deleting a CV deletes what came from it.
    cv_file_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("cv_files.id", ondelete="CASCADE")
    )
    created_at: Mapped[CreatedAt]


class CvFile(Base):
    """An uploaded CV, kept in Postgres because container disks are ephemeral."""

    __tablename__ = "cv_files"
    __table_args__ = (
        # At most one active CV per user, even when two uploads race.
        Index(
            "uq_cv_files_user_id_active",
            "user_id",
            unique=True,
            postgresql_where=text("active"),
        ),
    )

    id: Mapped[UuidPk]
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    content: Mapped[bytes] = mapped_column(LargeBinary)
    sha256: Mapped[str]
    page_count: Mapped[int]
    extracted_text: Mapped[str]
    # When the PDF says it was last saved: an old CV's "present" means present *then*.
    document_date: Mapped[date | None]
    uploaded_at: Mapped[CreatedAt]
    active: Mapped[bool] = mapped_column(default=True)
    # The `profile_build` cache: the version hash it ran with and the verified inferred fields.
    # A matching version means this CV was already read with today's prompt, schema and model.
    profile_build_version: Mapped[str | None]
    profile_build: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class ProfileChange(Base):
    """A previewed `update_profile` diff, applied only against the version it was computed from."""

    __tablename__ = "profile_changes"
    __table_args__ = (
        CheckConstraint("status IN ('pending','applied','superseded','stale')", name="status"),
        # A new preview supersedes the previous one; the database keeps only one pending.
        Index(
            "uq_profile_changes_user_id_pending",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[UuidPk]  # the change_id the host passes back
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    base_profile_version: Mapped[int]
    diff: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(default="pending")
    created_at: Mapped[CreatedAt]
    expires_at: Mapped[datetime]


__all__ = ["CvFile", "Evidence", "Profile", "ProfileChange", "User"]
