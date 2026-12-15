"""Turn a place as a person writes it ("Palermo, Buenos Aires", "Partido de Lanús") into one
place of the snapshot, or into the choices they must pick from.

Used where a person names the areas they accept, and confirms the result: a wrong guess here
would decide every hybrid job they see, so anything unclear becomes a question. The rules, in
order:

1. A name that is a country ("Japan", "Mexico") is not a place: there is no point to measure
   from, and GeoNames has villages called Japan in Indonesia. Text after a comma is a hint: a
   country ("Argentina", "Japón") narrows the search, anything else keeps only candidates
   inside or near a place of that name ("Palermo, Buenos Aires" is not the Palermo in
   Corrientes). A hint the snapshot does not know is ignored. A name the snapshot lacks falls
   back to its hint, marked approximate ("Florida, Vicente López" before the snapshot kept the
   suburbs of big cities, which GeoNames records with no population). Before that, a name not
   found as written is tried the two ways postings word a known place: without a lead ("barrio de
   Barracas", "zona de Núñez") and with a last word glued on as its hint ("Nuñez CABA").
2. Candidates within `TWIN_KM` of each other are one place: GeoNames lists many places twice
   (Núñez as a neighbourhood point and as a CABA barrio area; Quilmes and Partido de Quilmes).
3. The centre of a radius is a town or neighbourhood whenever one matches, an area only when
   none does, and never a province: an area's centre can sit in open country (the province of
   Buenos Aires is centred 280 km from the city).
4. A name means a town or neighbourhood unless it says it is an area ("Partido de…"). An area
   with no town of its name counts only when it is bigger than every such town: "Departamento
   de Belgrano" (Santa Fe, 41k) must not turn the barrio Belgrano (139k) into a question, while
   Partido de Almirante Brown must beat a CABA point of the same name with no population.
5. A town and an area are never told apart by population, because an area adds up its towns
   ("Mendoza": the city or the province?); that is a question. Among places of one kind, one
   with `DOMINANCE` times the population of the next is the answer (Monterrey's city against
   hamlets of a few hundred people); otherwise the person chooses. A town GeoNames records
   with no population is of unknown size, not small (it gives population 0 to suburbs such as
   Victoria in San Fernando, 30k people, which loses to Victoria in Entre Ríos, 25k): the
   answer still comes back, with those homonyms beside it, and the caller decides whether that
   is a question.

What comes back for a resolved name depends on what it is for. Around a point with a radius, a
town or neighbourhood point when the place has one. For "only this place" (radius 0), the area
of the same place when GeoNames has one, because an area contains everything inside it: CABA
contains every barrio, Partido de Quilmes contains its towns.
"""

import re
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.geo.places import contains, distance_km, find_country, find_places
from src.config.data.countries import ISO_COUNTRY_CODES
from src.config.data.locations import AREA_WORDS
from src.core.places import resolve_places
from src.core.text import fold
from src.models.place import Place

TWIN_KM = 10.0  # Las Condes' three entries lie within 8 km; distinct homonyms are far apart
HINT_KM = 30.0  # "Las Condes, Santiago": a hint names the city around the place
DOMINANCE = 10  # Monterrey 1.1M vs 1,086; San Martín 82k vs 30k stays a question
MAX_CHOICES = 5

_AREA_WORDS = frozenset(fold(word) for word in AREA_WORDS)
# Words postings put before a place name; never stripped from a name found as written, since
# GeoNames has places such as Barrio Norte.
_LEAD = re.compile(r"^\s*(barrio|zona)\s+de\s+", re.IGNORECASE)


@dataclass(frozen=True)
class Resolution:
    """`place` when the text names one place; else `choices` (empty when nothing matched).
    `approximate`: the name itself was not found and its hint stands in for it.
    `unsized_homonyms`: towns of the same name with no population in GeoNames, in another
    province, state or región, that `place` won against only by population: a person may mean
    one of them, and the label of each ("Victoria, Buenos Aires, AR") tells them apart."""

    place: Place | None
    choices: list[Place]
    approximate: bool = False
    unsized_homonyms: list[Place] = field(default_factory=list)


