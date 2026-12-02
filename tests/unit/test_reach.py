"""Can the person get to the office? On coordinates and codes copied from the real snapshot."""

import pytest

from src.app.eligibility.job_places import JobOffice, Precision
from src.app.eligibility.reach import office_reach
from src.models.place import Place
from src.models.profile import OfficeArea


def _place(name: str, code: str, country: str, admins: str, lat: float, lon: float) -> Place:
    admin1, admin2, admin3 = (admins.split("/") + ["", "", ""])[:3]
    return Place(
        geonameid=abs(hash((name, code, lat))) % 10_000_000,
        name=name,
        feature_code=code,
        country_code=country,
        admin1=admin1,
        admin2=admin2,
        admin3=admin3,
        lat=lat,
        lon=lon,
        population=0,
    )


BUENOS_AIRES = _place("Buenos Aires", "PPLC", "AR", "07", -34.61315, -58.37723)
CABA = _place("Ciudad Autónoma de Buenos Aires", "ADM1", "AR", "07", -34.6, -58.45)
PALERMO = _place("Palermo", "PPLX", "AR", "07/02014", -34.58856, -58.43053)
PALERMO_BARRIO = _place("Palermo", "ADM3", "AR", "07/02014/11524936", -34.57435, -58.42184)
BELGRANO = _place("Belgrano", "PPLX", "AR", "07/02013", -34.5627, -58.45829)
LA_PLATA = _place("La Plata", "PPLA", "AR", "01/06441", -34.92145, -57.95453)
COLONIA = _place("Colonia del Sacramento", "PPLA", "UY", "04", -34.4626, -57.8398)
SANTIAGO = _place("Santiago", "PPLC", "CL", "12/131/13101", -33.45694, -70.64827)
LAS_CONDES = _place("Las Condes", "PPLX", "CL", "12/131/13114", -33.41636, -70.56413)
PUENTE_ALTO = _place("Puente Alto", "PPLA2", "CL", "12/132/13201", -33.61169, -70.57577)
VALPARAISO = _place("Valparaíso", "PPLA", "CL", "05/051/05101", -33.03932, -71.62725)
BIOBIO = _place("Provincia de Biobío", "ADM2", "CL", "08/083", -37.5, -72.3)

PRECISION: dict[str, Precision] = {"PPLX": "precise", "ADM3": "precise", "ADM2": "area"}


def _office(place: Place | None, written: str = "", verified: bool = True) -> JobOffice:
    precision = PRECISION.get(place.feature_code, "city") if place else "area"
    country = place.country_code if place else ""
    return JobOffice(
        written or (place.name if place else "?"), place, precision, country, True, verified
    )


def _area(place: Place, radius_km: int) -> OfficeArea:
    return OfficeArea(label=f"{place.name}, {place.country_code}", place=place, radius_km=radius_km)


def test_without_areas_or_offices_nothing_can_be_said():
    assert office_reach([_office(LAS_CONDES)], None).reach == "unknown"
    assert office_reach([], [_area(SANTIAGO, 15)]).why.startswith("the posting does not say")


def test_an_office_in_another_country_is_unreachable_however_close():
    # Colonia is ~50 km from Buenos Aires, across the river: a border is not crossed every day.
    assert office_reach([_office(COLONIA)], [_area(BUENOS_AIRES, 60)]).reach == "unreachable"


def test_a_precise_office_is_reachable_within_the_radius_and_unreachable_beyond_it():
    near = office_reach([_office(LAS_CONDES)], [_area(SANTIAGO, 15)])
    far = office_reach([_office(LAS_CONDES)], [_area(PUENTE_ALTO, 10)])

    assert (near.reach, near.approximate) == ("reachable", False)
    assert near.describe() == "9 km from Santiago, CL"
    assert far.reach == "unreachable" and far.distance_km == pytest.approx(22, abs=1)


@pytest.mark.parametrize(
    ("radius", "expected"),
    [(20, "reachable"), (15, "unknown"), (1, "unreachable")],
)
def test_a_city_office_has_slack_because_it_can_be_anywhere_in_the_city(radius: int, expected: str):
    # The centre of Santiago is ~17 km from Puente Alto; the office may be closer or farther.
    result = office_reach([_office(SANTIAGO)], [_area(PUENTE_ALTO, radius)])

    assert result.reach == expected
    assert result.approximate


def test_a_place_accepted_whole_reaches_what_lies_inside_it():
    assert office_reach([_office(PALERMO)], [_area(CABA, 0)]).reach == "reachable"
    assert office_reach([_office(BUENOS_AIRES)], [_area(CABA, 0)]).describe() == (
        "inside Ciudad Autónoma de Buenos Aires, AR"
    )
    # The same barrio listed twice in GeoNames: a point and an area.
    assert office_reach([_office(PALERMO)], [_area(PALERMO_BARRIO, 0)]).reach == "reachable"


def test_outside_a_place_accepted_whole_is_unreachable_unless_it_is_a_city_around_it():
    only_palermo = [_area(PALERMO_BARRIO, 0)]

    assert office_reach([_office(BELGRANO)], only_palermo).reach == "unreachable"
    assert office_reach([_office(LA_PLATA)], [_area(CABA, 0)]).reach == "unreachable"
    # "Buenos Aires" may well be in Palermo: the posting does not say which part.
    unclear = office_reach([_office(BUENOS_AIRES)], only_palermo)
    assert unclear.reach == "unknown" and "not which part" in unclear.why


def test_an_office_the_posting_never_names_or_the_map_lacks_is_unknown():
    unverified = office_reach([_office(LAS_CONDES, verified=False)], [_area(SANTIAGO, 15)])
    unplaced = office_reach([_office(None, "Atlantis")], [_area(SANTIAGO, 15)])

    assert unverified.reach == "unknown" and "does not name" in unverified.why
    assert unplaced.reach == "unknown"


def test_a_region_as_office_says_nothing_about_distance():
    result = office_reach([_office(BIOBIO)], [_area(SANTIAGO, 30)])

    assert result.reach == "unknown" and "whole region" in result.why


def test_one_reachable_office_is_enough_and_unreachable_needs_every_one():
    areas = [_area(SANTIAGO, 15)]

    assert office_reach([_office(VALPARAISO), _office(LAS_CONDES)], areas).reach == "reachable"
    assert office_reach([_office(VALPARAISO), _office(None, "Atlantis")], areas).reach == (
        "unknown"
    )
    far = office_reach([_office(VALPARAISO)], [_area(SANTIAGO, 15), _area(PUENTE_ALTO, 10)])
    assert far.reach == "unreachable"
    assert far.area is not None and far.area.place is SANTIAGO  # the nearest is reported
