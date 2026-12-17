"""Google Jobs through SerpApi (paid per search, needs a key).

Reading what Google says about a posting, asking it for one market, and replaying recorded
answers. Everything Google-specific (`hl`, its location names, its "no results" answer) stays
in this file.
"""

import asyncio
import base64
import binascii
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import anyio
import httpx

from src.core import clock
from src.sources.base import (
    ALL_KEY,
    EMPTY_DUE,
    FIXTURES_DIR,
    EmploymentType,
    RequestAnswer,
    Reserve,
    SourceJob,
    SourceModality,
    SourceQuery,
    SourceResult,
    SourceSpec,
    SourceState,
)
from src.sources.http import get_json

NAME = "google_jobs"
RECORDINGS = FIXTURES_DIR / NAME

# "hace 27 días", "5 days ago", "17 hours ago": Google writes the age in the language of `hl`.
# A month is counted as 30 days: the text only says "2 months", so the day is a guess anyway.
_AGE = re.compile(
    r"^(?:hace\s+)?(?P<n>\d+)\s+(?P<unit>hora|horas|hour|hours|d[ií]a|d[ií]as|day|days"
    r"|semana|semanas|week|weeks|mes|meses|month|months)(?:\s+ago)?$",
    re.IGNORECASE,
)
_UNIT_DELTA = {
    "hora": timedelta(hours=1),
    "hour": timedelta(hours=1),
    "dia": timedelta(days=1),
    "day": timedelta(days=1),
    "semana": timedelta(weeks=1),
    "week": timedelta(weeks=1),
    "mes": timedelta(days=30),
    "month": timedelta(days=30),
}


def parse_posted_at(text: str | None) -> datetime | None:
    """The moment a posting was published, counted back from now; `None` when Google gave no
    age or one we do not understand. `None` never discards a job: an unknown age is not an old one.
    """
    if not text:
        return None
    match = _AGE.match(text.strip())
    if match is None:
        return None
    unit = match["unit"].lower().replace("í", "i")
    unit = "mes" if unit in ("mes", "meses") else unit.removesuffix("s")  # "mes" ends in "s"
    return clock.now() - int(match["n"]) * _UNIT_DELTA[unit]


