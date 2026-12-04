"""Typed result of the `list_jobs` tool: the one view of the user's jobs."""

from typing import Literal

from pydantic import BaseModel

from src.models.job_card import JobCard

ListStatus = Literal["all", "filtered"]


class ListJobsResult(BaseModel):
    status: ListStatus
    items: list[JobCard]
    total: int  # jobs in this status, across all pages
    new_total: int = 0  # cards marked new across all pages (`all` only)
    offset: int
    has_more: bool
    next_step_hint: str
    disclaimer: str
