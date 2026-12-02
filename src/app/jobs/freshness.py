"""Which stored jobs may still be shown: the ones their source confirmed recently enough.

A source with `max_unseen_hours` (Get on Board, by its terms) has its jobs shown only while it
returned them within that many hours. Before showing jobs, a tool refreshes the source's due
requests (`refresh_before_showing`), so a job still unconfirmed afterwards is one the source no
longer lists, or one it could not be asked about: either way, it is not shown.
"""

from datetime import datetime, timedelta

from src.sources.base import JobSource

# Source name -> the oldest `last_seen_at` that may still be shown.
Cutoffs = dict[str, datetime]


def unseen_cutoffs(sources: list[JobSource], now: datetime) -> Cutoffs:
    return {
        source.name: now - timedelta(hours=source.max_unseen_hours)
        for source in sources
        if source.max_unseen_hours > 0
    }


def still_listed(source: str, last_seen_at: datetime, cutoffs: Cutoffs) -> bool:
    cutoff = cutoffs.get(source)
    return cutoff is None or last_seen_at >= cutoff