async def resolve_place(
    session: AsyncSession, text: str, country_code: str = "", as_area: bool = False
) -> Resolution:
    """Resolve what a person wrote. `as_area`: the place is accepted whole ("only Palermo"),
    not as the centre of a radius."""
    name, hints = _split(text)
    country, hints = await _country_hint(session, hints, country_code)
    if await country_of(session, name, within=country):
        return Resolution(place=None, choices=[])  # a country is not a place to measure from
    candidates = await find_places(session, name, country)
    if not candidates:
        name, hints, candidates = await _reworded(session, name, hints, country)
    if not candidates and hints:
        fallback = await resolve_place(session, ", ".join(hints), country, as_area)
        return Resolution(fallback.place, fallback.choices, approximate=True)
    for hint in hints:
        candidates = await _near_hint(session, candidates, hint, country)

    groups = _usable(_group_twins(candidates), name, as_area)
    if not groups:
        return Resolution(place=None, choices=[])
    if len(groups) == 1 or _leads(groups[0], groups[1], groups):
        place = _pick(groups[0], as_area)
        return Resolution(place, choices=[], unsized_homonyms=_unsized(groups[1:], place))
    return Resolution(place=None, choices=[_pick(group, as_area) for group in groups[:MAX_CHOICES]])


async def _reworded(
    session: AsyncSession, name: str, hints: list[str], country: str
) -> tuple[str, list[str], list[Place]]:
    """The name as postings word a known place, when it was not found as written: without a
    lead ("barrio de Barracas"), then, with no hint yet, its last word as the hint ("Nuñez
    CABA") when that word is itself a known place or country: an unknown one narrows nothing,
    and "metro Manquehue" became a town called Metro in Indonesia. Unchanged, with no
    candidates, when neither applies."""
    plain = _LEAD.sub("", name)
    if plain != name and (found := await find_places(session, plain, country)):
        return plain, hints, found
    words = plain.split()
    if len(words) > 1 and not hints and await _known(session, words[-1], country):
        head = " ".join(words[:-1])
        if found := await find_places(session, head, country):
            return head, [words[-1]], found
    return name, hints, []


async def _known(session: AsyncSession, name: str, country: str) -> bool:
    return bool(await country_of(session, name) or await find_places(session, name, country))


def _split(text: str) -> tuple[str, list[str]]:
    parts = [part.strip() for part in text.split(",") if part.strip()]
    return (parts[0], parts[1:]) if parts else ("", [])


async def _country_hint(
    session: AsyncSession, hints: list[str], country_code: str
) -> tuple[str, list[str]]:
    """A hint that is a country ("Argentina", "AR", "Japón") sets the country; the profile's
    otherwise."""
    country = country_code.upper()
    rest: list[str] = []
    for hint in hints:
        found = await country_of(session, hint)
        if found:
            country = found
        else:
            rest.append(hint)
    return country, rest


async def country_of(session: AsyncSession, text: str, within: str = "") -> str:
    """The country `text` names, whole: an ISO code, a country of the hand-made table (which
    also knows regions and traps such as "New Mexico"), else a country GeoNames names that way
    in any language ("Japan", "Japón"). "" when it is not exactly one country.

    `within`: the country being looked in (the person's, or the job's). Inside it, a place of
    that name beats a far country: Monserrat is a barrio of Buenos Aires before it is the
    Caribbean territory, Costa Rica a city of Sinaloa for someone in Mexico. The name of the
    country being looked in stays that country (Colombia has a town called Colombia), and with
    no country to look in, a country's name is the country (Japan is also a village in
    Indonesia). Measured on 2026-12-02: 994 places of the market countries carry another
    country's name, 169 of them a name of the table."""
    found = await _country_named_whole(session, text)
    if found and within and found != within and await find_places(session, text, within):
        return ""
    return found


