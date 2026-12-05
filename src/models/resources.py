"""Content of the `profile://me` resource."""

from pydantic import BaseModel

from src.models.build_profile import (
    EducationLine,
    ExperienceLine,
    LanguageLine,
    SavedProfile,
    SkillLine,
)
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
