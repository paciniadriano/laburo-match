"""What every job source has to provide, and the normalized job it returns."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, Protocol

import httpx

from src.config.settings import Settings
from src.core.text import visible_text
from src.models.profile import Seniority

# Each source keeps its recorded answers in its own folder here, in its own layout.
FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "sources"

SourceModality = Literal["remote", "hybrid", "onsite", "unknown"]
# How the person is hired, as the source declares it; "unknown" when it does not say.
EmploymentType = Literal["full_time", "part_time", "freelance", "internship", "unknown"]


@dataclass(frozen=True)
class SourceJob:
    """A posting in the shape of our `jobs` table, whichever source it came from."""

    source: str  # "getonbrd", "google_jobs"
    external_id: str  # the source's own id, unique per source
    title: str
    company: str
    url: str  # the posting's public page: also the attribution link the source's terms require
    apply_url: str
    location_text: str  # as the source states it: "Remote", "Chile"...
    body: str  # posting text as plain text, in sections
    language: str  # ISO 639-1
    posted_at: datetime | None
    # Where the work happens, as the source declares it (not read from the text). "unknown"
    # when the source does not say: never a reason to discard.
    modality: SourceModality = "unknown"
    # Who may apply to a remote job, as the source declares it: "anywhere" (any country in the
    # world, never "anywhere in one country"), "Chile, Argentina", or "" when it does not say.
    # It opens or rules out jobs, so only an explicit statement of the source may fill it.
    residence_text: str = ""
    # Where the office of a hybrid or on-site job is, as the source declares it: "Santiago,
    # Chile; Valparaíso, Chile" (any of them), or "" when it does not say. Code resolves it.
    office_text: str = ""
    # The pay, as the source declares it in its own fields (never read from the text), or "".
    salary_text: str = ""
    employment_type: EmploymentType = "unknown"
    # The level the source declares on its form, in the profile's levels, or None when it
    # declares none. Each adapter maps its own scale; a title's level words still come first.
    declared_seniority: Seniority | None = None
    # Anything else the source declares that a person may ask about, one "Label: value" line
    # each, written by the adapter in its own words ("Perks: flexible hours, pet friendly",
    # "About the company: …"). No code reads them: questions about a job quote them, so a
    # source adds what it has without changing anything else.
    declared_details: str = ""

    def __post_init__(self) -> None:
        """Every text a source gives is kept as a person sees it: format and control
        characters (zero-width, Unicode tags) are invisible on the page but a model reads
        them, so they could carry instructions no one sees. Pasted postings get the same
        cleaning (`clean_pasted_text`); here it covers every source, present and future."""
        for name in _TEXT_FIELDS:
            object.__setattr__(self, name, visible_text(getattr(self, name)))


_TEXT_FIELDS = (
    "title", "company", "location_text", "body", "residence_text", "office_text", "salary_text",
    "declared_details",
)  # fmt: skip


@dataclass(frozen=True)
class SourceQuery:
    """What the person looks for, in no source's vocabulary.

    Each adapter translates it to its own API (Get on Board: categories; Google Jobs: a text
    query and a country code), so the search never needs to know how a source is asked.
    """

    max_jobs: int  # a bound for sources that page by relevance; Get on Board reads all
    target_roles: tuple[str, ...] = ()
    country: str = ""  # ISO 3166-1 alpha-2 of the person's residence, "" when unknown
    accepted_modalities: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceResult:
    jobs: list[SourceJob]
    # A failing source never fails the search: it explains itself here and returns what it got.
    # Messages say what happened, not which source: the search adds the source's label.
    warnings: list[str] = field(default_factory=list)
    # Only sources behind the query index fill this: for each request key that was answered,
    # what it found and the state to hand back next time. A key that failed is left out, so it
    # is not marked fresh and the next search asks it again.
    answered: dict[str, RequestAnswer] = field(default_factory=dict)


# A source's own memory of one request (Google Jobs keeps its date-filter tokens here). Only the
# source reads it; the index stores it as JSON without looking inside.
SourceState = dict[str, Any]
EMPTY_DUE: Mapping[str, SourceState | None] = MappingProxyType({})
ALL_KEY = "all"  # the one request of a source that always fetches the same listing


@dataclass(frozen=True)
class RequestAnswer:
    external_ids: tuple[str, ...]  # the jobs this request returned, by the source's own id
    state: SourceState


class JobSource(Protocol):
    name: str
    # How many days an answer stays good. 0 = asked on every search and never indexed (a free
    # source, and every replay: a demo must neither read nor write the shared index).
    refresh_days: int
    # How long one of its jobs may be shown without the source confirming it again. 0 = no
    # limit (it leaves by age). Get on Board's terms set 24: before showing its jobs, a tool
    # refreshes the requests that are due, and a job still unconfirmed after that is not shown.
    max_unseen_hours: int

    def request_keys(self, query: SourceQuery) -> list[str]:
        """The requests this query becomes, each named by a key the source builds itself (the
        same query from two users gives the same keys, so they share one answer)."""
        ...

    async def fetch(
        self, query: SourceQuery, due: Mapping[str, SourceState | None] = EMPTY_DUE
    ) -> SourceResult:
        """Ask only the `due` keys, each with its previous state (None = never asked). A
        source with `refresh_days == 0` gets every key and may ignore the argument."""
        ...


# Takes one unit of a capped resource: (counter name, cap, period) -> was there room? The server
# binds it to the database; a source only calls it, so it never holds a session or writes SQL.
Reserve = Callable[[str, int, str], Awaitable[bool]]


@dataclass(frozen=True)
class SourceContext:
    """Everything a live source may use, handed in when the server starts: the shared HTTP
    client, the settings (where its own key lives) and a way to reserve paid quota before each
    request. Passing it in keeps sources free of the database and easy to test with fakes."""

    client: httpx.AsyncClient
    settings: Settings
    reserve: Reserve


@dataclass(frozen=True)
class SourceSpec:
    """Everything the rest of the server knows about one source. Each adapter declares its own
    `SPEC` next to its code, so a source is defined in one file."""

    name: str  # the value stored in `jobs.source`
    label: str  # how people see it; some sources' terms require showing it as the origin
    live: Callable[[SourceContext], JobSource]  # talks to the real API
    replay: Callable[[], JobSource]  # serves recorded fixtures: free, offline, deterministic
    # Name of the `Settings` field holding this source's API key, "" when it needs none. A
    # source with a key is live only when that key is set: it is the one that may cost money.
    key_setting: str = ""
