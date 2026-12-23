"""What `build_profile` returns: an upload link, or what the CV says for the user to confirm.

Compact on purpose: a tool result stays in the host's context for every later turn. Items carry
their evidence label (E1...), the only reference the rest of the system uses. Nothing here is
saved to the profile: the user confirms, then `update_profile` writes.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel

from src.models.profile import Constraints, Exclusions, Preferences, WritingStyle

# What an item says of its skills: the ones used there, joined by name across the CV's reading
# and what the user told. The item's period is the item's, never a skill's years: a skill used
# at a 10-year job may have been used for two of them (see `intervals_of`).
SkillsUsed = list[str]


class ExperienceLine(BaseModel):
    label: str
    name: str
    # "2019-06 to 2022-02"; "2022-03 to present (counted until 2026-11-28, to confirm)" until
    # the user confirms the job is still going on; then "2022-03 to present".
    period: str
    years: float | None  # as of today
    ongoing: bool
    counted_until: date | None  # set while an ongoing job waits for the user's confirmation
    skills: SkillsUsed = []


class SkillLine(BaseModel):
    label: str
    name: str
    strength: Literal["detailed", "mention", "weak"]
    # How many of the user's open jobs ask for it: what orders the list, and what tells them
    # which skills their market rewards. 0 before any search.
    asked_by_jobs: int = 0


class ProjectLine(BaseModel):
    label: str
    name: str
    skills: SkillsUsed = []


class CertificationLine(BaseModel):
    label: str
    name: str


class OtherLine(BaseModel):
    """Anything else the CV shows ability with (leading a migration, mentoring), often at a job."""

    label: str
    name: str


class EducationLine(BaseModel):
    label: str
    name: str
    level: str | None
    status: str | None
    skills: SkillsUsed = []


class LanguageLine(BaseModel):
    label: str
    language: str  # ISO 639-1
    name: str
    cefr: str | None  # None: the CV gives no level, so the user is asked
    level_source: str | None  # certificate / self_assessed / user_confirmed
    # A certificate's level or one read from words; never one the CV's line writes itself.
    to_confirm: bool


class VagueMention(BaseModel):
    """A claim the CV itself calls basic or vague: the user may want to strengthen it."""

    label: str
    name: str
    quote: str


class SuggestedFields(BaseModel):
    """What the CV suggests for the profile, never saved without the user's yes."""

    target_roles: list[str]
    seniority: str | None
    location: str  # city, region, country as the CV writes it; "" if not stated
    citizenships: list[str]  # ISO 3166-1 alpha-2


class SavedConstraints(Constraints):
    """The constraints as saved, with each office area as the line a person reads ("Palermo,
    Ciudad Autónoma de Buenos Aires, AR, the whole area"): coordinates and codes would only fill the
    host's context."""

    office_areas: list[str] | None = None

    @classmethod
    def of(cls, constraints: Constraints) -> SavedConstraints:
        areas = constraints.office_areas
        data = constraints.model_dump(exclude={"office_areas"})
        lines = None if areas is None else [area.describe() for area in areas]
        return cls.model_validate({**data, "office_areas": lines})


class SavedProfile(BaseModel):
    """What the profile holds now, as the user confirmed it. `None` is a field never asked and
    `[]` one confirmed empty, so a host can tell "missing" from "none"."""

    constraints: SavedConstraints
    preferences: Preferences
    exclusions: Exclusions
    writing_style: WritingStyle  # how drafts should read: the user can see and change it


class ToldLine(BaseModel):
    """One thing the user told that their open jobs ask for and the CV does not show."""

    name: str
    told: str  # the user's own words
    asked_in: int  # open jobs that ask for it
    named_in_cv: bool  # the CV names it, but not where it was used


class CvReviewItem(BaseModel):
    """One change to the base CV, counted over the user's open jobs."""

    # language: levels the user confirmed that the CV does not write; told: what the user told,
    # grouped by the CV's job, study or project where they used it; listed_only: the CV only
    # lists it and many jobs ask a level of it.
    kind: Literal["language", "told", "listed_only"]
    # language: the levels ("English B2"); told: the CV's job, study or project to write it in,
    # "" when none (a projects or courses section can hold it); listed_only: the part.
    item: str
    # open jobs that ask for it; for told, for the most asked of its lines; 0 for language
    asked_in: int
    open_jobs: int
    told: list[ToldLine] = []
    advice: str  # in English: what to change in the CV and why


class BuildProfileResult(BaseModel):
    status: Literal["upload_needed", "ready"]
    upload_url: str = ""  # only with status "upload_needed"
    upload_link_minutes: int = 0
    experiences: list[ExperienceLine] = []
    top_skills: list[SkillLine] = []  # the first few: never read it as every skill
    # Every skill, in top_skills' order: a skill is missing only if this list lacks it.
    skill_names: list[str] = []
    skills_total: int = 0
    projects: list[ProjectLine] = []
    about: str = ""  # their "about me", as they wrote it; "" when they have none
    education: list[EducationLine] = []
    certifications: list[CertificationLine] = []
    other: list[OtherLine] = []
    languages: list[LanguageLine] = []
    vague_mentions: list[VagueMention] = []
    saved: SavedProfile | None = None  # the profile as it stands; absent with an upload link
    # What the CV suggests for fields not yet settled; None when nothing is left to suggest.
    suggested: SuggestedFields | None = None
    missing_required_fields: list[str] = []
    # Everything to ask, in one message: the review stop never asks item by item.
    questions: list[str] = []
    items_dropped: int = 0  # proposed by the model but not kept (unverifiable or personal)
    # Changes to the base CV that the user's open jobs reward; empty before any search.
    cv_review: list[CvReviewItem] = []
    next_step_hint: str
