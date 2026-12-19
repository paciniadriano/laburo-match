"""What the LLM extracts from one CV (the output contract of `profile_build`).

Everything here is a *proposal*: code checks every quote against the CV text, turns dates into
periods, drops personal identifiers and deduplicates skills and languages before anything
becomes evidence. Strict structured output requires every field, so "nothing found" is `[]` or
`""`.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel

from src.models.profile import Seniority

# detailed: used in a job, project or study bullet. mention: only listed. weak: the CV itself
# qualifies it as basic or vague ("basic", "coursework", "familiar with", "studying");
# weak evidence never gives `met`.
Strength = Literal["detailed", "mention", "weak"]
OtherKind = Literal["project", "education", "certification", "other"]
# `course` keeps a course from ever satisfying a degree requirement.
EducationLevel = Literal["secondary", "technical", "bachelor", "master", "doctorate", "course"]
EducationStatus = Literal["completed", "in_progress", "incomplete", "unknown"]
Cefr = Literal["A1", "A2", "B1", "B2", "C1", "C2"]


class CvExperience(BaseModel):
    title: str
    company: str  # as written, client included ("Acme (client: Example Bank)"); "" if none
    # "YYYY-MM" (or "YYYY" when the CV gives only the year); `end` may also be "present".
    start: str
    end: str
    quote: str  # verbatim: the line that names the role
    # Every technology or tool this job's own text names, its "Tech stack:" line included, as
    # written. Read item by item, it ties each one to the job it was used at; code turns them
    # into `detailed` skills resting on the job (see `cv_verify`).
    technologies: list[str]


class CvSkill(BaseModel):
    name: str
    strength: Strength
    quote: str  # verbatim: the shortest part of the CV that shows it
    # Positions (0-based) of the jobs whose text uses the skill: where it was used, which makes
    # it `detailed`, never for how long (a skill has no years; only jobs linked to a
    # requirement give years), so the model never has to invent dates for a skill.
    used_in_experiences: list[int]
    # Positions (0-based) in `other_items` (studies, projects) whose text uses it: real
    # evidence for the skill, but never years of professional experience.
    used_in_other: list[int]


class CvOtherItem(BaseModel):
    kind: OtherKind
    name: str
    start: str  # same formats as CvExperience, or "" when the CV gives no date
    end: str
    # Education only; "" for any other kind.
    level: EducationLevel | Literal[""]
    status: EducationStatus | Literal[""]
    quote: str
    technologies: list[str]  # as in CvExperience: what this study or project's text names


class CvLanguage(BaseModel):
    language: str  # ISO 639-1, e.g. "en"
    name: str  # as written, e.g. "Inglés"
    stated_level: str  # exactly as written: "C1", "native", "intermediate"; "" if none
    certificate: str  # exactly as written, "" if none; a course or an exam *taken* is not one
    # The model's reading of the stated level; "" when the CV gives none. Never applied
    # without the user's confirmation.
    cefr_estimate: Cefr | Literal[""]
    quote: str


class CvProfileDraft(BaseModel):
    cv_language: str  # ISO 639-1 of the CV text: a CV in Spanish that lists no Spanish
    experiences: list[CvExperience]
    skills: list[CvSkill]
    other_items: list[CvOtherItem]
    languages: list[CvLanguage]
    # Shown to the user for confirmation, never written into the profile on their own.
    suggested_target_roles: list[str]
    suggested_seniority: Seniority | Literal[""]
    stated_location: str  # city, region, country as written; "" if not stated
    stated_citizenships: list[str]  # ISO 3166-1 alpha-2, only if the CV states them


class CvInferredFields(BaseModel):
    """What one CV suggests about the profile, verified and stored with the CV.

    `build_profile` shows these for confirmation; nothing here is written into the profile
    until the user says so. The counts tell how much of the model's answer code threw away.
    """

    cv_language: str
    suggested_target_roles: list[str]
    suggested_seniority: Seniority | None
    stated_location: str  # city, region and country only
    stated_citizenships: list[str]
    # What "present" was counted as: today, or the day an older CV was saved. Ongoing jobs are
    # shown with it so the user can confirm they still work there.
    counted_until: date
    dropped_unverified: int  # items whose quote is not in the CV
    dropped_personal: int  # items that carried a personal identifier
