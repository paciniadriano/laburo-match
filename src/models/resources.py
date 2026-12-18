"""Content of the `profile://me` and `pipeline://me` resources."""

from datetime import datetime

from pydantic import BaseModel

from src.models.build_profile import (
    CertificationLine,
    EducationLine,
    ExperienceLine,
    LanguageLine,
    OtherLine,
    ProjectLine,
    SavedProfile,
    SkillLine,
)
from src.models.decisions import DecisionStatus


class ProfileResource(BaseModel):
    """What the profile holds and what the CV shows, as `build_profile` summarizes it. No
    contact data: the profile stores none, and evidence keeps no personal identifiers."""

    saved: SavedProfile  # writing style included
    experiences: list[ExperienceLine]
    top_skills: list[SkillLine]
    # Every skill, in top_skills' order: a skill is missing only if this list lacks it.
    skill_names: list[str]
    skills_total: int
    projects: list[ProjectLine]
    about: str  # their "about me", as they wrote it; "" when they have none
    education: list[EducationLine]
    certifications: list[CertificationLine]
    other: list[OtherLine]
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
    archived: int
    jobs: list[PipelineEntry]  # saved and applied, the latest decision first