def stable_external_id(job_id: str) -> str:
    """The posting's own id (`htidocid`), which is the same in every search that finds it.

    SerpApi's `job_id` is base64 JSON that also carries the search (`uule`, `gl`, `hl`, `fc`), so
    the same posting would get a different id in each search. If it cannot be decoded, the whole
    string is the best id left.
    """
    try:
        padded = job_id + "=" * (-len(job_id) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except binascii.Error, ValueError:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        return job_id
    htidocid = payload.get("htidocid") if isinstance(payload, dict) else None
    return htidocid if isinstance(htidocid, str) and htidocid else job_id


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def build_body(item: dict[str, Any]) -> str:
    """The description, then each of Google's highlight lists as a `[Title]` section, the layout
    the other source's bodies use so extraction reads both the same way."""
    blocks = [_text(item.get("description"))]
    highlights = item.get("job_highlights")
    for group in highlights if isinstance(highlights, list) else []:
        if not isinstance(group, dict):
            continue
        entries = group.get("items")
        lines = (
            [f"- {e.strip()}" for e in entries if isinstance(e, str) and e.strip()]
            if (isinstance(entries, list))
            else []
        )
        if lines and _text(group.get("title")):
            blocks.append(f"[{_text(group['title'])}]\n" + "\n".join(lines))
    return "\n\n".join(block for block in blocks if block)


# Google's `schedule_type`, in the words of the search's `hl` (71 of 73 recorded postings carry
# it: "Tiempo completo", "Full-time", "Contratista", "Pasantía"). Only the `es` and `en` words:
# a word not listed (another language) is "unknown", never a guess.
_EMPLOYMENT: dict[str, EmploymentType] = {
    "full-time": "full_time",
    "tiempo completo": "full_time",
    "part-time": "part_time",
    "medio tiempo": "part_time",
    "contractor": "freelance",
    "contratista": "freelance",
    "internship": "internship",
    "pasantía": "internship",
}


def declared_employment(extensions: dict[str, Any]) -> EmploymentType:
    return _EMPLOYMENT.get(_text(extensions.get("schedule_type")).casefold(), "unknown")


def best_apply_url(item: dict[str, Any]) -> str:
    """The first apply link Google lists, or "" when it lists none.

    Never reordered: Google groups other postings under one card (a dLocal job next to a
    JPMorgan Chase one), so a later link, even one naming the company, may be another opening.
    The first was the `via` portal's own link in all 53 recorded postings. The link is only
    shown to the user, never fetched.
    """
    options = item.get("apply_options")
    for option in options if isinstance(options, list) else []:
        if isinstance(option, dict) and _text(option.get("link")):
            return _text(option["link"])
    return ""


def parse_job(item: Any) -> SourceJob | None:
    """Turn one `jobs_results` entry into a `SourceJob`; None if it lacks what we cannot do
    without (a title, an id, or any link to send the applicant to).

    The posting's language stays unknown (""): Google does not state it, and `hl` is only the
    language of Google's own labels (a search with `hl=es` returned mostly English postings).
    """
    if not isinstance(item, dict):
        return None
    title, job_id = _text(item.get("title")), _text(item.get("job_id"))
    apply_url = best_apply_url(item)
    url = _text(item.get("source_link")) or _text(item.get("share_link")) or apply_url
    if not (title and job_id and url):
        return None
    extensions = item.get("detected_extensions")
    extensions = extensions if isinstance(extensions, dict) else {}
    # Google's `location: "Anywhere"` means anywhere in the searched country, so it is only a
    # place; who may apply stays unknown (`residence_text` empty) rather than "worldwide".
    modality: SourceModality = "remote" if extensions.get("work_from_home") is True else "unknown"
    return SourceJob(
        source=NAME,
        external_id=stable_external_id(job_id),
        title=title,
        company=_text(item.get("company_name")),
        url=url,
        apply_url=apply_url or url,
        location_text=_text(item.get("location")),
        body=build_body(item),
        language="",
        posted_at=parse_posted_at(_text(extensions.get("posted_at"))),
        modality=modality,
        # Google's own reading of the pay ("105K–120K a year"), kept as Google words it.
        salary_text=_text(extensions.get("salary")),
        employment_type=declared_employment(extensions),
    )


# --- reading an answer ----------------------------------------------------------------------

# SerpApi answers a search Google found nothing for with status "Success" and this `error`.
_NO_RESULTS = "hasn't returned any results"
_MAX_ERROR_CHARS = 120


def read_answer(payload: dict[str, Any]) -> tuple[list[SourceJob], str | None]:
    """The postings of one answer, and a warning when SerpApi refused the search.

    "No results" is an answer, not a failure: it is charged like a full one and means there is
    nothing new to show.
    """
    error = _text(payload.get("error"))
    if error and _NO_RESULTS not in error:
        return [], f"refused the search: {error[:_MAX_ERROR_CHARS]}"
    results = payload.get("jobs_results")
    jobs = [parse_job(item) for item in (results if isinstance(results, list) else [])]
    return [job for job in jobs if job is not None], None


PAGE_SIZE = 10  # Google Jobs never returns more per page


def next_page_token(payload: dict[str, Any]) -> str:
    """The token of the page after this one, "" when there is no point asking for it.

    A page that came short means Google has nothing more for the query, even when SerpApi still
    offers a token (a "last week" answer with 6 jobs did). Fullness is counted on the raw
    results, so a posting we could not read never stops the paging.
    """
    results = payload.get("jobs_results")
    pagination = payload.get("serpapi_pagination")
    if not isinstance(results, list) or len(results) < PAGE_SIZE:
        return ""
    return _text(pagination.get("next_page_token")) if isinstance(pagination, dict) else ""


def _unique(batches: list[list[SourceJob]], max_jobs: int) -> list[SourceJob]:
    """First appearance wins, so a posting several searches found is kept once."""
    unique: dict[str, SourceJob] = {}
    for batch in batches:
        for job in batch:
            unique.setdefault(job.external_id, job)
    return list(unique.values())[:max_jobs]


# --- asking Google --------------------------------------------------------------------------

SERPAPI_URL = "https://serpapi.com/search"

# Where Google Jobs can be asked, by the person's country: Google's own location name and the
# `hl` that market needs. `hl` must be the market's language: in Argentina the same query gave
# 10 jobs with `hl=es` and 0 with `hl=en`, and an empty answer costs a credit like a full one.
# Only markets asked in a measured language are listed; a country missing here skips Google
# Jobs (with a warning) instead of paying for guesses. Adding one is a row here plus a probe.
_SPANISH = {
    "AR": "Argentina",  # measured
    "BO": "Bolivia",
    "CL": "Chile",
    "CO": "Colombia",
    "CR": "Costa Rica",
    "DO": "Dominican Republic",
    "EC": "Ecuador",
    "SV": "El Salvador",
    "GT": "Guatemala",
    "HN": "Honduras",
    "MX": "Mexico",
    "NI": "Nicaragua",
    "PA": "Panama",
    "PY": "Paraguay",
    "PE": "Peru",
    "UY": "Uruguay",
    "VE": "Venezuela",
    "ES": "Spain",
}
MARKETS: dict[str, tuple[str, str]] = {
    **{code: (name, "es") for code, name in _SPANISH.items()},
    "US": ("United States", "en"),  # measured
    "BR": ("Brazil", "pt"),  # NOT measured yet: user decision to include it; probe before relying
}


def _same_query(role: str) -> str:
    """Spellings Google treats as one query (case, spacing, hyphens) become one: "Front-End
    Developer" and "frontend developer" share a request, and its answer, across users."""
    return " ".join(role.split()).casefold().replace("-", "")


def distinct_roles(roles: tuple[str, ...]) -> list[str]:
    """One query per distinct role, each in the spelling the user wrote first: Google already
    matches spellings and synonyms, so more would only spend credits. How many roles a search
    asks for is the plan's decision (`MAX_SEARCHED_ROLES`)."""
    seen: dict[str, str] = {}
    for role in roles:
        cleaned = " ".join(role.split())
        if cleaned:
            seen.setdefault(_same_query(cleaned), cleaned)
    return list(seen.values())


def build_request(role: str, country: str) -> dict[str, str]:
    """SerpApi parameters for one role in one market, without the key. The recording script
    uses this too, so one place knows how Google is asked."""
    location, hl = MARKETS[country]
    return {
        "engine": "google_jobs",
        "q": role,
        "location": location,
        "gl": country.lower(),
        "hl": hl,
    }


# --- the quota ------------------------------------------------------------------------------

ACCOUNT_URL = "https://serpapi.com/account.json"  # free: reading it spends no search
ACCOUNT_TIMEOUT_SECONDS = 10.0
COUNTER = "serpapi"  # the `usage_counters` row this source reserves from


@dataclass(frozen=True)
class Allowance:
    """How far the local counter may go in the plan's current period."""

    cap: int
    period: str  # the plan's renewal date: SerpApi renews on the sign-up day, not the 1st


def read_allowance(account: dict[str, Any], min_left: int) -> tuple[Allowance | None, str]:
    """What the Account API says this server may still spend, or why it may spend nothing.

    Only the plan's own searches count: `extra_credits` are bought with money, so the server
    never treats them as room. `min_left` stays unspent, which also absorbs searches running at
    the same time and any delay before the account shows a search.
    """
    left, per_month = account.get("plan_searches_left"), account.get("searches_per_month")
    renewal = _text(account.get("plan_renewal_date"))
    if not (type(left) is int and type(per_month) is int and renewal):
        return None, "could not check the search quota (unexpected answer); skipped."
    if left < min_left:
        return (
            None,
            f"only {left} searches left until {renewal} ({min_left} kept in reserve); skipped.",
        )
    return Allowance(cap=per_month - min_left, period=renewal), ""


async def check_quota(
    client: httpx.AsyncClient, api_key: str, min_left: int
) -> tuple[Allowance | None, str]:
    """Read the account once; `(None, warning)` when Google Jobs must not be asked now.

    An account that cannot be read skips Google rather than spending without knowing what is
    left: Get on Board still answers, so the search goes on.
    """
    account, warning = await get_json(
        client, ACCOUNT_URL, {"api_key": api_key}, timeout_seconds=ACCOUNT_TIMEOUT_SECONDS
    )
    if account is None:
        return None, f"could not check the search quota ({warning}); skipped."
    return read_allowance(account, min_left)


# --- keeping a query fresh -------------------------------------------------------------------

# A query is asked again after 6 days, so with regular searches the gap stays within the week
# that Google's "last week" filter covers (a 7-day refresh would land past it almost always).
REFRESH_DAYS = 6
# Past two weeks without a search, "last month" replaces "last week". Google's order ignores
# dates, so a month page is a random draw from 30 days and brings about gap/3 new jobs, while a
# week page brings that week's jobs (about 6 for Front-End in Argentina) and is never full. By
# that model the break-even is 18 days (3 x the weekly count); 14 is the user's choice, at most
# one job away from it, to be revisited with paging (4.7), where two month pages win earlier.
LONG_GAP_DAYS = 14
FULL_EVERY_DAYS = 30  # only a full fetch sees undated jobs (5 of 10 on a full page 1)
MAX_EMPTY_WEEKS = 2  # a stale token would look like "no new jobs": two in a row, ask in full

# Google's date filter in the language of `hl`: its name and the options used. Options are
# looked up inside that filter by name, because a week answer also lists the applied filter
# under the name "Última semana", whose option of that name removes it. A language not here
# gets no tokens, so it always fetches in full: slower to find new jobs, never wrong.
_DATE_FILTER = {
    "es": ("Fecha de publicación", {"week": "Última semana", "month": "Último mes"}),
    "en": ("Date posted", {"week": "Last week", "month": "Last month"}),
}


def request_key(role: str, country: str) -> str:
    """One key per query Google is asked, shared by every user who searches the same role in
    the same market: "frontend developer|AR|es"."""
    _, hl = MARKETS[country]
    return f"{_same_query(role)}|{country}|{hl}"


def date_tokens(answer: dict[str, Any], hl: str) -> dict[str, SourceState]:
    """The `q` and `uds` of the "last week" and "last month" options of the answer's date
    filter, under "week" and "month"; empty when the answer or the language has none."""
    if hl not in _DATE_FILTER or not isinstance(answer.get("filters"), list):
        return {}
    filter_name, option_names = _DATE_FILTER[hl]
    tokens: dict[str, SourceState] = {}
    for group in answer["filters"]:
        if not isinstance(group, dict) or group.get("name") != filter_name:
            continue
        options = group.get("options")
        for option in options if isinstance(options, list) else []:
            parameters = option.get("parameters") if isinstance(option, dict) else None
            if not isinstance(parameters, dict):
                continue
            q, uds = _text(parameters.get("q")), _text(parameters.get("uds"))
            for kind, name in option_names.items():
                if option.get("name") == name and q and uds:
                    tokens.setdefault(kind, {"q": q, "uds": uds})
    return tokens


def _days_since(iso: Any, now: datetime) -> float:
    """Days since a stored timestamp; a missing or unreadable one counts as very old."""
    try:
        return (now - datetime.fromisoformat(iso)) / timedelta(days=1)
    except TypeError, ValueError:
        return float("inf")


def plan_request(
    role: str, country: str, state: SourceState | None, now: datetime
) -> tuple[dict[str, str], bool]:
    """The parameters to ask for one key (without the API key), and whether it is date-filtered.

    "Last week" when its tokens are trustworthy, "last month" instead after a gap of over two
    weeks; in full the first time, every 30 days, after a gap of over 30 days, or after two
    empty answers in a row.
    """
    full = build_request(role, country)
    week = (state or {}).get("week")
    gap = _days_since((state or {}).get("fetched_at"), now)
    if (
        state is None
        or not isinstance(week, dict)
        or _days_since(state.get("last_full_at"), now) > FULL_EVERY_DAYS
        or gap > FULL_EVERY_DAYS
        or int(state.get("empty_incrementals", 0)) >= MAX_EMPTY_WEEKS
    ):
        return full, False
    month = state.get("month")
    tokens = month if gap > LONG_GAP_DAYS and isinstance(month, dict) else week
    return {**full, "q": str(tokens["q"]), "uds": str(tokens["uds"])}, True


def next_state(
    previous: SourceState | None,
    answer: dict[str, Any],
    hl: str,
    *,
    incremental: bool,
    found: int,
    now: datetime,
) -> SourceState:
    """What to remember after an answer. An empty answer carries no filters, so the previous
    tokens stay; empty answers are counted so a token that stopped working gets replaced by a
    full fetch."""
    previous = previous or {}
    tokens = date_tokens(answer, hl)
    empty_weeks = int(previous.get("empty_incrementals", 0)) + 1 if incremental and not found else 0
    return {
        "week": tokens.get("week") or previous.get("week"),
        "month": tokens.get("month") or previous.get("month"),
        "fetched_at": now.isoformat(),
        "last_full_at": previous.get("last_full_at") if incremental else now.isoformat(),
        "empty_incrementals": empty_weeks,
    }


# --- the live source ------------------------------------------------------------------------


class GoogleJobsSource:
    """Live: one SerpApi search per distinct target role that is due, all in parallel.

    Behind the query index: each role in a market is a request key, asked at most every
    `REFRESH_DAYS`; its state keeps Google's "last week" tokens. Before asking, it reads the
    account once (free) and reserves each search on the local counter, so concurrent searches
    can never pass the plan together.
    """

    name = NAME
    refresh_days = REFRESH_DAYS
    max_unseen_hours = 0  # its jobs leave by the profile's max age

    def __init__(
        self,
        client: httpx.AsyncClient,
        api_key: str,
        reserve: Reserve,
        min_left: int,
        *,
        max_pages: int,
        timeout_seconds: float,
        depth_seconds: float,
    ) -> None:
        """Paging and time limits come from the settings (`GOOGLE_JOBS_*`). A role pages while
        its last page came full, up to `max_pages` (each one a paid search; three hold
        Front-End in Argentina with a page to spare, and a larger pool is only a
        relevance-ordered slice past it). Pages of one role come one after another, each
        needing the previous token, so none starts after `depth_seconds`: a slow Google must
        not eat the whole tool call. Roles are asked in parallel, so a slow answer costs at most
        `timeout_seconds`."""
        self._client = client
        self._api_key = api_key
        self._reserve = reserve
        self._min_left = min_left
        self._max_pages = max_pages
        self._timeout_seconds = timeout_seconds
        self._depth_seconds = depth_seconds

    def request_keys(self, query: SourceQuery) -> list[str]:
        if query.country not in MARKETS:
            return []
        return [request_key(role, query.country) for role in distinct_roles(query.target_roles)]

    async def fetch(
        self, query: SourceQuery, due: Mapping[str, SourceState | None] = EMPTY_DUE
    ) -> SourceResult:
        if query.country not in MARKETS:
            return SourceResult([], ["is not available for your country yet."])
        roles = {
            request_key(role, query.country): role for role in distinct_roles(query.target_roles)
        }
        if not roles:
            return SourceResult([], ["needs a target role to search for."])
        asked = [(key, roles[key], state) for key, state in due.items() if key in roles]
        if not asked:
            return SourceResult([])
        allowance, warning = await check_quota(self._client, self._api_key, self._min_left)
        if allowance is None:
            return SourceResult([], [warning])
        answers = await asyncio.gather(
            *(self._search(role, query.country, state, allowance) for _, role, state in asked)
        )
        warnings = [warning for _, warning, _ in answers if warning]
        answered = {
            key: answer
            for (key, _, _), (_, _, answer) in zip(asked, answers, strict=True)
            if answer is not None
        }
        batches = [jobs for jobs, _, _ in answers]
        return SourceResult(_unique(batches, query.max_jobs), warnings, answered)

    async def _search(
        self, role: str, country: str, state: SourceState | None, allowance: Allowance
    ) -> tuple[list[SourceJob], str | None, RequestAnswer | None]:
        """Page 1 of one role, then its next pages while Google still has full ones.

        Its `RequestAnswer` only when page 1 really answered, so a failure leaves the key due
        for the next search. A later page that fails ends the paging with a warning but keeps
        what came: the key was answered, just not as deeply.
        """
        started = anyio.current_time()
        now = clock.now()
        params, incremental = plan_request(role, country, state, now)
        first, jobs, warning = await self._ask(params, allowance)
        if first is None:
            return [], f"{role!r}: {warning}", None

        token, page, problem = next_page_token(first), 1, None
        while (
            token
            and page < self._max_pages
            and anyio.current_time() - started < self._depth_seconds
        ):
            page += 1
            payload, more, warning = await self._ask(
                {**params, "next_page_token": token}, allowance
            )
            if payload is None:
                problem = f"{role!r} page {page}: {warning}"
                break
            jobs += more
            token = next_page_token(payload)

        jobs = _unique([jobs], len(jobs))
        _, hl = MARKETS[country]
        new_state = next_state(state, first, hl, incremental=incremental, found=len(jobs), now=now)
        return jobs, problem, RequestAnswer(tuple(job.external_id for job in jobs), new_state)

    async def _ask(
        self, params: dict[str, str], allowance: Allowance
    ) -> tuple[dict[str, Any] | None, list[SourceJob], str | None]:
        """One search, reserved on the counter first (every page costs one): the answer and its
        postings, or no answer and why."""
        if not await self._reserve(COUNTER, allowance.cap, allowance.period):
            return None, [], "search limit for this period reached; skipped."
        payload, warning = await get_json(
            self._client,
            SERPAPI_URL,
            {**params, "api_key": self._api_key},
            timeout_seconds=self._timeout_seconds,  # no retry on 429: the quota is spent
        )
        if payload is None:
            return None, [], warning
        jobs, warning = read_answer(payload)
        return (None, [], warning) if warning else (payload, jobs, None)


# --- replaying the recordings ---------------------------------------------------------------


def recorded_searches(directory: Path = RECORDINGS) -> list[Path]:
    """Every recorded answer, in a stable order (page 2 of a search follows its page 1)."""
    return sorted(directory.glob("search-*.json"))


class GoogleJobsReplay:
    """Demo mode: serves the recorded searches instead of calling SerpApi.

    It ignores the query, as the Get on Board replay does: the recordings are a few searches,
    not an index. A posting found by several searches is kept once. Ages are read from the
    recorded text relative to today, so no date is shifted here. An empty answer (Google found
    nothing) simply adds no jobs.
    """

    name = NAME

    def __init__(self, recorded: list[Path]) -> None:
        self._batches = [
            read_answer(json.loads(path.read_text(encoding="utf-8")))[0] for path in recorded
        ]

    refresh_days = 0  # asked on every search, never indexed
    max_unseen_hours = 0  # recorded data: nothing to confirm

    def request_keys(self, query: SourceQuery) -> list[str]:
        return [ALL_KEY]

    async def fetch(
        self, query: SourceQuery, due: Mapping[str, SourceState | None] = EMPTY_DUE
    ) -> SourceResult:
        return SourceResult(_unique(self._batches, query.max_jobs))


SPEC = SourceSpec(
    name=NAME,
    label="Google Jobs",
    live=lambda context: GoogleJobsSource(
        context.client,
        context.settings.serpapi_api_key.get_secret_value(),
        context.reserve,
        context.settings.serpapi_min_searches_left,
        max_pages=context.settings.google_jobs_max_pages,
        timeout_seconds=context.settings.google_jobs_timeout_seconds,
        depth_seconds=context.settings.google_jobs_depth_seconds,
    ),
    replay=lambda: GoogleJobsReplay(recorded_searches()),
    key_setting="serpapi_api_key",
)
