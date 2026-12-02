"""Load the pinned snapshot into `geo_places` at container start, only when it changed.

Runs inside the startup routine, under the migrations advisory lock, so with several replicas
exactly one loads. The manifest's hash of the places file is compared with the one recorded in
`geo_snapshot`: an unchanged snapshot costs one query, so scale-to-zero cold starts never reload
620k places. A new snapshot replaces the old one in a single transaction (TRUNCATE + COPY): a
failure halfway leaves the previous places in place, and readers never see a half-loaded table.
"""

import logging
from pathlib import Path

import psycopg

from src.app.geo.snapshot import (
    PLACES_FILE,
    SNAPSHOT_DIR,
    PlaceRow,
    read_manifest,
    read_places,
    sha256_of,
)
from src.core import clock
from src.core.text import fold

logger = logging.getLogger(__name__)

_COLUMNS = (
    "geonameid, name, names, feature_code, country_code, admin1, admin2, admin3, lat, lon, "
    "population"
)


def names_of(row: PlaceRow) -> list[str]:
    """Every name of a place, folded, once each: what a lookup compares against."""
    folded = {fold(name) for name in (row.name, row.ascii_name, *row.alternates)}
    return sorted(name for name in folded if name)


def load_snapshot(connection: psycopg.Connection, directory: Path = SNAPSHOT_DIR) -> bool:
    """Load the snapshot if `geo_places` holds another one. True when it loaded."""
    manifest = read_manifest(directory)
    loaded = connection.execute("SELECT places_sha256 FROM geo_snapshot").fetchone()
    if loaded is not None and loaded[0] == manifest.places_sha256:
        return False
    path = directory / PLACES_FILE
    # A file edited or truncated by hand must never be loaded as if it were the pinned one.
    if sha256_of(path) != manifest.places_sha256:
        raise ValueError(f"{path} does not match the hash in its manifest")
    with connection.transaction():
        connection.execute("TRUNCATE geo_places")
        count = 0
        with connection.cursor().copy(f"COPY geo_places ({_COLUMNS}) FROM STDIN") as copy:
            for row in read_places(path):
                copy.write_row(
                    (
                        row.geonameid,
                        row.name,
                        names_of(row),
                        row.feature_code,
                        row.country_code,
                        row.admin1,
                        row.admin2,
                        row.admin3,
                        row.lat,
                        row.lon,
                        row.population,
                    )
                )
                count += 1
        connection.execute("DELETE FROM geo_snapshot")
        connection.execute(
            "INSERT INTO geo_snapshot (places_sha256, places, loaded_at) VALUES (%s, %s, %s)",
            (manifest.places_sha256, count, clock.now()),
        )
    logger.info("geonames snapshot loaded", extra={"places": count})
    return True
