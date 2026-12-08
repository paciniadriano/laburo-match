"""Content of the `profile://me` and `pipeline://me` resources."""

from datetime import datetime

from pydantic import BaseModel

from src.models.build_profile import (
    EducationLine,
    ExperienceLine,
    LanguageLine,
    SavedProfile,
    SkillLine,
)
from src.models.decisions import DecisionStatus
from src.models.profile import WritingStyle


class ProfileResource(BaseModel):
    """What the profile holds and what the CV shows, as `build_profile` summarizes it. No
    contact data: the profile stores none, and evidence keeps no personal identifiers."""

    saved: SavedProfile
    writing_style: WritingStyle
    experiences: list[ExperienceLine]
    top_skills: list[SkillLine]
    skills_total: int
    education: list[EducationLine]
    languages: list[LanguageLine]


class PipelineEntry(BaseModel):
    job_id: str
    title: str
    status: DecisionStatus
    decided_at: datetime


class PipelineResource(BaseModel):
    """The user's decisions at a glance: counts, and the saved and applied jobs by title."""

    saved: int
    applied: int
    discarded: int
    jobs: list[PipelineEntry]  # saved and applied, the latest decision first
