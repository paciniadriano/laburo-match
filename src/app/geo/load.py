"""Load the pinned snapshot into `geo_places` at container start, only when it changed.

Runs inside the startup routine, under the migrations advisory lock, so with several replicas
exactly one loads. The manifest's hash of the places file and `LOADER_VERSION` are compared with
the ones recorded in `geo_snapshot`: an unchanged snapshot costs one query, so scale-to-zero cold
starts never reload 620k places. The version covers what loading adds to the file (the folded
names), so a change there reloads the same file. A new snapshot replaces the old one in a single
transaction (TRUNCATE + COPY): a failure halfway leaves the previous places in place, and readers
never see a half-loaded table.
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
from src.config.data.locations import AREA_WORDS
from src.core import clock
from src.core.text import fold

logger = logging.getLogger(__name__)

_COLUMNS = (
    "geonameid, name, names, feature_code, country_code, admin1, admin2, admin3, lat, lon, "
    "population"
)


# Bump when `names_of` changes: the same snapshot file must then be loaded again.
LOADER_VERSION = 2

_AREA_WORDS = frozenset(fold(word) for word in AREA_WORDS)
_OF = frozenset({"de", "del", "of"})


def names_of(row: PlaceRow) -> list[str]:
    """Every name of a place, folded, once each: what a lookup compares against.

    An area's name also counts without its type: GeoNames knows Partido de Esteban Echeverría
    only by that full name, and people say "Esteban Echeverría".
    """
    folded = {fold(name) for name in (row.name, row.ascii_name, *row.alternates)}
    folded |= {without_area_word(name) for name in folded}
    return sorted(name for name in folded if name)


def without_area_word(name: str) -> str:
    """A folded name without its area type: "partido de lanus" becomes "lanus" and "mendoza
    province" becomes "mendoza"; other names come back unchanged."""
    words = name.split()
    if len(words) > 2 and words[0] in _AREA_WORDS and words[1] in _OF:
        return " ".join(words[2:])
    if len(words) > 1 and words[-1] in _AREA_WORDS:
        return " ".join(words[:-1])
    return name


def load_snapshot(connection: psycopg.Connection, directory: Path = SNAPSHOT_DIR) -> bool:
    """Load the snapshot if `geo_places` holds another one. True when it loaded."""
    manifest = read_manifest(directory)
    loaded = connection.execute("SELECT places_sha256, loader_version FROM geo_snapshot").fetchone()
    if loaded is not None and tuple(loaded) == (manifest.places_sha256, LOADER_VERSION):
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
            "INSERT INTO geo_snapshot (places_sha256, loader_version, places, loaded_at) "
            "VALUES (%s, %s, %s, %s)",
            (manifest.places_sha256, LOADER_VERSION, count, clock.now()),
        )
    logger.info("geonames snapshot loaded", extra={"places": count})
    return True
