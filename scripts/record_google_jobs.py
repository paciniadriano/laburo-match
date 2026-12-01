"""Record a few real Google Jobs searches (SerpApi) as scrubbed fixtures.

    uv run python -m scripts.record_google_jobs     (or: make record-google-jobs)

Every search spends one of the plan's SerpApi searches, so the run goes through the same
quota as the server: the Account API check once, then the shared counter before each search.
A search whose recording already exists is skipped, so a run that stopped half way can be
repeated without spending quota twice. Raw answers stay outside the repo; only scrubbed copies
go into `fixtures/`. Manual only: fixtures are recorded on purpose.
"""

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from scripts.scrub_fixtures import find_contact_data, scrub_json_values
from src.config.settings import get_settings
from src.core.http import make_http_client
from src.core.usage import reserve
from src.db.session import make_engine, make_session_factory
from src.sources.base import FIXTURES_DIR
from src.sources.google_jobs import COUNTER, SERPAPI_URL, build_request, check_quota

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


def scrubbed(payload: dict[str, Any], api_key: str) -> str:
    """The answer as it may enter the repo: no request metadata, no key, no contact data."""
    payload = {k: v for k, v in payload.items() if k != "search_metadata"}
    text = json.dumps(scrub_json_values(payload), ensure_ascii=False, indent=1) + "\n"
    # A pagination cursor is no secret but looks like one to secret scanners, and it is useless
    # offline: it stands in for the real one in the recording.
    text = _CURSOR_FIELD.sub(r'\1"NEXT_PAGE_TOKEN"', text)
    text = _CURSOR_PARAM.sub("next_page_token=NEXT_PAGE_TOKEN", text)
    return text.replace(api_key, "REDACTED")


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
    if not pending:
        print("Every search is already recorded: nothing spent.")
        return

    engine = make_engine(settings.database_url)
    sessions = make_session_factory(engine)
    recorded = 0
    try:
        async with make_http_client() as client:
            allowance, warning = await check_quota(
                client, api_key, settings.serpapi_min_searches_left
            )
            if allowance is None:
                raise SystemExit(f"SerpApi {warning}")
            for number, role, country in pending:
                if not await reserve(sessions, COUNTER, allowance.cap, allowance.period):
                    print("SerpApi search limit for this period reached: stopping.")
                    break
                response = await client.get(
                    SERPAPI_URL,
                    params={**build_request(role, country), "api_key": api_key},
                    timeout=SERPAPI_TIMEOUT_SECONDS,  # a Google Jobs search can take a while
                )
                if response.status_code != 200:  # never print the URL: it carries the key
                    print(f"Search {number}: HTTP {response.status_code}, stopping.")
                    break
                payload = response.json()
                (RAW_DIR / f"google_jobs-search-{number}.json").write_text(
                    json.dumps(payload, ensure_ascii=False), encoding="utf-8"
                )
                text = scrubbed(payload, api_key)
                (RECORDINGS / f"search-{number}.json").write_text(text, encoding="utf-8")
                jobs = len(payload.get("jobs_results", []))
                left = len(find_contact_data(text))
                print(f"Search {number} ({role!r}): {jobs} jobs, contact items left: {left}")
                recorded += 1
    finally:
        await engine.dispose()
    print(f"Recorded {recorded} of {len(SEARCHES)} searches into {RECORDINGS}")


if __name__ == "__main__":
    asyncio.run(main())
