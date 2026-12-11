"""Typed shape of the profile's JSONB blocks (`specs/system.md` §8).

`None` means "never asked", which is different from a confirmed empty value (`[]`). Unknown
values can only make a job `doubtful`; a confirmed empty value can make it `not_eligible`.
"""

from typing import Literal

from pydantic import BaseModel, Field

from src.models.place import Place

Modality = Literal["remote", "hybrid", "onsite"]
Seniority = Literal["intern", "junior", "mid", "senior", "staff", "lead"]


class Contact(BaseModel):
    """Used only to sign drafts; never sent to screening or matching."""

    name: str | None = None
    email: str | None = None
    linkedin: str | None = None
    github: str | None = None
    portfolio: str | None = None


class OfficeArea(BaseModel):
    """Where the person can go to an office: within `radius_km` of a place, or, with 0, only
    that place (an administrative area such as CABA or Partido de Lanús contains every place
    inside it). Resolved against GeoNames and confirmed by the person, never guessed."""

    label: str  # as confirmed: "Palermo, Ciudad Autónoma de Buenos Aires, AR"
    place: Place
    radius_km: int = Field(ge=0)

    def describe(self) -> str:
        """One line a person reads: "Palermo, … AR (only there)", "Quilmes, … AR + 30 km"."""
        if self.radius_km == 0:
            return f"{self.label} (only there)"
        return f"{self.label} + {self.radius_km} km"


class Constraints(BaseModel):
    """Hard constraints: eligibility filters on them."""

    country: str | None = None  # ISO 3166-1 alpha-2, e.g. "AR"
    citizenships: list[str] | None = None
    work_authorizations: list[str] | None = None  # countries or regions, e.g. "AR", "EU"
    security_clearance: bool | None = None
    visa_sponsorship_needed: bool | None = None
    accepted_modalities: list[Modality] | None = None
    # Needed only when hybrid or on-site work is accepted.
    office_areas: list[OfficeArea] | None = None


class Salary(BaseModel):
    amount: int = Field(ge=0)
    currency: str  # ISO 4217, e.g. "USD"
    period: Literal["year", "month", "hour"]


class Preferences(BaseModel):
    """Soft preferences: they rank jobs and shape drafts, never discard."""

    target_roles: list[str] | None = None
    seniority: Seniority | None = None
    preferred_stack: list[str] | None = None
    avoided_stack: list[str] | None = None
    min_salary: Salary | None = None


class Exclusions(BaseModel):
    """Confirmed by the user; the search prefilter applies them."""

    companies: list[str] | None = None
    keywords: list[str] | None = None
    max_job_age_days: int | None = None
    # The lowest level they want: a job whose title names only lower levels is left out.
    min_seniority: Seniority | None = None


class WritingStyle(BaseModel):
    tone: Literal["formal", "neutral", "casual"] | None = None
    length: Literal["short", "standard", "long"] | None = None
    phrases_to_avoid: list[str] | None = None
    signature: str | None = None
    notes: str | None = Field(default=None, max_length=500)
