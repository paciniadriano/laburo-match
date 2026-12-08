"""Importing this package registers every table on `Base.metadata` (Alembic relies on it)."""

from src.db.models.decision import Decision
from src.db.models.draft import Draft
from src.db.models.geo import GeoPlace, GeoSnapshot
from src.db.models.job import Job, JobExtraction
from src.db.models.matching import AtomLink
from src.db.models.profile import CvFile, Evidence, Profile, ProfileChange, User
from src.db.models.run import RunJob, SearchRun
from src.db.models.source_index import SourceRequest, SourceRequestJob
from src.db.models.usage import UsageCounter

__all__ = [
    "AtomLink",
    "CvFile",
    "Decision",
    "Draft",
    "Evidence",
    "GeoPlace",
    "GeoSnapshot",
    "Job",
    "JobExtraction",
    "Profile",
    "ProfileChange",
    "RunJob",
    "SearchRun",
    "SourceRequest",
    "SourceRequestJob",
    "UsageCounter",
    "User",
]