async def _country_named_whole(session: AsyncSession, text: str) -> str:
    if text.strip().upper() in ISO_COUNTRY_CODES:
        return text.strip().upper()
    resolved = resolve_places([text])
    if resolved.countries or not resolved.unknown:
        if len(resolved.countries) == 1 and not resolved.unknown:
            return next(iter(resolved.countries))
        return ""
    return await find_country(session, text)


async def _near_hint(
    session: AsyncSession, candidates: list[Place], hint: str, country: str
) -> list[Place]:
    """The candidates inside, or within `HINT_KM` of, a place called `hint`."""
    hinted = await find_places(session, hint, country)
    if not hinted:
        return candidates  # a hint the snapshot does not know cannot narrow anything
    return [
        candidate
        for candidate in candidates
        if any(
            contains(place, candidate) or distance_km(place, candidate) <= HINT_KM
            for place in hinted
        )
    ]


def _group_twins(candidates: list[Place]) -> list[list[Place]]:
    """Candidates within `TWIN_KM` of a group's first (most populous) member join that group.
    Groups come most populous first, like the candidates."""
    groups: list[list[Place]] = []
    for candidate in candidates:
        for group in groups:
            if distance_km(group[0], candidate) <= TWIN_KM:
                group.append(candidate)
                break
        else:
            groups.append([candidate])
    return groups


def _points(group: list[Place]) -> list[Place]:
    return [place for place in group if not place.is_area]


def _usable(groups: list[list[Place]], name: str, as_area: bool) -> list[list[Place]]:
    """Rules 3 and 4: drop the groups the text cannot mean."""
    if not as_area:
        towns = [group for group in groups if _points(group)]
        return towns or [group for group in groups if not _only_provinces(group)]
    if _names_an_area(name):
        return [group for group in groups if len(_points(group)) < len(group)]
    biggest_town = max((_population(group) for group in groups if _points(group)), default=-1)
    return [group for group in groups if _points(group) or _population(group) > biggest_town]


def _only_provinces(group: list[Place]) -> bool:
    return all(place.feature_code == "ADM1" for place in group)


def _names_an_area(name: str) -> bool:
    return bool(_AREA_WORDS & set(fold(name).split()))


def _population(group: list[Place]) -> int:
    return max(place.population for place in group)


def _leads(first: list[Place], second: list[Place], groups: list[list[Place]]) -> bool:
    """Rule 5: a clear lead, and only among places of one kind (towns, or areas alone)."""
    if len({bool(_points(group)) for group in groups}) > 1:
        return False
    top = _population(first)
    return top > 0 and top >= DOMINANCE * _population(second)


def _unsized(losers: list[list[Place]], winner: Place) -> list[Place]:
    """The towns of unknown size the winner beat, in another first-level area (in the same
    one the label could not tell them apart, so a question would come back unanswerable)."""
    return [
        town
        for group in losers
        for town in _points(group)[:1]
        if _population(group) == 0
        and town.feature_code != "PPLX"  # barrios named after a far city are not towns
        and (town.country_code, town.admin1) != (winner.country_code, winner.admin1)
    ][: MAX_CHOICES - 1]


def _pick(group: list[Place], as_area: bool) -> Place:
    """The member that serves the purpose: the area for "only this place", a point for a radius.
    Members come most populous first.

    For "only this place", the biggest area of the same place: CABA for Buenos Aires, Partido de
    Quilmes, the barrio for a neighbourhood. For Santiago that is the whole Región
    Metropolitana, generous (it has rural provinces) but never too strict: the comuna of the
    centre alone would reject every office in Las Condes. A radius is the precise alternative.
    """
    areas = [place for place in group if place.is_area]
    points = _points(group)
    if as_area:
        return areas[0] if areas else group[0]
    return points[0] if points else group[0]
