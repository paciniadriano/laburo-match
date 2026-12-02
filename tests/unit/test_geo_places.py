"""Distance and containment, on coordinates and codes copied from the real snapshot."""

import pytest

from src.app.geo.places import contains, distance_km
from src.models.place import Place


def _place(name: str, code: str, country: str, admins: str, lat: float, lon: float) -> Place:
    admin1, admin2, admin3 = (admins.split("/") + ["", "", ""])[:3]
    return Place(
        geonameid=hash(name + code) % 10_000_000,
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
QUILMES = _place("Quilmes", "PPLA2", "AR", "01/06658", -34.72031, -58.25435)
PARTIDO_QUILMES = _place("Partido de Quilmes", "ADM2", "AR", "01/06658", -34.75, -58.25)
BERNAL = _place("Bernal", "PPL", "AR", "01/06658", -34.70991, -58.28030)
AVELLANEDA = _place("Avellaneda", "PPLA2", "AR", "01/06035", -34.66018, -58.36744)
PROVINCIA_BA = _place("Buenos Aires", "ADM1", "AR", "01", -36.0, -60.0)
PALERMO = _place("Palermo", "PPLX", "AR", "07/02014", -34.58813, -58.43000)
LAS_CONDES_COMUNA = _place("Las Condes", "ADM3", "CL", "12/131/13114", -33.42068, -70.50189)
LAS_CONDES = _place("Las Condes", "PPLX", "CL", "12/131/13114", -33.41636, -70.56413)
LO_BARNECHEA_SIDE = _place("Las Condes", "PPLX", "CL", "12/131/13115", -33.36671, -70.49689)


def test_distance_is_the_straight_line_in_kilometres():
    assert distance_km(QUILMES, BUENOS_AIRES) == pytest.approx(16.5, abs=0.5)
    assert distance_km(QUILMES, QUILMES) == 0
    assert distance_km(QUILMES, BUENOS_AIRES) == distance_km(BUENOS_AIRES, QUILMES)


def test_an_area_contains_the_places_that_share_its_codes():
    assert contains(PARTIDO_QUILMES, BERNAL)
    assert contains(PARTIDO_QUILMES, QUILMES)
    assert contains(PARTIDO_QUILMES, PARTIDO_QUILMES)
    assert not contains(PARTIDO_QUILMES, AVELLANEDA)


def test_a_province_contains_its_partidos_but_not_the_city_of_buenos_aires():
    assert contains(PROVINCIA_BA, BERNAL)
    assert contains(PROVINCIA_BA, AVELLANEDA)
    assert not contains(PROVINCIA_BA, BUENOS_AIRES)  # CABA is its own first-level area (07)


def test_a_comuna_contains_only_the_neighbourhood_with_its_own_code():
    assert contains(LAS_CONDES_COMUNA, LAS_CONDES)
    # GeoNames' second "Las Condes" point carries Lo Barnechea's comuna code.
    assert not contains(LAS_CONDES_COMUNA, LO_BARNECHEA_SIDE)


def test_a_place_that_is_not_an_area_contains_nothing():
    # Being "inside Palermo" needs a boundary; a neighbourhood is only a point in GeoNames.
    assert not contains(PALERMO, PALERMO.model_copy(update={"geonameid": 1}))
    assert not contains(QUILMES, BERNAL)


def test_codes_never_match_across_countries():
    chilean = PARTIDO_QUILMES.model_copy(update={"country_code": "CL"})

    assert not contains(chilean, BERNAL)
