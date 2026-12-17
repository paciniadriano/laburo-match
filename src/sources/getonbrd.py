"""Get on Board public API (free, no key).

Its terms (Section 7.1 of https://www.getonbrd.com/about/tos): credit "Get on Board" and link
each job to its page, send applicants there, show job data as the API returns it, refresh what is
shown every 24 hours, and stay under the rate limit (20 requests per 5 seconds per IP at the time
of writing, not a contractual number). The host and the category names are fixed here: nothing a
user or a posting says can make the server call another address.
"""

import asyncio
import json
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from src.core import clock
from src.core.relevance import normalized_words
from src.models.profile import Seniority
from src.sources.base import (
    ALL_KEY,
    EMPTY_DUE,
    FIXTURES_DIR,
    EmploymentType,
    RequestAnswer,
    SourceJob,
    SourceModality,
    SourceQuery,
    SourceResult,
    SourceSpec,
    SourceState,
)
from src.sources.html_text import html_to_text
from src.sources.http import Sleep, get_json

NAME = "getonbrd"
BASE_URL = "https://www.getonbrd.com/api/v0"
PER_PAGE = 120  # the API silently caps larger values at 120
MAX_PAGES_PER_CATEGORY = 5  # ~290 jobs today in the largest category: 3 pages
MAX_RETRIES_ON_429 = 2  # its rate limit clears in seconds
# Said when the time limit stops the reading: what was not read stays unconfirmed, so its jobs
# are hidden (never shown unconfirmed) until a later call reads the rest.
OUT_OF_TIME = "stopped before reading every category, to answer in time; try again in a moment."
# Said when a category has more pages than the safety limit: it is not answered, so its jobs
# stay hidden until the limit is raised; the warning keeps that from happening in silence.
TOO_MANY_PAGES = (
    f"{{category}} has more than {MAX_PAGES_PER_CATEGORY * PER_PAGE} jobs, more than it reads; "
    "its jobs are hidden until that limit is raised."
)
RECORDINGS = FIXTURES_DIR / "getonbrd"  # one folder per category

# Get on Board files each job under one category. A target role asks for every tech category
# whose words it contains (as `normalized_words` writes them: lower case, no accents), and
# `programming` is always asked: developer roles of every kind are filed there. QA, for one,
# lives in `sysadmin-devops-qa`: 289 `programming` jobs held no QA title.
ALWAYS = "programming"
CATEGORY_WORDS: dict[str, frozenset[str]] = {
    "sysadmin-devops-qa": frozenset({
        "qa", "quality", "calidad", "tester", "testing", "test", "pruebas", "sdet", "devops",
        "sre", "sysadmin", "infrastructure", "infraestructura", "cloud", "platform",
    }),
    "data-science-analytics": frozenset({
        "data", "datos", "analyst", "analista", "analytics", "analitica", "bi", "etl",
        "scientist", "cientifico",
    }),
    "machine-learning-ai": frozenset({"ml", "mlops", "ai", "ia", "machine", "llm", "nlp"}),
    "mobile-developer": frozenset({"mobile", "movil", "android", "ios", "flutter", "native"}),
    "design-ux": frozenset({"ux", "ui", "design", "designer", "diseno", "disenador", "disenadora"}),
    "cybersecurity": frozenset({
        "security", "seguridad", "cybersecurity", "ciberseguridad", "pentest", "pentester",
        "appsec", "soc",
    }),
    "innovation-agile": frozenset({
        "scrum", "agile", "agilista", "product", "project", "proyecto", "proyectos", "owner",
    }),
    "technical-support": frozenset({"support", "soporte", "helpdesk"}),
}  # fmt: skip


def categories_for(target_roles: tuple[str, ...]) -> tuple[str, ...]:
    """The categories to ask for these roles: the ones the roles name first, `programming` last,
    so the safety limit on jobs per search trims the catch-all before the user's own field."""
    words = set().union(*(normalized_words(role) for role in target_roles))
    named = [category for category, names in CATEGORY_WORDS.items() if words & names]
    return (*named, ALWAYS)


# Same sections and order as the fixtures the eligibility labels were written on.
_SECTIONS = (
    "description_headline",
    "description",
    "projects",
    "functions",
    "desirable",
    "benefits",
)


def page_params(page: int, per_page: int = PER_PAGE) -> dict[str, str | int]:
    """Query string of one jobs page. `expand` adds the company's name, for "locally remote"
    jobs the names of the countries (`location_tenants`) or, when it names none, the regions
    (`location_regions`) the candidate must live in, and for hybrid and on-site jobs the cities
    of the office (`location_cities`)."""
    expand = '["company","location_tenants","location_regions","location_cities"]'
    return {"per_page": per_page, "page": page, "expand": expand}


