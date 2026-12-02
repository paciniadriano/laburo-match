"""A job source that returns what the test gives it and records what it was asked."""

from collections.abc import Mapping

from src.sources.base import (
    EMPTY_DUE,
    RequestAnswer,
    SourceJob,
    SourceQuery,
    SourceResult,
    SourceState,
)


class FakeSource:
    def __init__(
        self, jobs: list[SourceJob], warnings: list[str] | None = None, name: str = "getonbrd"
    ) -> None:
        self.name = name
        self.jobs = jobs
        self.warnings = warnings or []
        self.queries: list[SourceQuery] = []

    refresh_days = 0
    max_unseen_hours = 0

    def request_keys(self, query: SourceQuery) -> list[str]:
        return ["all"]

    async def fetch(
        self, query: SourceQuery, due: Mapping[str, SourceState | None] = EMPTY_DUE
    ) -> SourceResult:
        self.queries.append(query)
        return SourceResult(list(self.jobs), list(self.warnings))


class ExplodingSource:
    """A source that breaks its own contract by raising instead of returning a warning."""

    name = "explosive"
    refresh_days = 0
    max_unseen_hours = 0

    def request_keys(self, query: SourceQuery) -> list[str]:
        return ["all"]

    async def fetch(
        self, query: SourceQuery, due: Mapping[str, SourceState | None] = EMPTY_DUE
    ) -> SourceResult:
        raise RuntimeError("boom")


class IndexedFakeSource:
    """A source behind the query index: fixed request keys, and a counter as its own state.

    It records the `due` mapping of every call, so a test sees which keys the pipeline asked for
    and which state it handed back. Keys in `failing` answer with a warning and no answer.
    """

    def __init__(
        self,
        jobs_by_key: dict[str, list[SourceJob]],
        refresh_days: int = 7,
        name: str = "getonbrd",
        failing: frozenset[str] = frozenset(),
        max_unseen_hours: int = 0,
    ) -> None:
        self.name = name
        self.refresh_days = refresh_days
        self.max_unseen_hours = max_unseen_hours
        self.jobs_by_key = jobs_by_key
        self.failing = failing
        self.calls: list[dict[str, SourceState | None]] = []

    def request_keys(self, query: SourceQuery) -> list[str]:
        return list(self.jobs_by_key)

    async def fetch(
        self, query: SourceQuery, due: Mapping[str, SourceState | None] = EMPTY_DUE
    ) -> SourceResult:
        self.calls.append(dict(due))
        jobs: list[SourceJob] = []
        answered: dict[str, RequestAnswer] = {}
        warnings: list[str] = []
        for key, state in due.items():
            if key in self.failing:
                warnings.append(f"{key} failed.")
                continue
            found = self.jobs_by_key[key]
            jobs.extend(found)
            fetches = int((state or {}).get("fetches", 0)) + 1
            answered[key] = RequestAnswer(tuple(j.external_id for j in found), {"fetches": fetches})
        return SourceResult(jobs, warnings, answered)
