"""Loading the snapshot and looking places up, on the small real subset in `fixtures/geonames/`.

The full snapshot is never loaded in tests. Everything here runs inside a transaction that is
rolled back, so the test database keeps no places afterwards.
"""

import shutil
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.geo.load import load_snapshot, names_of
from src.app.geo.places import find_places
from src.app.geo.snapshot import (
    PLACES_FILE,
    Manifest,
    read_manifest,
    read_places,
    sha256_of,
    write_manifest,
    write_places,
)
from src.db.models import GeoPlace
from src.db.startup import psycopg_url

SUBSET = Path(__file__).resolve().parents[2] / "fixtures" / "geonames"


@pytest.fixture
def connection(test_database_url: str, migrated_database: None) -> Iterator[psycopg.Connection]:
    with psycopg.connect(psycopg_url(test_database_url)) as connection:
        with connection.transaction(force_rollback=True):
            yield connection


def _count(connection: psycopg.Connection) -> int:
    row = connection.execute("SELECT count(*) FROM geo_places").fetchone()
    return row[0] if row else 0


def test_the_snapshot_loads_once_and_an_unchanged_one_is_skipped(connection: psycopg.Connection):
    assert load_snapshot(connection, SUBSET) is True
    assert _count(connection) == read_manifest(SUBSET).places

    assert load_snapshot(connection, SUBSET) is False  # same hash: a cold start costs one query


def test_a_new_snapshot_replaces_the_old_one(connection: psycopg.Connection, tmp_path: Path):
    load_snapshot(connection, SUBSET)
    smaller = tmp_path / "geonames"
    smaller.mkdir()
    rows = [row for row in read_places(SUBSET / PLACES_FILE) if row.country_code == "CL"]
    count = write_places(rows, smaller / PLACES_FILE)
    old = read_manifest(SUBSET)
    write_manifest(
        Manifest(
            old.source_url,
            old.downloaded_on,
            old.source_sha256,
            sha256_of(smaller / PLACES_FILE),
            count,
        ),
        smaller,
    )

    assert load_snapshot(connection, smaller) is True
    assert _count(connection) == count


def test_a_file_that_does_not_match_its_manifest_is_never_loaded(
    connection: psycopg.Connection, tmp_path: Path
):
    tampered = tmp_path / "geonames"
    shutil.copytree(SUBSET, tampered)
    (tampered / PLACES_FILE).write_bytes(b"not the pinned file")

    with pytest.raises(ValueError, match="does not match"):
        load_snapshot(connection, tampered)


@pytest.fixture
async def places(session: AsyncSession) -> AsyncSession:
    rows = [
        {
            "geonameid": row.geonameid,
            "name": row.name,
            "names": names_of(row),
            "feature_code": row.feature_code,
            "country_code": row.country_code,
            "admin1": row.admin1,
            "admin2": row.admin2,
            "admin3": row.admin3,
            "lat": row.lat,
            "lon": row.lon,
            "population": row.population,
        }
        for row in read_places(SUBSET / PLACES_FILE)
    ]
    await session.execute(insert(GeoPlace), rows)
    return session


async def test_a_name_is_found_ignoring_case_and_accents(places: AsyncSession):
    found = await find_places(places, "NUÑEZ", "ar")

    # The neighbourhood point and the CABA barrio as an area: the same place twice in GeoNames.
    assert {(place.name, place.feature_code) for place in found} == {
        ("Núñez", "PPLX"),
        ("Nuñez", "ADM3"),
    }


async def test_alternate_names_find_the_city_and_the_area(places: AsyncSession):
    found = await find_places(places, "Ciudad Autónoma de Buenos Aires", "AR")

    # The city as a point, and CABA as the first-level area that contains every barrio.
    assert [(place.name, place.feature_code) for place in found] == [
        ("Buenos Aires", "PPLC"),
        ("Ciudad Autónoma de Buenos Aires", "ADM1"),
    ]


async def test_homonyms_come_most_populous_first(places: AsyncSession):
    found = await find_places(places, "Monterrey", "MX")

    assert found[0].population > 1_000_000
    assert all(place.population < found[0].population / 10 for place in found[1:])


async def test_without_a_country_every_country_is_searched(places: AsyncSession):
    found = await find_places(places, "Santiago")

    assert found[0].country_code == "CL"
    assert await find_places(places, "Santiago", "MX") == []
    assert await find_places(places, "   ") == []
