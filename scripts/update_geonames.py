"""Download GeoNames' full dump and rewrite the pinned snapshot and its manifest.

    uv run python -m scripts.update_geonames          (or: make update-geonames)
    uv run python -m scripts.update_geonames --reuse  (filter the dump already downloaded)

Manual only: GeoNames regenerates its dumps every day, so the snapshot changes only when someone
refreshes it on purpose and commits the result. The 420 MB dump is kept outside the repository;
only the filtered file (~29 MB) and the manifest go into `data/geonames/`. The next container
start sees a new hash in the manifest and loads the new places.
"""

import asyncio
import io
import sys
import zipfile
from datetime import date
from pathlib import Path

from src.app.geo.snapshot import (
    PLACES_FILE,
    SNAPSHOT_DIR,
    SOURCE_URL,
    Manifest,
    filter_dump,
    metros_in,
    sha256_of,
    write_manifest,
    write_places,
)
from src.config.settings import get_settings
from src.core.http import make_http_client

DOWNLOAD_DIR = Path.home() / ".cache" / "laburo-match" / "geonames"  # outside the repository
DUMP = DOWNLOAD_DIR / "allCountries.zip"
DOWNLOAD_TIMEOUT_SECONDS = 600


async def download(url: str, target: Path) -> None:
    """Stream the dump to disk: 420 MB never sits in memory."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    async with make_http_client(get_settings()) as client:
        request = client.stream("GET", url, timeout=DOWNLOAD_TIMEOUT_SECONDS)
        async with request as response:
            response.raise_for_status()
            with partial.open("wb") as file:
                async for chunk in response.aiter_bytes(1 << 20):
                    file.write(chunk)
    partial.replace(target)  # only a complete download takes the final name


def build_snapshot(dump: Path, directory: Path, downloaded_on: date) -> Manifest:
    places_path = directory / PLACES_FILE
    with zipfile.ZipFile(dump) as archive:  # two passes: the big cities first, then the places
        with archive.open("allCountries.txt") as raw:
            metros = metros_in(io.TextIOWrapper(raw, encoding="utf-8"))
        with archive.open("allCountries.txt") as raw:
            lines = io.TextIOWrapper(raw, encoding="utf-8")
            count = write_places(filter_dump(lines, metros), places_path)
    manifest = Manifest(
        source_url=SOURCE_URL,
        downloaded_on=downloaded_on.isoformat(),
        source_sha256=sha256_of(dump),
        places_sha256=sha256_of(places_path),
        places=count,
    )
    write_manifest(manifest, directory)
    return manifest


def main(argv: list[str]) -> None:
    if "--reuse" not in argv or not DUMP.exists():
        print(f"Downloading {SOURCE_URL} ...")
        asyncio.run(download(SOURCE_URL, DUMP))
    # The dump's own date: a reused file was downloaded when it was written, not today.
    downloaded_on = date.fromtimestamp(DUMP.stat().st_mtime)
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = build_snapshot(DUMP, SNAPSHOT_DIR, downloaded_on)
    size_mb = (SNAPSHOT_DIR / PLACES_FILE).stat().st_size / 1e6
    print(f"{manifest.places} places, {size_mb:.1f} MB, sha256 {manifest.places_sha256[:12]}")


if __name__ == "__main__":
    main(sys.argv[1:])