def _dig(obj: Any, *keys: str) -> Any:
    for key in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj


def build_body(attributes: dict[str, Any]) -> str:
    blocks = []
    for section in _SECTIONS:
        text = html_to_text(str(attributes.get(section) or ""))
        if text:
            blocks.append(f"[{section}]\n{text}")
    return "\n\n".join(blocks)


# Get on Board's `remote_modality`, filled in by the employer. Both remote kinds are remote work;
# who may apply is a separate field (`declared_residence`). A value we do not know is "unknown".
_MODALITIES: dict[str, SourceModality] = {
    "fully_remote": "remote",
    "remote_local": "remote",
    "hybrid": "hybrid",
    "no_remote": "onsite",
}


def declared_residence(attributes: dict[str, Any]) -> str:
    """Who may apply to a remote job, as the employer declared it.

    "Fully remote" pages say "Candidates can reside anywhere in the world"; "Locally remote
    only" pages say "candidates must reside in" the countries listed in `location_tenants`, or,
    when it lists none, in the regions of `location_regions` ("Sudamérica, Centroamérica": 15
    of the 35 regional jobs in 8 live pages, 2026-12-17, named no country). "" when it is not
    declared, or when the names were not expanded.
    """
    modality = attributes.get("remote_modality")
    if modality == "fully_remote":
        return "anywhere"
    if modality != "remote_local":
        return ""
    return _names(attributes, "location_tenants") or _names(attributes, "location_regions")


def _names(attributes: dict[str, Any], field: str) -> str:
    """The expanded names of a list field, joined: "Chile, Argentina"; "" without names."""
    items = _dig(attributes, field, "data")
    names = [_dig(item, "attributes", "name") for item in items] if isinstance(items, list) else []
    return ", ".join(name for name in names if isinstance(name, str) and name)


def declared_salary(attributes: dict[str, Any]) -> str:
    """The pay range the employer declared, or "".

    Get on Board asks for gross pay in USD ("Get on Board uses gross salary (before legal
    deductions) in USD", its help pages); the API returns it per month: the 247 ranges of the
    721 recorded jobs run from 100 to 9,600 (median top 2,500), never an annual figure.
    """
    low, high = (attributes.get(key) for key in ("min_salary", "max_salary"))
    low = low if isinstance(low, int) and low > 0 else None
    high = high if isinstance(high, int) and high > 0 else None
    if low and high:
        amount = f"USD {low:,}" if low == high else f"USD {low:,}–{high:,}"
    elif low:
        amount = f"from USD {low:,}"
    elif high:
        amount = f"up to USD {high:,}"
    else:
        return ""
    return f"{amount} gross per month"


def declared_offices(attributes: dict[str, Any]) -> str:
    """Where the office of a hybrid or on-site job is, as the employer declared it: "Santiago,
    Chile; Valparaíso, Chile" (any of them). "" for remote jobs, or when no city was expanded.

    Measured on 2026-12-02: 215 of the 369 hybrid or on-site jobs declared in Santiago name no
    place of Santiago in their text, so this field is the only place where their office is.
    """
    if attributes.get("remote_modality") not in ("hybrid", "no_remote"):
        return ""
    cities = _dig(attributes, "location_cities", "data")
    if not isinstance(cities, list):
        return ""
    places = []
    for city in cities:
        name = _dig(city, "attributes", "name")
        country = _dig(city, "attributes", "country")
        if isinstance(name, str) and name:
            places.append(f"{name}, {country}" if isinstance(country, str) and country else name)
    return "; ".join(places)


# Get on Board's `modality` is how the person is hired, by id: its public list
# (`/api/v0/modalities`, read on 2026-12-17) names 1 full time, 2 part time, 3 freelance and
# 4 internship ("Práctica").
_EMPLOYMENT: dict[str, EmploymentType] = {
    "1": "full_time",
    "2": "part_time",
    "3": "freelance",
    "4": "internship",
}

# Perks whose id does not read as words once its underscores are spaces; the rest do ("flexible
# hours", "pet friendly"). The remote ones are left out: the work modality already says it.
_PERK_WORDS = {
    "vacation_over_legal": "more vacation days than the law requires",
    "parental_leave_over_legal": "more parental leave than the law requires",
    "vacation_on_birthday": "a day off on your birthday",
    "informal_dresscode": "informal dress code",
    "accessible": "accessible workplace",
}
_REMOTE_PERKS = frozenset({"remote_full", "remote_partial"})


