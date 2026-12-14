"""The snapshot rule and file format: what is kept from GeoNames' dump, and that it is stable."""

from pathlib import Path

from src.app.geo.load import names_of
from src.app.geo.snapshot import (
    Metros,
    PlaceRow,
    filter_dump,
    keeps,
    metro_radius_km,
    metros_in,
    read_places,
    sha256_of,
    write_places,
)

NO_METROS = Metros([])


def _dump_line(
    geonameid: int,
    name: str,
    feature_class: str,
    code: str,
    population: int,
    alternates: str = "",
    lat: float = -34.6,
    lon: float = -58.4,
) -> str:
    """One line in GeoNames' 19-column dump format."""
    fields = [""] * 19
    fields[0], fields[1], fields[2], fields[3] = str(geonameid), name, name, alternates
    fields[4], fields[5], fields[6], fields[7], fields[8] = (
        str(lat),
        str(lon),
        feature_class,
        code,
        "AR",
    )
    fields[10], fields[11], fields[14] = "07", "02013", str(population)
    return "\t".join(fields) + "\n"


def test_cities_seats_neighbourhoods_and_areas_are_kept_villages_and_rivers_are_not():
    assert keeps("P", "PPL", 500)
    assert keeps("P", "PPLA2", 0)  # a seat of government with no population on record
    assert keeps("P", "PPLX", 0)  # Las Condes, Núñez: neighbourhoods often have population 0
    assert keeps("A", "ADM2", 0)  # partidos, provinces, comunas
    assert not keeps("P", "PPL", 499)
    assert keeps("P", "PPL", 0, in_metro=True)  # Martínez, north of Buenos Aires
    assert not keeps("P", "PPLL", 0, in_metro=True)  # only towns, not every kind of locality
    assert not keeps("A", "ADM4", 0)
    assert not keeps("H", "STM", 0)  # a stream


def test_a_town_with_no_population_on_record_is_kept_only_in_a_metropolitan_area():
    buenos_aires = _dump_line(1, "Buenos Aires", "P", "PPLC", 2_891_082, lat=-34.61, lon=-58.38)
    martinez = _dump_line(2, "Martínez", "P", "PPL", 0, lat=-34.49, lon=-58.52)  # ~18 km
    nordelta = _dump_line(3, "Nordelta", "P", "PPL", 0, lat=-34.41, lon=-58.65)  # ~33 km
    far = _dump_line(4, "Paso Martínez", "P", "PPL", 0, lat=-27.52, lon=-58.65)  # Corrientes
    farm = _dump_line(5, "Estancia", "S", "RNCH", 0, lat=-34.50, lon=-58.50)
    stream_of_lines = [buenos_aires, martinez, nordelta, far, farm]

    metros = metros_in(stream_of_lines)
    kept = [row.name for row in filter_dump(stream_of_lines, metros)]

    assert kept == ["Buenos Aires", "Martínez", "Nordelta"]
    assert not metros.near(-34.61, -58.86)  # 44 km west: past a city of several millions
    assert not metros.near(-34.61, -57.89)  # 45 km east, in the next cell: measured, too far


def test_a_city_of_several_millions_reaches_further_than_one_of_a_million():
    one_million = Metros([(-31.42, -64.18, 1_300_000)])  # Córdoba

    assert one_million.near(-31.42, -64.49)  # 29 km west
    assert not one_million.near(-31.42, -64.56)  # 36 km
    assert metro_radius_km(2_891_082) == 40 and metro_radius_km(1_300_000) == 30


def test_only_latin_script_alternate_names_are_kept():
    line = _dump_line(1, "Núñez", "P", "PPLX", 0, alternates="Nunez,Нуньес,ヌニェス,Núñez")

    [row] = filter_dump([line], NO_METROS)

    assert row.alternates == ("Nunez", "Núñez")
    assert (row.admin1, row.admin2, row.admin3) == ("07", "02013", "")


def test_the_same_rows_always_give_the_same_file(tmp_path: Path):
    rows = list(
        filter_dump([_dump_line(1, "Belgrano", "P", "PPLX", 138942, "Belgrano")], NO_METROS)
    )

    write_places(rows, tmp_path / "a.tsv.gz")
    write_places(rows, tmp_path / "b.tsv.gz")

    # The manifest pins the snapshot by hash, so a rebuild of the same dump must not "change" it.
    assert sha256_of(tmp_path / "a.tsv.gz") == sha256_of(tmp_path / "b.tsv.gz")
    assert list(read_places(tmp_path / "a.tsv.gz")) == rows


def test_names_are_folded_and_deduplicated():
    row = PlaceRow(
        geonameid=1,
        name="Núñez",
        ascii_name="Nunez",
        alternates=("Nuñez", "Barrio Núñez"),
        lat=0.0,
        lon=0.0,
        feature_code="PPLX",
        country_code="AR",
        admin1="07",
        admin2="02013",
        admin3="",
        population=0,
    )

    assert names_of(row) == ["barrio nunez", "nunez"]


def test_an_area_also_answers_to_its_name_without_its_type():
    row = PlaceRow(
        geonameid=3434003,
        name="Partido de Esteban Echeverría",
        ascii_name="Partido de Esteban Echeverria",
        alternates=("Mendoza Province",),
        lat=0.0,
        lon=0.0,
        feature_code="ADM2",
        country_code="AR",
        admin1="01",
        admin2="06260",
        admin3="",
        population=298814,
    )

    assert names_of(row) == [
        "esteban echeverria",
        "mendoza",
        "mendoza province",
        "partido de esteban echeverria",
    ]
