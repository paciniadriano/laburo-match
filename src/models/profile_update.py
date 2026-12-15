"""What `profile_update_parse` returns: the user's change, as a structured diff.

The model reads the user's words next to the current profile and answers with the *new value*
of every field the user changed, and null for every field they did not mention. A list holds
the whole new list (adding "Go" to the preferred stack returns the old items plus Go), so
applying a change is plain replacement and the preview can show old -> new. `[]` is a confirmed
empty value ("I have no other citizenship"), never "unchanged".

Evidence edits name items by label (E1...), the way `build_profile` showed them. Code checks
every label against the user's active evidence before a preview is stored.

Strict structured output requires every field, so nothing here has a default.
"""

import re
from typing import Literal

from pydantic import BaseModel, field_validator

from src.config.data.countries import ISO_COUNTRY_CODES
from src.models.cv_profile import Cefr, Strength
from src.models.profile import Modality, Salary, Seniority

_MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")


def _country_code(value: str) -> str:
    """ISO 3166-1 alpha-2, upper case. A code that is not on the ISO list ("UK", "XX") makes
    the answer invalid, so the model gets its one retry instead of a wrong country reaching
    eligibility."""
    code = value.strip().upper()
    if code not in ISO_COUNTRY_CODES:
        raise ValueError(f"{value!r} is not an ISO 3166-1 alpha-2 country code")
    return code


class AreaRequest(BaseModel):
    """An office area as the user says it; code resolves `place` against GeoNames."""

    place: str  # "Palermo, Buenos Aires", "Partido de Lanús"
    radius_km: int | None  # 0 = only that place; null = where they live, no distance said


class ConstraintsChange(BaseModel):
    country: str | None
    citizenships: list[str] | None
    work_authorizations: list[str] | None  # country codes, or "EU"
    security_clearance: bool | None
    visa_sponsorship_needed: bool | None
    accepted_modalities: list[Modality] | None
    office_areas: list[AreaRequest] | None

    @field_validator("country")
    @classmethod
    def _country(cls, value: str | None) -> str | None:
        return None if value is None else _country_code(value)

    @field_validator("citizenships")
    @classmethod
    def _citizenships(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else [_country_code(code) for code in value]

    @field_validator("work_authorizations")
    @classmethod
    def _authorizations(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return ["EU" if code.strip().upper() == "EU" else _country_code(code) for code in value]


class PreferencesChange(BaseModel):
    target_roles: list[str] | None
    seniority: Seniority | None
    preferred_stack: list[str] | None
    avoided_stack: list[str] | None
    min_salary: Salary | None


class ExclusionsChange(BaseModel):
    companies: list[str] | None
    keywords: list[str] | None
    max_job_age_days: int | None
    min_seniority: Seniority | None


class WritingStyleChange(BaseModel):
    tone: Literal["formal", "neutral", "casual"] | None
    phrases_to_avoid: list[str] | None
    signature: str | None
    notes: str | None


class LanguageLevelEdit(BaseModel):
    """The level the user confirms or states. Saved as `user_confirmed`."""

    label: str  # the language item it sets; "" for a language the CV does not list
    language: str  # ISO 639-1, e.g. "es"
    name: str  # the language in English ("Portuguese"); names a language the CV does not list
    cefr: Cefr  # "native" is C2


class JobEnded(BaseModel):
    """An ongoing job the user says is over."""

    label: str
    last_month: str  # "YYYY-MM": the last month they worked there

    @field_validator("last_month")
    @classmethod
    def _month(cls, value: str) -> str:
        if not _MONTH.fullmatch(value):
            raise ValueError(f"{value!r} is not a month in YYYY-MM form")
        return value


class EducationStatusEdit(BaseModel):
    """How a study ended up, as the user says it. The CV often does not say, and a degree
    requirement can only be met by a completed one."""

    label: str  # the education item
    status: Literal["completed", "in_progress", "incomplete"]  # incomplete: left unfinished


class UserEvidenceItem(BaseModel):
    """The user's own argument for a skill ("I used Docker at Nimbus to ship every service").

    It has no dates: like a CV skill, its years come from the jobs in `based_on`.
    """

    kind: Literal["skill", "project", "other"]
    name: str
    statement: str  # the user's words, kept as their claim; never turned into new facts
    strength: Strength  # detailed: says what they did with it; weak: "a little", "basic"
    based_on: list[str]  # labels of the jobs, studies or projects where they used it


class ProfileDiff(BaseModel):
    constraints: ConstraintsChange
    preferences: PreferencesChange
    exclusions: ExclusionsChange
    writing_style: WritingStyleChange
    language_levels: list[LanguageLevelEdit]
    ongoing_confirmed: list[str]  # labels of ongoing jobs the user still works at
    jobs_ended: list[JobEnded]
    education_status: list[EducationStatusEdit]
    evidence_added: list[UserEvidenceItem]
    # The user's whole new "about me" (who they are, what they mostly did, what interests
    # them), word for word; None when they say nothing about it. It replaces the current one.
    about: str | None
    # Parts of the request that map to no field: shown, so the user can rephrase them.
    not_understood: list[str]
