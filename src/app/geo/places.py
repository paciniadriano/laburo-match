"""Find places by name, measure distances and decide containment, all in code.

Which candidate a name means (a posting's office, a person's area) is decided by the callers,
which know the context; these are the pieces they share.
"""

import math

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.geo.load import without_area_word
from src.app.geo.snapshot import COUNTRIES
from src.core.text import fold
from src.db.models import GeoPlace
from src.models.place import Place

EARTH_RADIUS_KM = 6371.0088  # mean radius (IUGG)
MAX_CANDIDATES = 50  # "Miguel Hidalgo" names over 100 places in Mexico; the biggest come first
KM_PER_DEGREE = 111.32  # of latitude; a degree of longitude is this times cos(latitude)
NOTABLE_TOWN = 10_000  # towns this big are worth naming in "what a radius covers"


async def find_places(session: AsyncSession, name: str, country_code: str = "") -> list[Place]:
    """Places called `name` (any of their names, compared folded), most populous first."""
    folded = fold(name)
    if not folded:
        return []
    query = select(GeoPlace).where(
        GeoPlace.names.contains([folded]), GeoPlace.feature_code.not_in(COUNTRIES)
    )
    if country_code:
        query = query.where(GeoPlace.country_code == country_code.upper())
    query = query.order_by(GeoPlace.population.desc(), GeoPlace.geonameid).limit(MAX_CANDIDATES)
    rows = (await session.scalars(query)).all()
    return [_place(row) for row in rows]


async def find_country(session: AsyncSession, name: str) -> str:
    """The ISO code of the country whose name, in any language GeoNames knows, is exactly
    `name` ("Japan", "Japón", "Japão"); "" when none is, or when it is not one country.

    A name that is also a province or state of another country ("Georgia": a country, and a US
    state) says nothing for sure, so it gives "": a guess here could place a job in the wrong
    country. The hand-made table in `config/data/locations.py` is asked first by the callers;
    this covers the countries it does not list.
    """
    folded = fold(name)
    if not folded:
        return ""
    rows = (
        await session.execute(
            select(GeoPlace.country_code, GeoPlace.feature_code).where(
                GeoPlace.names.contains([folded]),
                GeoPlace.feature_code.in_((*COUNTRIES, "ADM1")),
            )
        )
    ).all()
    countries = {code for code, feature in rows if feature in COUNTRIES}
    if len(countries) != 1:
        return ""
    country = next(iter(countries))
    provinces_elsewhere = {code for code, feature in rows if feature == "ADM1"} - {country}
    return "" if provinces_elsewhere else country


async def describe_place(session: AsyncSession, place: Place) -> str:
    """How a person recognises a place: "Quilmes, Buenos Aires, AR". The first-level area
    (province, state, región) tells homonyms apart; it is left out when the snapshot lacks it
    or the place is that area itself."""
    region = None
    if place.feature_code != "ADM1" and place.admin1:
        region = await session.scalar(
            select(GeoPlace.name)
            .where(
                GeoPlace.feature_code == "ADM1",
                GeoPlace.country_code == place.country_code,
                GeoPlace.admin1 == place.admin1,
            )
            .limit(1)
        )
    return ", ".join(part for part in (place.name, region, place.country_code) if part)


async def places_within(session: AsyncSession, centre: Place, radius_km: float) -> list[Place]:
    """The places a person recognises within `radius_km` of `centre`, in its country, most
    populous first, one per name: partidos, comunas and barrios (areas below the first level),
    neighbourhoods and towns of `NOTABLE_TOWN` people or more. What a radius covers, said with
    names, so the centre itself, provinces and areas named by letters ("Municipio G") are left
    out.

    A box on latitude and longitude narrows the rows in SQL; the exact distance decides.
    """
    lat_span = radius_km / KM_PER_DEGREE
    lon_span = radius_km / (KM_PER_DEGREE * max(math.cos(math.radians(centre.lat)), 0.01))
    rows = await session.scalars(
        select(GeoPlace)
        .where(
            GeoPlace.country_code == centre.country_code,
            GeoPlace.lat.between(centre.lat - lat_span, centre.lat + lat_span),
            GeoPlace.lon.between(centre.lon - lon_span, centre.lon + lon_span),
            or_(
                GeoPlace.feature_code.in_(("ADM2", "ADM3", "PPLX")),
                GeoPlace.population >= NOTABLE_TOWN,
            ),
            GeoPlace.feature_code.not_in((*COUNTRIES, "ADM1")),
        )
        .order_by(GeoPlace.population.desc(), GeoPlace.geonameid)
    )
    centre_key = without_area_word(fold(centre.name))
    within: dict[str, Place] = {}
    for place in map(_place, rows):
        key = without_area_word(fold(place.name))
        if key in within or key == centre_key or _named_by_letters(key):
            continue  # Partido de Quilmes and Quilmes are one name
        if distance_km(centre, place) <= radius_km:
            within[key] = place
    return list(within.values())


def _named_by_letters(key: str) -> bool:
    """Montevideo's municipios are named by letters ("municipio g", "municipio ch"): nothing a
    person knows."""
    return len(key.split()[-1]) <= 2


def _place(row: GeoPlace) -> Place:
    return Place(
        geonameid=row.geonameid,
        name=row.name,
        feature_code=row.feature_code,
        country_code=row.country_code,
        admin1=row.admin1,
        admin2=row.admin2,
        admin3=row.admin3,
        lat=row.lat,
        lon=row.lon,
        population=row.population,
    )


def distance_km(a: Place, b: Place) -> float:
    """Straight-line distance over the Earth's surface (haversine), not a route."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a.lat, a.lon, b.lat, b.lon))
    half_chord = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(half_chord))


def contains(area: Place, place: Place) -> bool:
    """Whether `place` lies inside the administrative `area`, by its codes.

    GeoNames' admin codes nest like a path: Partido de Quilmes is AR/01/06658, and Bernal,
    inside it, carries the same codes. An area contains itself. A place that is not an area
    contains nothing: being "inside Palermo" needs a boundary GeoNames does not have.
    """
    if not area.is_area or area.country_code != place.country_code:
        return False
    depth = {"ADM1": 1, "ADM2": 2, "ADM3": 3}[area.feature_code]
    area_path = (area.admin1, area.admin2, area.admin3)[:depth]
    place_path = (place.admin1, place.admin2, place.admin3)[:depth]
    return all(area_path) and area_path == place_path
