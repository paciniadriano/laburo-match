"""Typed result of the `search_jobs` tool."""

from pydantic import BaseModel


class SearchSummary(BaseModel):
    run_id: str
    fetched: int  # distinct jobs the sources returned
    by_source: dict[str, int]
    already_seen: int  # skipped: this user already judged them in an earlier search
    carried_over: int  # in to_screen: an earlier search left them unscreened
    discarded: dict[str, int]  # by reason, e.g. {"too_old": 4}
    to_screen: int  # jobs waiting for `screen_batch`
    # In to_screen: judged before with another profile (the user changed it), so not new.
    judged_again: int = 0
    over_cap: int  # new jobs left for a later search
    plan_summary: str
    warnings: list[str]
    # Why a source was not asked for some roles in this search, with when it will be.
    source_notes: list[str] = []
    next_step_hint: str
