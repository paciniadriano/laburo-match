"""The pinned GeoNames snapshot: which places it keeps, its file format and its manifest.

The snapshot is derived from GeoNames' full dump (`allCountries.zip`) by one fixed rule, so the
same dump always gives the same file. It keeps what a job posting or a person names as a place:
cities and towns (500+ people, or a seat of government), neighbourhoods ("Palermo", "Las
Condes", "Polanco": GeoNames often gives them population 0, which is why `cities500` alone
missed most of them), and administrative areas down to the third level (provinces, partidos,
comunas), plus one row per country with its names in many languages ("Japan", "Japón",
"Japão"), which only ever answer "which country is this?". The areas carry codes that nest
like a path (`AR/01/06658` is Partido de Quilmes, and Bernal, inside it, has the same codes),
which is how containment is decided without polygons.

Only Latin-script alternate names are kept: postings and users write in English, Spanish and
Portuguese, and the other scripts were a third of the size.
"""

import gzip
import hashlib
import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

SNAPSHOT_DIR = Path(__file__).resolve().parents[3] / "data" / "geonames"
PLACES_FILE = "places.tsv.gz"
MANIFEST_FILE = "MANIFEST.json"

SOURCE_URL = "https://download.geonames.org/export/dump/allCountries.zip"
LICENSE = "CC BY 4.0, GeoNames (https://www.geonames.org)"

MIN_POPULATION = 500
SEATS = frozenset({"PPLC", "PPLA", "PPLA2", "PPLA3", "PPLA4"})  # capitals and seats
NEIGHBOURHOODS = frozenset({"PPLX"})
AREAS = frozenset({"ADM1", "ADM2", "ADM3"})
# Countries and dependent territories: read for their names, never returned as places.
COUNTRIES = frozenset({"PCLI", "PCLD", "PCLF", "PCLS", "PCLIX", "PCL"})

# Columns of GeoNames' dump (tab-separated, documented in its readme).
_ID, _NAME, _ASCII, _ALTERNATES, _LAT, _LON, _CLASS, _CODE, _COUNTRY = range(9)
_ADMIN1, _ADMIN2, _ADMIN3, _POPULATION = 10, 11, 12, 14


@dataclass(frozen=True)
class PlaceRow:
    """One line of the snapshot file."""

    geonameid: int
    name: str
    ascii_name: str
    alternates: tuple[str, ...]
    lat: float
    lon: float
    feature_code: str
    country_code: str
    admin1: str
    admin2: str
    admin3: str
    population: int


def keeps(feature_class: str, feature_code: str, population: int) -> bool:
    """The snapshot's rule: what a posting or a person may name as where they work or live."""
    if feature_class == "A":
        return feature_code in AREAS or feature_code in COUNTRIES
    if feature_class != "P":
        return False
    return population >= MIN_POPULATION or feature_code in SEATS or feature_code in NEIGHBOURHOODS


def _latin(name: str) -> bool:
    """Latin letters (accents included), digits and punctuation: names a posting may write."""
    return all(ord(char) < 0x250 for char in name)


def filter_dump(lines: Iterable[str]) -> Iterator[PlaceRow]:
    """Read GeoNames' full dump and yield the places the snapshot keeps, in the dump's order."""
    for line in lines:
        fields = line.rstrip("\n").split("\t")
        population = int(fields[_POPULATION] or 0)
        if not keeps(fields[_CLASS], fields[_CODE], population):
            continue
        alternates = tuple(name for name in fields[_ALTERNATES].split(",") if name and _latin(name))
        yield PlaceRow(
            geonameid=int(fields[_ID]),
            name=fields[_NAME],
            ascii_name=fields[_ASCII],
            alternates=alternates,
            lat=float(fields[_LAT]),
            lon=float(fields[_LON]),
            feature_code=fields[_CODE],
            country_code=fields[_COUNTRY],
            admin1=fields[_ADMIN1],
            admin2=fields[_ADMIN2],
            admin3=fields[_ADMIN3],
            population=population,
        )


def _to_line(row: PlaceRow) -> str:
    return "\t".join(
        [
            str(row.geonameid),
            row.name,
            row.ascii_name,
            ",".join(row.alternates),
            repr(row.lat),
            repr(row.lon),
            row.feature_code,
            row.country_code,
            row.admin1,
            row.admin2,
            row.admin3,
            str(row.population),
        ]
    )


def _from_line(line: str) -> PlaceRow:
    fields = line.rstrip("\n").split("\t")
    return PlaceRow(
        geonameid=int(fields[0]),
        name=fields[1],
        ascii_name=fields[2],
        alternates=tuple(name for name in fields[3].split(",") if name),
        lat=float(fields[4]),
        lon=float(fields[5]),
        feature_code=fields[6],
        country_code=fields[7],
        admin1=fields[8],
        admin2=fields[9],
        admin3=fields[10],
        population=int(fields[11]),
    )


def write_places(rows: Iterable[PlaceRow], path: Path) -> int:
    """Write the snapshot file. The same rows always give the same bytes.

    A gzip header records a timestamp and the file's name; both are fixed here, so the hash in
    the manifest depends only on the places.
    """
    count = 0
    with (
        path.open("wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as packed,
    ):
        for row in rows:
            packed.write((_to_line(row) + "\n").encode())
            count += 1
    return count


def read_places(path: Path) -> Iterator[PlaceRow]:
    with gzip.open(path, "rt", encoding="utf-8") as lines:
        for line in lines:
            yield _from_line(line)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True)
class Manifest:
    """Where the snapshot came from, and the hash that says whether it needs loading again."""

    source_url: str
    downloaded_on: str  # ISO date
    source_sha256: str
    places_sha256: str
    places: int
    license: str = LICENSE


def write_manifest(manifest: Manifest, directory: Path) -> None:
    text = json.dumps(manifest.__dict__, indent=2) + "\n"
    (directory / MANIFEST_FILE).write_text(text)


def read_manifest(directory: Path) -> Manifest:
    return Manifest(**json.loads((directory / MANIFEST_FILE).read_text()))
