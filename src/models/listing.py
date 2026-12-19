"""Typed result of the `list_jobs` tool: the one view of the user's jobs."""

from typing import Literal

from pydantic import BaseModel

from src.models.job_card import JobCard

# `to_review`: jobs the user may apply to and has not decided on. `filtered`: jobs left out
# automatically, not decided on either. The others: the user's own decisions. Every job is in
# exactly one list.
ListStatus = Literal["to_review", "saved", "applied", "archived", "filtered"]


class ListJobsResult(BaseModel):
    status: ListStatus
    items: list[JobCard]
    total: int  # jobs in this status, across all pages
    new_total: int = 0  # cards marked new across all pages (`to_review` only)
    first_number: int  # the number of the first card: 11 on the page after 1-10
    has_more: bool
    next_after: str  # pass it as `after` for the next page; "" on the last one
    next_step_hint: str
    disclaimer: str
    # A decision list asked for with jobs judged with another profile: no cards yet, the host
    # analyzes this run with screen_batch and lists again. "" when the list is shown.
    run_id: str = ""
