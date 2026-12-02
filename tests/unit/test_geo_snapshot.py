"""The snapshot rule and file format: what is kept from GeoNames' dump, and that it is stable."""

from pathlib import Path

from src.app.geo.load import names_of
from src.app.geo.snapshot import (
    PlaceRow,
    filter_dump,
    keeps,
    read_places,
    sha256_of,
    write_places,
)


def _dump_line(
    geonameid: int,
    name: str,
    feature_class: str,
    code: str,
    population: int,
    alternates: str = "",
) -> str:
    """One line in GeoNames' 19-column dump format."""
    fields = [""] * 19
    fields[0], fields[1], fields[2], fields[3] = str(geonameid), name, name, alternates
    fields[4], fields[5], fields[6], fields[7], fields[8] = (
        "-34.6",
        "-58.4",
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
    assert not keeps("A", "ADM4", 0)
    assert not keeps("H", "STM", 0)  # a stream


def test_only_latin_script_alternate_names_are_kept():
    line = _dump_line(1, "Núñez", "P", "PPLX", 0, alternates="Nunez,Нуньес,ヌニェス,Núñez")

    [row] = filter_dump([line])

    assert row.alternates == ("Nunez", "Núñez")
    assert (row.admin1, row.admin2, row.admin3) == ("07", "02013", "")


def test_the_same_rows_always_give_the_same_file(tmp_path: Path):
    rows = list(filter_dump([_dump_line(1, "Belgrano", "P", "PPLX", 138942, "Belgrano")]))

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
