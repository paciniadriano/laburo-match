"""Requirements about who may be hired: a citizenship, the right to work in a country, a
security clearance. Compared with the profile in code (`specs/system.md` 11.3).

Each check answers one of four ways, and `rules.py` turns the answer into a verdict:
- met: the profile meets it. It says who may be hired, not where the work is done, so it is
  never a sign that the user may work from their country.
- unmet: the profile's known values do not meet it (`not_eligible`, unless contradicted).
- ask_user: the profile has not answered yet (`None`), so the user is asked once, at the
  review stop, instead of the job being discarded on missing data.
- unclear: the posting does not say which country (`doubtful`, a question for the recruiter).
"""

import re
from dataclasses import dataclass
from typing import Literal

from src.config.data.locations import CLEARANCE_MARKERS, COUNTRIES, REGIONS, US_PAYROLL_MARKERS
from src.core.places import PlaceResolution, resolve_places
from src.core.text import fold
from src.models.job_facts import Restriction
from src.models.profile import Constraints

Outcome = Literal["met", "unmet", "ask_user", "unclear"]


@dataclass(frozen=True)
class RequirementCheck:
    outcome: Outcome
    asks_for: str  # "US citizenship", "the right to work in the US", "a security clearance"
    question: str = ""  # for the user (ask_user) or for the recruiter (unclear)


def quote_has_any(restriction: Restriction, markers: tuple[str, ...]) -> bool:
    """Whether the restriction's verified quotes contain one of the markers as whole words,
    ignoring case and accents: the employer's words decide, never the model's reading."""
    return text_has_any(" ".join(restriction.quotes), markers)


def text_has_any(text: str, markers: tuple[str, ...]) -> bool:
    text = fold(text)
    return any(
        re.search(rf"(?<![a-z0-9]){re.escape(marker)}(?![a-z0-9])", text) for marker in markers
    )


def is_us_payroll(restriction: Restriction) -> bool:
    """W2, SSN: paid through the US system, so only someone allowed to work there qualifies."""
    return quote_has_any(restriction, US_PAYROLL_MARKERS)


def _profile_countries(codes: list[str] | None) -> frozenset[str]:
    """The profile stores ISO codes, and "EU" for the whole Union: never place names."""
    return frozenset().union(*(REGIONS.get(code, {code}) for code in codes or []))


def _where(places: PlaceResolution, as_written: list[str]) -> str:
    """Countries by their own name, so "US", "USA" and "U.S." in three postings make one
    question at the review stop; a long list (a region) or an unreadable place as written."""
    if _clear(places) and len(places.countries) <= 3:
        return ", ".join(sorted(COUNTRIES.get(c, (c,))[0] for c in places.countries))
    return ", ".join(as_written) or "an unnamed country"


def _clear(places: PlaceResolution) -> bool:
    """Every place named is a known country or a known group of countries."""
    return bool(places.countries) and not (places.unknown or places.ambiguous or places.worldwide)


def _clearance(constraints: Constraints) -> RequirementCheck:
    asks_for = "a security clearance"
    if constraints.security_clearance is None:
        return RequirementCheck("ask_user", asks_for, "Do you hold an active security clearance?")
    return RequirementCheck("met" if constraints.security_clearance else "unmet", asks_for)


def _citizenship(places: PlaceResolution, where: str, constraints: Constraints) -> RequirementCheck:
    asks_for = f"{where} citizenship"
    held = _profile_countries(constraints.citizenships)
    if held & places.countries:  # any one of the citizenships asked for is enough
        return RequirementCheck("met", asks_for)
    if not _clear(places):
        return RequirementCheck("unclear", asks_for, "Which citizenships does the role accept?")
    if constraints.citizenships is None:
        return RequirementCheck("ask_user", asks_for, "Which citizenships do you hold?")
    return RequirementCheck("unmet", asks_for)


def _right_to_work(
    places: PlaceResolution, where: str, constraints: Constraints
) -> RequirementCheck:
    """A citizen may always work in their own country, so citizenships count as authorizations.
    The profile's authorizations list only permits besides citizenships, so a "no" needs both
    answered: someone with no other permit might still be a citizen there."""
    asks_for = f"the right to work in {where}"
    allowed = _profile_countries(constraints.work_authorizations) | _profile_countries(
        constraints.citizenships
    )
    if allowed & places.countries:
        return RequirementCheck("met", asks_for)
    if not _clear(places):
        return RequirementCheck(
            "unclear", asks_for, "In which country must candidates be authorized to work?"
        )
    if constraints.work_authorizations is None:
        return RequirementCheck("ask_user", asks_for, f"Are you authorized to work in {where}?")
    if constraints.citizenships is None:
        return RequirementCheck("ask_user", asks_for, "Which citizenships do you hold?")
    return RequirementCheck("unmet", asks_for)


def check_requirement(restriction: Restriction, constraints: Constraints) -> list[RequirementCheck]:
    """The checks one explicit citizenship, work-authorization or US-payroll restriction asks for.

    A clearance quote is checked as a clearance; its citizenship is checked too when the quote
    names a country ("US citizens with an active clearance"). A restriction that names no
    country is unclear, unless it is only a clearance.
    """
    checks = []
    if quote_has_any(restriction, CLEARANCE_MARKERS):
        checks.append(_clearance(constraints))
        if not restriction.places:
            return checks
    if restriction.kind == "payroll":  # only US payroll gets here
        us = resolve_places(["US"])
        return [*checks, _right_to_work(us, _where(us, ["US"]), constraints)]
    places = resolve_places(restriction.places)
    where = _where(places, restriction.places)
    if restriction.kind == "citizenship":
        checks.append(_citizenship(places, where, constraints))
    else:
        checks.append(_right_to_work(places, where, constraints))
    return checks
