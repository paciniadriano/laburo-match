"""What a search tells the person about the roles it did not ask a source for.

A source asked less often than daily (Google Jobs: every 6 days per role, since few of its
postings change from one day to the next and each request spends a paid search) is skipped for
a role it answered recently, and the jobs it found then are served from the index. Without a
word, the person sees no new jobs from it and cannot tell a quiet market from a source that was
not asked. The note names each role with the day it was last asked and the day it is asked
again; a role asked in this search needs no explanation, and a source asked every day (Get on
Board) is named only as the comparison.

Roles are found back from the keys through the source's own `request_keys`, one role at a time,
so nothing about how a source builds its keys leaks here; a key no single role builds (a
category two roles share) is not named.
"""

from dataclasses import replace
from datetime import datetime, timedelta

from src.app.search.index import RequestPlan
from src.sources.base import JobSource, SourceQuery
from src.sources.registry import source_label


def not_asked_notes(
    sources: list[JobSource], plans: list[RequestPlan], query: SourceQuery
) -> list[str]:
    daily = [source_label(s.name) for s in sources if s.refresh_days == 1]
    notes: list[str] = []
    for source, plan in zip(sources, plans, strict=True):
        if source.refresh_days <= 1 or not plan.last_asked:
            continue
        skipped = [
            f"{role} (last asked {_day(asked)}, next from "
            f"{_day(asked + timedelta(days=source.refresh_days))})"
            for role, key in _key_per_role(source, query)
            if (asked := plan.last_asked.get(key)) is not None
        ]
        if not skipped:
            continue
        others = f" ({', '.join(daily)}: every day)" if daily else ""
        notes.append(
            f"{source_label(source.name)} is asked once every {source.refresh_days} days per "
            f"role, since few of its postings change from one day to the next{others}. "
            f"Not asked in this search: {', '.join(skipped)}. The jobs found then are included."
        )
    return notes


def _key_per_role(source: JobSource, query: SourceQuery) -> list[tuple[str, str]]:
    """Each role with the one key the source builds for it alone, in the person's order."""
    pairs: list[tuple[str, str]] = []
    for role in query.target_roles:
        keys = source.request_keys(replace(query, target_roles=(role,)))
        if len(keys) == 1:
            pairs.append((role, keys[0]))
    return pairs


def _day(moment: datetime) -> str:
    return f"{moment.day} {moment:%b}"
