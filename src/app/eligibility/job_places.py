"""Where a job is: its offices and the cities its location restrictions name, resolved in code.

Job-level and independent of who looks at it; eligibility rules receive the result, so they
stay pure. Two sources of offices:

- declared by the source in its own fields (`jobs.office_text`: Get on Board's cities), which
  is explicit and structured, like its modality;
- extracted from the posting text (`office_locations`: "Las Condes, Chile"), which counts only
  when its place name appears in the text, since a model can name an office the posting never
  mentions. An unverified office can only make a job doubtful.

When the text names a precise place inside a declared city (Las Condes in Santiago), the text
wins: it gives the better distance. Each office keeps how precise its place is: a neighbourhood
or comuna is precise, a city is only as precise as the city is big, and a region or province
says nothing about distance.

Location restrictions name cities the country table cannot read ("Santiago", "Quito,
Ecuador"). Each is looked up in GeoNames, within the country its own text names, else the
country the source declares, else anywhere under the homonym rules: the lookup is what makes
the country trustworthy, never the model's guess.
"""

import re
from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.geo.places import distance_km
from src.app.geo.resolve import country_of, resolve_place
from src.core.places import resolve_places
from src.core.text import fold
from src.models.job_facts import JobFacts
from src.models.place import Place

Precision = Literal["precise", "city", "area"]

# How far a city's offices can be from the point GeoNames gives the city: Las Condes is 10 km
# from the centre of Santiago, Belgrano 7 km from the centre of Buenos Aires.
CITY_SLACK_KM = 15.0
_PRECISE = frozenset({"PPLX", "ADM3"})
_AREAS = frozenset({"ADM1", "ADM2"})


@dataclass(frozen=True)
class JobOffice:
    written: str  # as the source or the posting writes it: "Las Condes, Chile"
    place: Place | None  # None when the snapshot cannot place it
    precision: Precision
    country: str  # ISO code, from the place or from a country the text names; "" if unknown
    declared: bool  # from the source's own fields, not the posting text
    verified: bool  # declared, or named in the posting text


@dataclass(frozen=True)
class JobPlaces:
    offices: list[JobOffice]
    # A place of a location restriction the country table cannot read -> its country.
    residence_countries: dict[str, str]


async def locate_job(
    session: AsyncSession,
    facts: JobFacts,
    posting_text: str,
    office_text: str = "",
    location_text: str = "",
) -> JobPlaces:
    """The job's offices and restriction cities. `office_text` and `location_text` are what
    the source declares (`jobs.office_text`, `jobs.location_text`)."""
    declared_country = _single_country(location_text)
    declared = [
        await _office(session, written, declared=True, verified=True)
        for written in _split_offices(office_text)
    ]
    folded_text = fold(posting_text)
    from_text = [
        await _office(
            session,
            written,
            declared=False,
            verified=_named_in(written, folded_text),
        )
        for written in facts.office_locations
    ]
    offices = [office for office in declared if not _covered(office, from_text)] + from_text
    cities = {
        place: country
        for restriction in facts.restrictions
        for place in restriction.places
        if (country := await _restriction_country(session, place, declared_country))
    }
    return JobPlaces(offices=offices, residence_countries=cities)


def _split_offices(office_text: str) -> list[str]:
    return [part.strip() for part in office_text.split(";") if part.strip()]


async def _office(session: AsyncSession, written: str, declared: bool, verified: bool) -> JobOffice:
    text = _commas(written)
    resolution = await resolve_place(session, text)
    place = resolution.place
    if place is None and not resolution.choices:
        # Nothing to measure from: a region named as an office ("Biobío") is still an area.
        place = (await resolve_place(session, text, as_area=True)).place
    if place is None:
        country = await _country_named(session, written) or await country_of(session, written)
        return JobOffice(written, None, "area", country, declared, verified)
    return JobOffice(written, place, _precision(place), place.country_code, declared, verified)


def _precision(place: Place) -> Precision:
    if place.feature_code in _PRECISE:
        return "precise"
    if place.feature_code in _AREAS:
        return "area"
    return "city"


def _covered(declared: JobOffice, from_text: list[JobOffice]) -> bool:
    """A declared city is redundant when the text places a verified office inside it."""
    if declared.place is None or declared.precision != "city":
        return False
    return any(
        office.verified
        and office.place is not None
        and office.place.country_code == declared.place.country_code
        and distance_km(office.place, declared.place) <= CITY_SLACK_KM
        for office in from_text
    )


def _named_in(written: str, folded_text: str) -> bool:
    """The office's place (before the first comma) appears in the posting, as whole words."""
    name = fold(_commas(written).split(",")[0])
    pattern = rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])"
    return bool(name) and re.search(pattern, folded_text) is not None


def _commas(written: str) -> str:
    """ "Santiago (Chile)" reads like "Santiago, Chile": parentheses hold a hint, like a comma."""
    return written.replace("(", ",").replace(")", "")


async def _restriction_country(session: AsyncSession, written: str, declared_country: str) -> str:
    """The country of a restriction place the table cannot read; "" when GeoNames cannot place
    it, or when the table can read it (countries and regions are the table's job)."""
    readable = resolve_places([written])
    if not readable.unknown or readable.ambiguous or readable.worldwide:
        return ""
    if re.search(r"\b(not|except|excluding|excepto|sin|outside|fuera)\b", fold(written)):
        return ""  # an exclusion: its country is not where the job is open
    whole = await country_of(session, written)
    if whole:
        return whole  # a country the hand-made table does not list ("Japan only")
    text = _commas(written)
    hint = await _country_named(session, written) or declared_country
    resolution = await resolve_place(session, text, hint)
    if resolution.place is None and hint == declared_country and declared_country:
        resolution = await resolve_place(session, text)  # the declared country is only a guess
    return resolution.place.country_code if resolution.place else ""


async def _country_named(session: AsyncSession, written: str) -> str:
    """The one country a place's own text names: inside it ("Santiago de Chile"), or as one of
    its parts ("Quito, Ecuador", "Tokyo, Japan")."""
    found = resolve_places([written]).countries
    if len(found) == 1:
        return next(iter(found))
    for part in reversed(_commas(written).split(",")[1:]):
        if country := await country_of(session, part):
            return country
    return ""


def _single_country(location_text: str) -> str:
    """The country a source declares for the job, when it declares exactly one."""
    parts = [part.strip() for part in location_text.split(",") if part.strip()]
    found = resolve_places(parts) if parts else None
    if found is None or found.unknown or len(found.countries) != 1:
        return ""
    return next(iter(found.countries))