# Get on Board's `seniority`, by id: its public list (`/api/v0/seniorities`, read on 2026-12-17)
# names 1 "Sin experiencia", 2 Junior, 3 Semi Senior, 4 Senior and 5 Expert. Read on the 721
# recorded jobs, it agrees with the years their text asks for (Semi Senior: 2 to 4 years;
# Junior: up to 2 or 3), and one company uses all of them: a choice, not a default.
_SENIORITY: dict[str, Seniority] = {
    "1": "intern",
    "2": "junior",
    "3": "mid",
    "4": "senior",
    "5": "staff",
}


def declared_seniority(attributes: dict[str, Any]) -> Seniority | None:
    return _SENIORITY.get(str(_dig(attributes, "seniority", "data", "id")))


def declared_employment(attributes: dict[str, Any]) -> EmploymentType:
    return _EMPLOYMENT.get(str(_dig(attributes, "modality", "data", "id")), "unknown")


def declared_details(attributes: dict[str, Any]) -> str:
    """What else the employer declares, as lines a question may quote: the perks of the job's
    form (362 of 721 recorded jobs; half of the flexible hours are said only there) and what
    the company says of itself on its profile (in the posting's own text in only 15 of 721).

    The profile's `projects` and `benefits` are left out: they are texts of other postings of
    the company ("Misión del cargo…", "Modelo de trabajo híbrido"), so they would answer for
    another job."""
    lines = []
    perks = attributes.get("perks")
    names = [
        _PERK_WORDS.get(perk, perk.replace("_", " "))
        for perk in (perks if isinstance(perks, list) else [])
        if isinstance(perk, str) and perk and perk not in _REMOTE_PERKS
    ]
    if names:
        lines.append("Perks: " + ", ".join(names))
    company = _dig(attributes, "company", "data", "attributes") or {}
    about = " ".join(
        html_to_text(str(company.get(field) or "")) for field in ("description", "long_description")
    )
    about = " ".join(about.split())
    if about:
        lines.append(f"About the company: {about}")
    return "\n".join(lines)


def normalize_modality(value: object) -> SourceModality:
    return _MODALITIES.get(value, "unknown") if isinstance(value, str) else "unknown"


def parse_job(item: Any) -> SourceJob | None:
    """Turn one API item into a `SourceJob`; None if it lacks what we cannot do without."""
    attributes = _dig(item, "attributes")
    external_id = _dig(item, "id")
    url = _dig(item, "links", "public_url")
    title = _dig(attributes, "title")
    if not (isinstance(external_id, str) and isinstance(url, str) and isinstance(title, str)):
        return None
    countries = attributes.get("countries")
    published = attributes.get("published_at")
    return SourceJob(
        source=NAME,
        external_id=external_id,
        title=title,
        company=str(_dig(attributes, "company", "data", "attributes", "name") or ""),
        url=url,
        apply_url=url,  # applicants apply on Get on Board's page: its terms say so
        location_text=", ".join(countries) if isinstance(countries, list) else "",
        body=build_body(attributes),
        language=str(attributes.get("lang") or ""),
        posted_at=datetime.fromtimestamp(published, UTC) if isinstance(published, int) else None,
        modality=normalize_modality(attributes.get("remote_modality")),
        residence_text=declared_residence(attributes),
        office_text=declared_offices(attributes),
        salary_text=declared_salary(attributes),
        employment_type=declared_employment(attributes),
        declared_seniority=declared_seniority(attributes),
        declared_details=declared_details(attributes),
    )


