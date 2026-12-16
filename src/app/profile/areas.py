"""Office areas: the places a person names become confirmed places, or questions.

The parser returns areas as text; this module resolves each one against GeoNames
(`app/geo/resolve.py`) and says, in words, what each area covers, so the person confirms places,
not strings. A preview stores every resolved area by its label, which resolves back to the
same place, and applying a preview resolves those labels again: coordinates never travel
through the model or the stored diff.
"""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.geo.places import describe_place, places_within
from src.app.geo.resolve import resolve_place
from src.models.place import Place
from src.models.profile import OfficeArea
from src.models.profile_update import AreaRequest

MAX_NAMED = 8  # places named per radius in the preview; the rest are counted


@dataclass(frozen=True)
class AreaCheck:
    areas: list[OfficeArea]  # resolved, in the order the person named them
    requests: list[AreaRequest]  # the same areas as labels: what a preview stores
    not_applied: list[str]  # names that are unclear or unknown, with what to say instead
    notes: list[str]  # what was adjusted: a stand-in for a missing place, a radius for a city


async def resolve_office_areas(
    session: AsyncSession, requests: list[AreaRequest], country: str, default_radius_km: int
) -> AreaCheck:
    areas: list[OfficeArea] = []
    not_applied: list[str] = []
    notes: list[str] = []
    for request in requests:
        resolution = await resolve_place(
            session, request.place, country, as_area=request.radius_km == 0
        )
        place = resolution.place
        if place is None or resolution.unsized_homonyms:
            # A town GeoNames gives no population may be the one meant ("Victoria": Entre
            # Ríos, or the suburb in San Fernando?): the person says which, never a guess.
            choices = [place, *resolution.unsized_homonyms] if place else resolution.choices
            not_applied.append(await _question(session, request.place, choices))
            continue
        label = await describe_place(session, place)
        radius = default_radius_km if request.radius_km is None else request.radius_km
        if resolution.approximate:
            notes.append(f'"{request.place}" is not in the map; using {label} instead.')
        if (
            request.radius_km is None
        ):  # no distance said: the default is said, with how to change it
            notes.append(
                f"{label}: up to {radius} km, the default distance. Say another (for example "
                "'up to 20 km') to change it."
            )
        if radius == 0 and _is_town(place):
            radius = default_radius_km
            notes.append(
                f"{label} has no boundary in the map: using {radius} km around its centre. "
                "Say another distance if you prefer."
            )
        areas.append(OfficeArea(label=label, place=place, radius_km=radius))
    requests_out = [AreaRequest(place=area.label, radius_km=area.radius_km) for area in areas]
    return AreaCheck(areas, requests_out, not_applied, notes)


def _is_town(place: Place) -> bool:
    """A city or town as a point: "only" it needs a boundary GeoNames does not have. A
    neighbourhood point is matched as itself, and an area contains what lies inside."""
    return not place.is_area and place.feature_code != "PPLX"


async def _question(session: AsyncSession, written: str, choices: list[Place]) -> str:
    if not choices:
        return f'"{written}": not in the map. Name the nearest town, or its partido or comuna.'
    options = "; ".join([await describe_place(session, place) for place in choices])
    return (
        f'"{written}": several places have this name: {options}. '
        "Say which one, with its province or city."
    )


async def coverage_lines(session: AsyncSession, areas: list[OfficeArea]) -> list[str]:
    """What each area covers, said with names, so a radius means something before it is saved."""
    lines: list[str] = []
    for area in areas:
        if area.radius_km == 0:
            lines.append(f"{area.describe()}: offices inside it.")
            continue
        within = await places_within(session, area.place, area.radius_km)
        named = ", ".join(place.name for place in within[:MAX_NAMED])
        rest = len(within) - MAX_NAMED
        more = f", and {rest} more" if rest > 0 else ""
        lines.append(f"{area.describe()}: {named or 'no other place nearby'}{more}.")
    return lines
