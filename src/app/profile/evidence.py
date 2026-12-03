"""Pure helpers for evidence items: years, computed when needed, and the content hash.

Years are never stored. A skill rests on the jobs, studies and projects in its `based_on`; its
years come from the periods those jobs have *now*, so correcting a job ("I left in 2015")
corrects every skill used there, and a confirmed ongoing job keeps growing with time. A stored
copy would go stale on both counts.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import date

from src.db.models import Evidence

StoredPeriods = Sequence[Sequence[str | None]]  # [[start, end or None], ...] as ISO dates


def resolve_periods(
    periods: StoredPeriods, counted_until: date | None, today: date
) -> list[tuple[date, date]]:
    """Closed intervals. An open period ends at `counted_until` while the user has not
    confirmed it (an old CV's "present"), and at today once they have. Nothing counts past
    today."""
    resolved: list[tuple[date, date]] = []
    for start, end in periods:
        if start is None:
            continue
        begin = date.fromisoformat(start)
        finish = date.fromisoformat(end) if end else (counted_until or today)
        finish = min(finish, today)
        if begin < finish:
            resolved.append((begin, finish))
    return resolved


def union_years(intervals: Sequence[tuple[date, date]]) -> float:
    """Years covered by the intervals, counting overlapping time once.

    A skill used in two jobs that overlap for a year is not worth two extra years of experience.
    """
    merged: list[list[date]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    days = sum((end - start).days for start, end in merged)
    return round(days / 365.25, 2)


def intervals_of(
    item: Evidence, by_label: Mapping[str, Evidence], today: date
) -> list[tuple[date, date]]:
    """An item's own periods plus those of the active jobs it rests on.

    Only paid jobs add years: a study or project in `based_on` proves the skill, not years of
    professional experience."""
    periods = resolve_periods(item.periods, item.counted_until, today)
    for label in item.based_on:
        source = by_label.get(label)
        if source is not None and source.active and source.kind == "experience":
            periods += resolve_periods(source.periods, source.counted_until, today)
    return periods


def years_of(item: Evidence, by_label: Mapping[str, Evidence], today: date) -> float | None:
    """Years of an item (see `intervals_of`); None when there is no dated period at all."""
    periods = intervals_of(item, by_label, today)
    return union_years(periods) if periods else None


def evidence_set_hash(items: Sequence[Evidence]) -> str:
    """Fingerprint of the user's active evidence as a whole: any item added, edited or
    deactivated changes it; the order items are read in does not.

    It joins the fingerprint of the profile a job was judged with (`screening_hash`), so a
    corrected CV makes the next search judge the jobs again with the new fit."""
    pairs = sorted((item.label, item.content_hash) for item in items if item.active)
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()


def content_hash(
    *,
    kind: str,
    name: str,
    strength: str,
    periods: StoredPeriods,
    quote: str,
    based_on: Sequence[str] = (),
    counted_until: date | None = None,
    cefr: str | None = None,
    education_level: str | None = None,
    education_status: str | None = None,
) -> str:
    """Fingerprint of everything stored on the item that can change a match result.

    Cached links record the hash of the evidence they used; a different hash means the link
    must be recomputed. A skill's years also depend on the items in `based_on`, so a cache
    must check those too (see the matching open points in `specs/system.md` §11.4).
    """
    payload = {
        "kind": kind,
        "name": name,
        "strength": strength,
        "periods": [list(period) for period in periods],
        "quote": quote,
        "based_on": list(based_on),
        "counted_until": counted_until.isoformat() if counted_until else None,
        "cefr": cefr,  # a language level decides language requirements
        # A degree requirement is met by level and completion, so both change a match.
        "education_level": education_level,
        "education_status": education_status,
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
