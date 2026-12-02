"""What the LLM extracts from one job posting (the output contract of `job_extraction`).

Everything here is a *proposal*: code verifies the quotes and the email against the posting
text before anything is used. Fields are never optional because strict structured output
requires every field; "nothing found" is an empty list or an empty string.
"""

from typing import Literal

from pydantic import BaseModel

from src.config.data.levels import Cefr
from src.models.cv_profile import EducationLevel
from src.models.profile import Seniority

RestrictionKind = Literal[
    "location",
    "citizenship",
    "work_authorization",
    "payroll",
    "timezone",
    "visa",
    "modality",
]
# explicit: stated directly. inferred: deduced from indirect signals.
# contradictory: the posting contradicts itself (both quotes are listed).
EvidenceKind = Literal["explicit", "inferred", "contradictory"]
PlaceScope = Literal["countries", "region", "worldwide", "not_applicable"]
WorkModality = Literal["remote", "hybrid", "onsite", "unknown"]


class Restriction(BaseModel):
    kind: RestrictionKind
    evidence_kind: EvidenceKind
    quotes: list[str]
    places: list[str]  # as written in the posting, e.g. ["Latin America"]
    place_scope: PlaceScope
    # Places the restriction leaves out ("Not open to candidates in Brazil" -> ["Brazil"]), as
    # written. Code keeps one only if it appears in a verified quote of the restriction.
    excluded_places: list[str]


RequirementType = Literal[
    "skill", "experience", "language", "education", "credential", "soft", "condition"
]
Necessity = Literal["required", "nice_to_have", "unspecified"]


class Requirement(BaseModel):
    """One requirement as the posting states it, before it is split into atoms for matching.

    Fields that only apply to one type are empty for the others ("", 0, false).
    """

    text: str  # normalized to English, close to the posting's wording; compounds kept whole
    quote: str  # verbatim; code empties it when it is not in the posting
    type: RequirementType
    required: Necessity
    min_years: float  # 0 = the posting asks for no number of years
    qualifier: str  # "advanced", "strong", "solid"...; "" if none. Shown, never scored (yet)
    language: str  # ISO 639-1 for `language` requirements, else ""
    cefr: Cefr | Literal[""]  # level asked for a language; "" if the posting states none
    education_level: EducationLevel | Literal[""]  # for `education`, else ""
    equivalent_experience_ok: bool  # "or equivalent experience" (education only)


FlagKind = Literal["works_for_client"]


class Flag(BaseModel):
    """A badge on the card that never changes a verdict; it needs a verified quote."""

    kind: FlagKind
    quote: str


class JobFacts(BaseModel):
    is_job_posting: bool
    language: str  # ISO 639-1 of the posting text, e.g. "es"
    work_modality: WorkModality
    restrictions: list[Restriction]
    office_locations: list[str]  # "City, Country" where the person must be present
    apply_email: str  # "" unless the posting states one
    requirements: list[Requirement]
    seniority: list[Seniority]  # levels the posting asks for ("Ssr/Sr" -> mid, senior); [] = none
    flags: list[Flag]
