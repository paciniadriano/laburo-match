"""Record a few real Google Jobs searches (SerpApi) as scrubbed fixtures.

    uv run python -m scripts.record_google_jobs     (or: make record-google-jobs)

It also pages one role to its end (`DEPTH_PROBES`), timing each page, to measure how many
pages a role really has and how long each one takes: `GOOGLE_JOBS_MAX_PAGES` and
`GOOGLE_JOBS_DEPTH_SECONDS` come from it.

Every search spends one of the plan's SerpApi searches, so the run goes through the same
quota as the server: the Account API check once, then the shared counter before each search.
A search whose recording already exists is skipped, so a run that stopped half way can be
repeated without spending quota twice. Raw answers stay outside the repo; only scrubbed copies
go into `fixtures/`. Manual only: fixtures are recorded on purpose.
"""

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from scripts.scrub_fixtures import find_contact_data, scrub_json_values
from src.config.settings import get_settings
from src.core.http import make_http_client
from src.core.relevance import title_relevance
from src.core.usage import reserve
from src.db.session import make_engine, make_session_factory
from src.sources.base import FIXTURES_DIR
from src.sources.google_jobs import (
    COUNTER,
    SERPAPI_URL,
    Allowance,
    build_request,
    check_quota,
    next_page_token,
    stable_external_id,
)

Sessions = async_sessionmaker[AsyncSession]
SERPAPI_TIMEOUT_SECONDS = 60.0  # manual and offline from any host: it may wait longer
_CURSOR_FIELD = re.compile(r'("next_page_token":\s*)"[^"]*"')
_CURSOR_PARAM = re.compile(r"next_page_token=[^&\"\s]+")
RECORDINGS = FIXTURES_DIR / "google_jobs"
RAW_DIR = Path.home() / ".cache" / "laburo-match" / "raw"  # outside the repository

# (role, country), asked exactly as the server asks them. Only a role and a country leave the
# machine. Files already recorded are skipped; each one keeps the parameters it was recorded with
# in its `search_parameters` (search-3 and -4 used `hl=en` and search-5 a city, before the rule).
SEARCHES: list[tuple[str, str]] = [
    ("Front-End Developer", "AR"),
    (".NET Developer", "AR"),
    ("AI Engineer", "AR"),
    ("Full-stack Developer", "AR"),
    ("DevOps Engineer", "AR"),
]

# (number, role, country): paged while the page comes full, at most `PROBE_PAGES` searches.
# Recorded as search-N.json, search-N-page-2.json... like search-1.
DEPTH_PROBES: list[tuple[int, str, str]] = [(9, "Front-End Developer", "AR")]
PROBE_PAGES = 6


def scrubbed(payload: dict[str, Any], api_key: str) -> str:
    """The answer as it may enter the repo: no request metadata, no key, no contact data."""
    payload = {k: v for k, v in payload.items() if k != "search_metadata"}
    text = json.dumps(scrub_json_values(payload), ensure_ascii=False, indent=1) + "\n"
    # A pagination cursor is no secret but looks like one to secret scanners, and it is useless
    # offline: it stands in for the real one in the recording.
    text = _CURSOR_FIELD.sub(r'\1"NEXT_PAGE_TOKEN"', text)
    text = _CURSOR_PARAM.sub("next_page_token=NEXT_PAGE_TOKEN", text)
    return text.replace(api_key, "REDACTED")


async def record(
    client: httpx.AsyncClient,
    sessions: Sessions,
    allowance: Allowance,
    params: dict[str, str],
    name: str,
) -> dict[str, Any] | None:
    """One search, reserved on the shared counter, saved raw (outside the repo) and scrubbed.
    The answer, or None when the counter is full or SerpApi did not answer 200."""
    api_key = get_settings().serpapi_api_key.get_secret_value()
    if not await reserve(sessions, COUNTER, allowance.cap, allowance.period):
        print("SerpApi search limit for this period reached: stopping.")
        return None
    started = time.monotonic()
    response = await client.get(
        SERPAPI_URL,
        params={**params, "api_key": api_key},
        timeout=SERPAPI_TIMEOUT_SECONDS,  # a Google Jobs search can take a while
    )
    seconds = time.monotonic() - started
    if response.status_code != 200:  # never print the URL: it carries the key
        print(f"{name}: HTTP {response.status_code}, stopping.")
        return None
    payload = response.json()
    (RAW_DIR / f"google_jobs-{name}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    text = scrubbed(payload, api_key)
    (RECORDINGS / f"{name}.json").write_text(text, encoding="utf-8")
    jobs = payload.get("jobs_results", [])
    ages = [(job.get("detected_extensions") or {}).get("posted_at", "-") for job in jobs]
    relevant = sum(title_relevance(job.get("title", ""), (params["q"],)) > 0 for job in jobs)
    left = len(find_contact_data(text))
    print(
        f"{name} ({params['q']!r}): {len(jobs)} jobs, {relevant} relevant, {seconds:.1f} s,"
        f" contact items left: {left}; ages: {', '.join(ages)}"
    )
    return payload


async def probe_depth(
    client: httpx.AsyncClient,
    sessions: Sessions,
    allowance: Allowance,
    number: int,
    role: str,
    country: str,
) -> None:
    """Page one role while its pages come full, as the server would without its page cap."""
    params, seen = build_request(role, country), set()
    for page in range(1, PROBE_PAGES + 1):
        name = f"search-{number}" if page == 1 else f"search-{number}-page-{page}"
        payload = await record(client, sessions, allowance, params, name)
        if payload is None:
            return
        ids = {stable_external_id(job.get("job_id", "")) for job in payload.get("jobs_results", [])}
        print(f"  page {page}: {len(ids - seen)} not seen on earlier pages")
        seen |= ids
        token = next_page_token(payload)
        if not token:
            print(f"  {role!r} ends at page {page}: {len(seen)} postings in all")
            return
        params = {**build_request(role, country), "next_page_token": token}
    print(f"  stopped at the probe's limit of {PROBE_PAGES} pages: {len(seen)} postings")


async def main() -> None:
    settings = get_settings()
    api_key = settings.serpapi_api_key.get_secret_value()
    if not api_key:
        raise SystemExit("SERPAPI_API_KEY is empty: nothing recorded.")
    RECORDINGS.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    pending = [
        (number, role, country)
        for number, (role, country) in enumerate(SEARCHES, start=1)
        if not (RECORDINGS / f"search-{number}.json").exists()
    ]
    probes = [p for p in DEPTH_PROBES if not (RECORDINGS / f"search-{p[0]}.json").exists()]
    if not pending and not probes:
        print("Every search is already recorded: nothing spent.")
        return

    engine = make_engine(settings.database_url)
    sessions = make_session_factory(engine)
    try:
        async with make_http_client(settings) as client:
            allowance, warning = await check_quota(
                client, api_key, settings.serpapi_min_searches_left
            )
            if allowance is None:
                raise SystemExit(f"SerpApi {warning}")
            for number, role, country in pending:
                params = build_request(role, country)
                if await record(client, sessions, allowance, params, f"search-{number}") is None:
                    break
            for number, role, country in probes:
                await probe_depth(client, sessions, allowance, number, role, country)
    finally:
        await engine.dispose()
    print(f"Recordings are in {RECORDINGS}")


if __name__ == "__main__":
    asyncio.run(main())
