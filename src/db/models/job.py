"""Job postings and the cache of facts extracted from them."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base, CreatedAt, UuidPk


class Job(Base):
    """A job posting. Shared when it comes from a source, private when the user pasted it."""

    __tablename__ = "jobs"
    __table_args__ = (
        # Two kinds of identity, so two partial unique indexes, each with its own WHERE.
        Index(
            "uq_jobs_source_external_id_shared",
            "source",
            "external_id",
            unique=True,
            postgresql_where=text("owner_user_id IS NULL"),
        ),
        Index(
            "uq_jobs_owner_user_id_content_hash_pasted",
            "owner_user_id",
            "content_hash",
            unique=True,
            postgresql_where=text("owner_user_id IS NOT NULL"),
        ),
        Index("ix_jobs_fingerprint", "fingerprint"),
        # Which sources exist is the registry's business, so a new source needs no migration.
        # The database keeps the two rules that protect users: a name that looks like one, and
        # "private if and only if pasted", so a pasted job can never become shared.
        CheckConstraint("source ~ '^[a-z][a-z0-9_]*$'", name="source_format"),
        CheckConstraint(
            "(source = 'pasted') = (owner_user_id IS NOT NULL)", name="source_pasted_iff_owned"
        ),
        CheckConstraint("modality IN ('remote','hybrid','onsite','unknown')", name="modality"),
        CheckConstraint(
            "employment_type IN ('full_time','part_time','freelance','internship','unknown')",
            name="employment_type",
        ),
        CheckConstraint(
            "declared_seniority IN ('intern','junior','mid','senior','staff','lead')",
            name="declared_seniority",
        ),
    )

    id: Mapped[UuidPk]
    source: Mapped[str]
    external_id: Mapped[str]
    # NULL = comes from a source and is shared; set = pasted by that user and private.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE")
    )
    url: Mapped[str] = mapped_column(default="")
    apply_url: Mapped[str] = mapped_column(default="")
    company: Mapped[str] = mapped_column(default="")
    company_normalized: Mapped[str] = mapped_column(default="")
    company_domain: Mapped[str] = mapped_column(default="")
    title: Mapped[str]
    location_text: Mapped[str] = mapped_column(default="")
    # Where the work happens, as the source declares it; "unknown" when it does not say.
    modality: Mapped[str] = mapped_column(default="unknown", server_default="unknown")
    # Who may apply to a remote job, as the source declares it: "anywhere", "Chile, Peru", "".
    residence_text: Mapped[str] = mapped_column(default="", server_default="")
    # Where the office of a hybrid or on-site job is, as the source declares it: "Santiago,
    # Chile; Valparaíso, Chile" (any of them), or "".
    office_text: Mapped[str] = mapped_column(default="", server_default="")
    # The pay, as the source declares it in its own fields: "USD 1500–2000 gross per month",
    # "105K–120K a year", or "". Shown and quoted, never compared.
    salary_text: Mapped[str] = mapped_column(default="", server_default="")
    # How the person is hired, as the source declares it; "unknown" when it does not say.
    employment_type: Mapped[str] = mapped_column(default="unknown", server_default="unknown")
    # The level the source declares on its form; NULL when it declares none.
    declared_seniority: Mapped[str | None]
    # What else the source declares, one "Label: value" line each ("Perks: …", "About the
    # company: …"): quoted by questions about the job, never read by code.
    declared_text: Mapped[str] = mapped_column(default="", server_default="")
    raw_text: Mapped[str]
    content_hash: Mapped[str]
    language: Mapped[str] = mapped_column(default="")
    posted_at: Mapped[datetime | None]
    first_seen_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]
    # Normalized company + title + location, for cross-portal dedupe (phase 4).
    fingerprint: Mapped[str] = mapped_column(default="")
    # NULL on canonical rows; a duplicate points straight to its canonical (no chains).
    canonical_job_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("jobs.id"))


class JobExtraction(Base):
    """Cache of `JobFacts` per job, valid while the text and the LLM setup are unchanged."""

    __tablename__ = "job_extractions"
    __table_args__ = (CheckConstraint("status IN ('ok','failed')", name="status"),)

    job_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), primary_key=True
    )
    # version_hash changes when prompt, examples, schema or model change; content_hash when
    # the posting text changes. Either one invalidates the cached row.
    version_hash: Mapped[str] = mapped_column(primary_key=True)
    content_hash: Mapped[str] = mapped_column(primary_key=True)
    status: Mapped[str]
    facts: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # How much of the posting the model read (the text is capped). Valid only while the text we
    # would send today has this same length: a changed cap re-extracts what it cut, nothing else.
    chars_read: Mapped[int] = mapped_column(default=0, server_default="0")
    # The requirements of `facts` split into atoms (`RequirementSplit`), computed the first time
    # a screening needs it. It lives on this row because it is valid exactly as long as these
    # facts are: a new extraction is a new row, with no split yet.
    split: Mapped[dict[str, Any] | None] = mapped_column(JSONB, default=None)
    split_version_hash: Mapped[str] = mapped_column(default="", server_default="")
    created_at: Mapped[CreatedAt]