class GetOnBoardSource:
    """The live API, behind the query index: one request key per category.

    A category is asked at most once a day, whoever searches, and only one read in full (every
    page, none failed) counts as answered. That is what lets the server tell a job the API no
    longer returns (its category was read in full without it) from one it never asked about.
    So a due category is always read whole, whatever `max_jobs` says: one cut short would hide
    its jobs as if they were gone. The bound is `MAX_PAGES_PER_CATEGORY` (about twice the
    largest category), and a category past it says so.

    A fetch takes at most about `fetch_seconds` (plus one page already asked): no page starts
    after it, as no Google Jobs page starts after `GOOGLE_JOBS_DEPTH_SECONDS`. It runs while
    the user waits for a tool, and on a server many users share, a rate limit can make it slow.
    """

    name = NAME
    refresh_days = 1  # its terms: what is shown is refreshed at least every 24 hours...
    max_unseen_hours = 24  # ...and a job the API stops returning is gone within 24 hours

    def __init__(
        self,
        client: httpx.AsyncClient,
        fetch_seconds: float = math.inf,
        sleep: Sleep = asyncio.sleep,
        timer: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._fetch_seconds = fetch_seconds
        self._sleep = sleep
        self._timer = timer

    def request_keys(self, query: SourceQuery) -> list[str]:
        return list(categories_for(query.target_roles))

    async def fetch(
        self, query: SourceQuery, due: Mapping[str, SourceState | None] = EMPTY_DUE
    ) -> SourceResult:
        jobs: dict[str, SourceJob] = {}
        warnings: list[str] = []
        answered: dict[str, RequestAnswer] = {}
        deadline = self._timer() + self._fetch_seconds
        for category in due:
            found, whole = await self._fetch_category(category, jobs, warnings, deadline)
            if whole:
                answered[category] = RequestAnswer(found, {})
            elif self._timer() >= deadline:
                warnings.append(OUT_OF_TIME)
                break
        return SourceResult(list(jobs.values()), warnings, answered)

    async def _fetch_category(
        self,
        category: str,
        jobs: dict[str, SourceJob],
        warnings: list[str],
        deadline: float,
    ) -> tuple[tuple[str, ...], bool]:
        """The ids this category returned, and whether every one of its pages was read."""
        if category not in (ALWAYS, *CATEGORY_WORDS):  # a key from anywhere else: never asked
            warnings.append(f"unknown category {category!r}, skipped.")
            return (), False
        found: list[str] = []
        skipped = 0
        whole = False
        for page in range(1, MAX_PAGES_PER_CATEGORY + 1):
            if self._timer() >= deadline:
                break
            payload = await self._get_page(category, page, warnings, deadline)
            if payload is None:
                break
            items = payload.get("data")
            if not isinstance(items, list):  # an answer we cannot read proves nothing is gone
                warnings.append("unreadable answer, skipped.")
                break
            for item in items:
                job = parse_job(item)
                if job is None:
                    skipped += 1
                else:
                    jobs.setdefault(job.external_id, job)
                    found.append(job.external_id)
            total_pages = _dig(payload, "meta", "total_pages")
            if not items or (isinstance(total_pages, int) and page >= total_pages):
                whole = True
                break
            if not isinstance(total_pages, int):
                break
        else:
            warnings.append(TOO_MANY_PAGES.format(category=category))
        if skipped:
            warnings.append(f"{skipped} malformed job(s) skipped.")
        return tuple(found), whole

    async def _get_page(
        self, category: str, page: int, warnings: list[str], deadline: float
    ) -> dict[str, Any] | None:
        url = f"{BASE_URL}/categories/{category}/jobs"
        payload, warning = await get_json(
            self._client,
            url,
            page_params(page),
            retries_on_429=MAX_RETRIES_ON_429,
            sleep=self._sleep,
            time_left=lambda: deadline - self._timer(),
        )
        if warning:
            warnings.append(warning)
        return payload


def recorded_pages(directory: Path = RECORDINGS) -> list[Path]:
    """`page-1.json`, `page-2.json`... in page order (numeric, so page 10 comes after page 9)."""
    return sorted(directory.glob("page-*.json"), key=lambda path: int(path.stem.split("-")[1]))


class GetOnBoardReplay:
    """Demo mode: serves recorded pages instead of calling the API.

    It asks the same categories as the live source, each from its own folder (a category never
    recorded serves nothing). Pages are read in order and a job seen twice is kept once, as the
    live adapter does. Dates are moved forward so the newest recorded job reads as published
    now. Otherwise the freshness filter would, a month later, discard the whole demo.
    """

    name = NAME

    def __init__(self, directory: Path = RECORDINGS) -> None:
        self._directory = directory

    def _items(self, category: str) -> list[Any]:
        items: list[Any] = []
        for page in recorded_pages(self._directory / category):
            items.extend(json.loads(page.read_text(encoding="utf-8")).get("data", []))
        return items

    refresh_days = 0  # asked on every search, never indexed
    max_unseen_hours = 0  # recorded data: nothing to confirm

    def request_keys(self, query: SourceQuery) -> list[str]:
        return [ALL_KEY]

    async def fetch(
        self, query: SourceQuery, due: Mapping[str, SourceState | None] = EMPTY_DUE
    ) -> SourceResult:
        unique: dict[str, SourceJob] = {}
        items = [item for c in categories_for(query.target_roles) for item in self._items(c)]
        for item in items:
            job = parse_job(item)
            if job is not None:
                unique.setdefault(job.external_id, job)
        jobs = list(unique.values())
        dated = [job.posted_at for job in jobs if job.posted_at is not None]
        if dated:
            shift = clock.now() - max(dated)
            jobs = [
                replace(job, posted_at=job.posted_at + shift) if job.posted_at else job
                for job in jobs
            ]
        return SourceResult(jobs[: query.max_jobs])


SPEC = SourceSpec(
    name=NAME,
    label="Get on Board",  # its terms require crediting it by this name
    live=lambda context: GetOnBoardSource(
        context.client, fetch_seconds=context.settings.getonbrd_fetch_seconds
    ),
    replay=GetOnBoardReplay,
)
