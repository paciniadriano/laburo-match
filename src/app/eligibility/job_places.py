"""Where a job is: its offices, and the countries its location restrictions name that the
country table lacks, resolved in code.

Job-level and independent of who looks at it; eligibility rules receive the result, so they
stay pure. Two sources of offices:

- declared by the source in its own fields (`jobs.office_text`: Get on Board's cities), which
  is explicit and structured, like its modality;
- extracted from the posting text (`office_locations`: "Las Condes, Chile"), which counts only
  when its place name appears in the text, since a model can name an office the posting never
  mentions. An unverified office can only make a job doubtful.

When the source declares offices, the employer's form beats the prose, as it does for countries
and modality: an office from the text counts only near a declared one, where it says which part
of a declared city (Las Condes in Santiago) and replaces that city, since it gives the better
distance. Far away, or not in the map, it is dropped: company templates name other offices
("la sede San Carlos de Apoquindo" in a Duoc UC job declared in Concepción, "ubicada en Las
Condes" in a BC Tecnología job declared in Buenos Aires). Measured on 2026-12-02: none of the 14
recorded jobs with both kinds had a text office far from a declared one, so the rule removes
templates only. Without declared offices (Google Jobs, pasted postings), the text is all there
is. Each office keeps how precise its place is: a neighbourhood
or comuna is precise, a city is only as precise as the city is big, and a region or province
says nothing about distance.

In a hybrid or on-site job (the source's modality first, else the model's), a city an explicit
location restriction names is the office, not where to live: "La modalidad híbrida que
ofrecemos, ubicada en Las Condes" is extracted as a location restriction, and read as a place
to live it would rule out everyone outside Chile, even for a job declared in Buenos Aires.
Measured on the stored extractions: none of the cities such restrictions named was a residence
requirement. Those places become offices (looked up within the country their own text names,
else the country the source declares, else anywhere) and leave the location judgement. In a
remote job such a city stays a place the code cannot read: doubtful, never a "no".

A restriction place that is a whole country the hand-made table lacks ("Japan only") gets its
code from GeoNames' country rows.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.geo.places import contains, distance_km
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
    # Places of location restrictions that are the office of an office job, not a residence.
    office_places: frozenset[str] = frozenset()
    # Places of location restrictions that are whole countries the table lacks -> ISO code.
    country_names: dict[str, str] = field(default_factory=dict)


async def locate_job(
    session: AsyncSession,
    facts: JobFacts,
    posting_text: str,
    office_text: str = "",
    location_text: str = "",
    declared_modality: str = "unknown",
) -> JobPlaces:
    """The job's offices and restriction countries. `office_text`, `location_text` and
    `declared_modality` are what the source declares (`jobs.office_text`, `jobs.location_text`,
    `jobs.modality`)."""
    modality = declared_modality if declared_modality != "unknown" else facts.work_modality
    declared_country = _single_country(location_text)
    declared = [
        await _office(session, written, declared=True, verified=True)
        for written in _split_offices(office_text)
    ]
    folded_text = fold(posting_text)
    office_places: list[str] = []
    country_names: dict[str, str] = {}
    for place in _unread_restriction_places(facts):
        if country := await country_of(session, place):
            country_names[place] = country
        elif modality in ("hybrid", "onsite") and _is_explicit_location(facts, place):
            office_places.append(place)
    from_text = [
        await _office(
            session,
            written,
            declared=False,
            verified=_named_in(written, folded_text),
        )
        for written in facts.office_locations
    ] + [
        await _office(
            session,
            written,
            declared=False,
            verified=_named_in(written, folded_text),
            country_hint=await _country_named(session, written) or declared_country,
        )
        for written in office_places
    ]
    if any(office.place is not None for office in declared):
        from_text = [office for office in from_text if _near_declared(office, declared)]
    offices = [office for office in declared if not _covered(office, from_text)] + from_text
    return JobPlaces(offices, frozenset(office_places), country_names)


def _near_declared(office: JobOffice, declared: list[JobOffice]) -> bool:
    """The office lies inside, or within a city's reach of, an office the source declares."""
    place = office.place
    return place is not None and any(
        d.place is not None
        and (contains(d.place, place) or distance_km(d.place, place) <= CITY_SLACK_KM)
        for d in declared
    )


def _unread_restriction_places(facts: JobFacts) -> list[str]:
    """Places of location restrictions the country table cannot read, exclusions apart
    ("not Brazil" is not where the job is). Countries and regions are the table's job."""
    found: list[str] = []
    for restriction in facts.restrictions:
        if restriction.kind != "location":
            continue
        for place in restriction.places:
            readable = resolve_places([place])
            if not readable.unknown or readable.ambiguous or readable.worldwide:
                continue
            if re.search(r"\b(not|except|excluding|excepto|sin|outside|fuera)\b", fold(place)):
                continue
            if place not in found:
                found.append(place)
    return found


def _is_explicit_location(facts: JobFacts, place: str) -> bool:
    """An explicit restriction names the place: its quote was verified, so the place is in the
    posting. An inferred one can only make the job doubtful, as a place to live."""
    return any(
        r.kind == "location" and r.evidence_kind == "explicit" and place in r.places
        for r in facts.restrictions
    )


def _split_offices(office_text: str) -> list[str]:
    return [part.strip() for part in office_text.split(";") if part.strip()]


async def _office(
    session: AsyncSession, written: str, declared: bool, verified: bool, country_hint: str = ""
) -> JobOffice:
    """`country_hint`: where to look first ("Santiago" in a job declared in Chile); only a
    guess, so a name not found there is looked up anywhere."""
    text = _commas(written)
    resolution = await resolve_place(session, text, country_hint)
    if resolution.place is None and not resolution.choices and country_hint:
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
