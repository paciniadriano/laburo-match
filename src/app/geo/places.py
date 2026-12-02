"""Find places by name, measure distances and decide containment, all in code.

Which candidate a name means (a posting's office, a person's area) is decided by the callers,
which know the context; these are the pieces they share.
"""

import math

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.text import fold
from src.db.models import GeoPlace
from src.models.place import Place

EARTH_RADIUS_KM = 6371.0088  # mean radius (IUGG)
MAX_CANDIDATES = 50  # "Miguel Hidalgo" names over 100 places in Mexico; the biggest come first


async def find_places(session: AsyncSession, name: str, country_code: str = "") -> list[Place]:
    """Places called `name` (any of their names, compared folded), most populous first."""
    folded = fold(name)
    if not folded:
        return []
    query = select(GeoPlace).where(GeoPlace.names.contains([folded]))
    if country_code:
        query = query.where(GeoPlace.country_code == country_code.upper())
    query = query.order_by(GeoPlace.population.desc(), GeoPlace.geonameid).limit(MAX_CANDIDATES)
    rows = (await session.scalars(query)).all()
    return [_place(row) for row in rows]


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
