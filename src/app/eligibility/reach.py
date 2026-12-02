"""Can the person get to a job's office? Pure code over places already resolved.

One office against one of the person's office areas gives reachable, unreachable or unknown:

- An office in another country is unreachable: a border is not crossed every day.
- An office the posting never names (unverified) or the snapshot cannot place is unknown.
- An office that is a whole region or province is reachable only inside one of the person's
  administrative areas; otherwise unknown, since it says nothing about distance.
- Around a place with a radius: a precise office (neighbourhood, comuna) is reachable within
  the radius and unreachable beyond it. A city's office can be anywhere in the city, so it is
  reachable within the radius (approximately), unreachable only beyond the radius plus
  `CITY_SLACK_KM`, and unknown in between.
- A place accepted whole (radius 0): an administrative area (CABA, a partido, a comuna)
  reaches what lies inside it; a neighbourhood point reaches itself. A precise office
  elsewhere is unreachable; a city office near the area may be inside it, so it is unknown
  ("which neighbourhood?").

Several offices and several areas: reachable when any pair is, unreachable only when every
pair is, unknown otherwise. So a guess never discards a job, and one good office is enough.
"""

from dataclasses import dataclass
from typing import Literal

from src.app.eligibility.job_places import CITY_SLACK_KM, JobOffice
from src.app.geo.load import without_area_word
from src.app.geo.places import contains, distance_km
from src.app.geo.resolve import TWIN_KM
from src.core.text import fold
from src.models.place import Place
from src.models.profile import OfficeArea

Reach = Literal["reachable", "unreachable", "unknown"]


@dataclass(frozen=True)
class OfficeReach:
    reach: Reach
    office: JobOffice | None = None  # the office the answer is about
    area: OfficeArea | None = None  # the person's area it was measured against
    distance_km: float | None = None  # straight line, when a distance decided it
    approximate: bool = False  # measured to a city's centre, not to the office
    why: str = ""  # for unknown: what is missing, in a sentence

    def describe(self) -> str:
        """For the card: "~12 km from Quilmes, Buenos Aires, AR", "inside Palermo, …"."""
        if self.area is None or self.office is None:
            return ""
        if self.distance_km is None:
            return f"inside {self.area.label}"
        sign = "~" if self.approximate else ""
        return f"{sign}{round(self.distance_km)} km from {self.area.label}"


def office_reach(offices: list[JobOffice], areas: list[OfficeArea] | None) -> OfficeReach:
    """Whether any office of the job is within any of the person's office areas."""
    if not areas:
        return OfficeReach("unknown", why="your office areas are not set")
    if not offices:
        return OfficeReach("unknown", why="the posting does not say where the office is")
    pairs = [_pair(office, area) for office in offices for area in areas]
    reachable = [pair for pair in pairs if pair.reach == "reachable"]
    if reachable:
        return min(reachable, key=lambda pair: pair.distance_km or 0.0)
    unknown = [pair for pair in pairs if pair.reach == "unknown"]
    if unknown:
        return unknown[0]
    return min(pairs, key=lambda pair: pair.distance_km if pair.distance_km is not None else 1e9)


def _pair(office: JobOffice, area: OfficeArea) -> OfficeReach:
    home = area.place
    if office.country and office.country != home.country_code:
        return OfficeReach("unreachable", office, area)
    if not office.verified:
        return OfficeReach(
            "unknown", office, area, why=f"the posting does not name {office.written}"
        )
    place = office.place
    if place is None or not office.country:
        return OfficeReach("unknown", office, area, why=f"{office.written} is not in the map")
    if office.precision == "area":
        if home.is_area and contains(home, place):
            return OfficeReach("reachable", office, area)
        return OfficeReach("unknown", office, area, why=f"{office.written} is a whole region")
    if area.radius_km > 0:
        return _around(office, area, place)
    return _inside(office, area, place)


def _around(office: JobOffice, area: OfficeArea, place: Place) -> OfficeReach:
    distance = distance_km(area.place, place)
    city = office.precision == "city"
    if distance <= area.radius_km:
        return OfficeReach("reachable", office, area, distance, approximate=city)
    if not city or distance > area.radius_km + CITY_SLACK_KM:
        return OfficeReach("unreachable", office, area, distance, approximate=city)
    return OfficeReach(
        "unknown",
        office,
        area,
        distance,
        approximate=True,
        why=f"the office is somewhere in {office.written}, about {round(distance)} km away",
    )


def _inside(office: JobOffice, area: OfficeArea, place: Place) -> OfficeReach:
    home = area.place
    if (home.is_area and contains(home, place)) or _same_place(home, place):
        return OfficeReach("reachable", office, area)
    distance = distance_km(home, place)
    if office.precision == "city" and distance <= CITY_SLACK_KM:
        return OfficeReach(
            "unknown",
            office,
            area,
            why=f"the posting says {office.written}, not which part of it",
        )
    return OfficeReach(
        "unreachable", office, area, distance, approximate=office.precision == "city"
    )


def _same_place(a: Place, b: Place) -> bool:
    """One place listed twice: Palermo as a point and as a CABA barrio area."""
    same_name = without_area_word(fold(a.name)) == without_area_word(fold(b.name))
    return a.geonameid == b.geonameid or (same_name and distance_km(a, b) <= TWIN_KM)
