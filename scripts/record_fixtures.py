"""Record every page of Get on Board's tech categories as demo/test fixtures.

    uv run python -m scripts.record_fixtures                      (or: make record-fixtures)
    uv run python -m scripts.record_fixtures design-ux cybersecurity   (only these)

Each category goes to its own folder, the one the replay reads. A category already recorded is
skipped unless it is named, so recording a new one never changes the demo data of the others.
The raw answers are written outside the repo; only scrubbed copies go into `fixtures/`. No key
and no cost: Get on Board's API is free (SerpApi is not recorded here). Manual only: fixtures
are recorded on purpose, never by tests.
"""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx

from scripts.scrub_fixtures import find_contact_data, scrub_json_values
from src.config.settings import get_settings
from src.core.http import make_http_client
from src.sources.getonbrd import (
    ALWAYS,
    BASE_URL,
    CATEGORY_WORDS,
    RECORDINGS,
    page_params,
    recorded_pages,
)

RAW_DIR = Path.home() / ".cache" / "laburo-match" / "raw"  # outside the repository
# 50 jobs per file keeps each one near 400 KB, under the 1 MB limit of the large-file hook.
JOBS_PER_PAGE = 50
MAX_PAGES = 20  # a safety stop: 1,000 jobs is far more than a category holds
SECONDS_BETWEEN_PAGES = 0.5  # the terms allow 20 requests per 5 s; this stays far below
CATEGORIES = (ALWAYS, *CATEGORY_WORDS)


async def fetch_all_pages(client: httpx.AsyncClient, category: str) -> list[dict[str, Any]]:
    pages: list[dict[str, Any]] = []
    for number in range(1, MAX_PAGES + 1):
        response = await client.get(
            f"{BASE_URL}/categories/{category}/jobs", params=page_params(number, JOBS_PER_PAGE)
        )
        response.raise_for_status()
        payload = response.json()
        pages.append(payload)
        total = (payload.get("meta") or {}).get("total_pages")
        if not payload.get("data") or not isinstance(total, int) or number >= total:
            break
        await asyncio.sleep(SECONDS_BETWEEN_PAGES)
    return pages


def write_pages(category: str, pages: list[dict[str, Any]]) -> None:
    folder = RECORDINGS / category
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    for old in recorded_pages(folder):  # a shorter recording must not leave stale pages behind
        old.unlink()
    before = after = jobs = 0
    for number, payload in enumerate(pages, start=1):
        raw = json.dumps(payload, ensure_ascii=False)
        (RAW_DIR / f"getonbrd-{category}-page-{number}.json").write_text(raw, encoding="utf-8")
        text = json.dumps(scrub_json_values(payload), ensure_ascii=False, indent=1) + "\n"
        (folder / f"page-{number}.json").write_text(text, encoding="utf-8")
        before += len(find_contact_data(raw))
        after += len(find_contact_data(text))
        jobs += len(payload.get("data", []))
    print(
        f"{category}: recorded {jobs} jobs in {len(pages)} pages; contact items before "
        f"scrubbing: {before}, after: {after}."
    )


async def main(named: list[str]) -> None:
    unknown = set(named) - set(CATEGORIES)
    if unknown:
        known = ", ".join(CATEGORIES)
        sys.exit(f"Unknown categories: {', '.join(sorted(unknown))}. Known: {known}")
    if named:
        chosen = named
    else:
        chosen = [c for c in CATEGORIES if not recorded_pages(RECORDINGS / c)]
    async with make_http_client(get_settings()) as client:
        for category in chosen:
            write_pages(category, await fetch_all_pages(client, category))
    print(f"Done. Wrote {RECORDINGS}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
