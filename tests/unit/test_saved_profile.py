"""What `build_profile` shows of the saved profile: office areas as lines, not coordinates."""

from src.models.build_profile import SavedConstraints
from src.models.place import Place
from src.models.profile import Constraints, OfficeArea

QUILMES = Place(
    geonameid=3429652,
    name="Quilmes",
    feature_code="PPLA2",
    country_code="AR",
    admin1="01",
    admin2="06658",
    admin3="",
    lat=-34.72,
    lon=-58.25,
    population=262379,
)


def test_office_areas_are_shown_as_the_lines_a_person_reads():
    area = OfficeArea(label="Quilmes, Buenos Aires, AR", place=QUILMES, radius_km=30)

    saved = SavedConstraints.of(Constraints(country="AR", office_areas=[area]))

    assert saved.office_areas == ["Quilmes, Buenos Aires, AR and up to 30 km around"]
    assert "-34.72" not in saved.model_dump_json()
    assert saved.country == "AR"


def test_never_asked_stays_different_from_none():
    assert SavedConstraints.of(Constraints()).office_areas is None
    assert SavedConstraints.of(Constraints(office_areas=[])).office_areas == []
