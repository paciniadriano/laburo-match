"""Whether a job is past the profile's maximum age: one rule for searching and for listing.

The search prefilter applies it to the jobs it brings; `list_jobs` applies it again to the jobs
already judged, since someone who searches every day keeps listing for months and a job judged
on day one ages like any other. Shared by two domains, so it lives in `core/`.
"""

from datetime import datetime, timedelta


def too_old(
    posted_at: datetime | None, first_seen_at: datetime | None, now: datetime, max_age_days: int
) -> bool:
    """A job with no date is at least as old as when we first saw it: that is a floor, not a
    guess. One we have just met is always kept: missing information never discards a job."""
    published_by = posted_at or first_seen_at
    return published_by is not None and now - published_by > timedelta(days=max_age_days)
