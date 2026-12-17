"""A stored job as seen by the search steps that filter and rank it."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from src.models.profile import Seniority


@dataclass(frozen=True)
class Candidate:
    job_id: UUID
    title: str
    posted_at: datetime | None
    modality: str = "unknown"  # as the source declares it
    location_text: str = ""  # as the source declares it: "Chile", "Remote"...
    raw_text: str = ""  # the posting body, for the prefilter's look at the prose
    company: str = ""  # normalized ("acme inc"), "" when the source does not name it
    residence_text: str = ""  # who may apply to a remote job: "anywhere", "Chile, Peru", ""
    first_seen_at: datetime | None = None  # when we first stored it: a floor for its age
    office_text: str = ""  # office cities of a hybrid or on-site job: "Santiago, Chile; …"
    declared_seniority: Seniority | None = None  # the level its source declares, if any
