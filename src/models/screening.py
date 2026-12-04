"""Typed result of the `screen_batch` tool."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class JobCard(BaseModel):
    job_id: str  # the canonical id: what every other tool takes
    title: str
    company: str
    source: str  # shown to the user: some sources' terms require naming them
    eligibility: Literal["eligible", "doubtful"]
    reason: str
    quotes: list[str]  # verbatim from the posting
    recruiter_questions: list[str]  # what to ask the employer when the verdict is doubtful
    # None when the posting asks for nothing the code can score.
    fit_band: Literal["high", "medium", "low"] | None = None
    fit_summary: str = ""  # "Meets 7 of 9 requirements; missing: Kubernetes (required)"
    badges: list[str] = []  # short notes that never change the verdict or the order
    apply_url: str  # the best route: the page where the user applies
    posted_at: datetime | None


GapKind = Literal["missing", "listed_only"]


class CommonGap(BaseModel):
    """Something several of the user's open jobs ask for that the CV does not show, or only
    lists while the jobs ask a level of it."""

    item: str  # "Kubernetes"
    kind: GapKind  # not in the CV at all, or only listed
    asked_in: int  # open jobs of this search that ask for it
    question: str  # ready to ask; the answer goes to `update_profile` as evidence


class ScreenBatchResult(BaseModel):
    """Every call returns the best jobs judged so far; `partial` while some are not checked yet.

    A call is one round of about `SCREEN_ROUND_SECONDS`, so the user sees results within the
    wait they accept instead of after the whole run.
    """

    status: Literal["partial", "done"]
    processed: int  # jobs that got a verdict
    failed: int  # jobs that could not be processed after a retry
    remaining: int  # jobs not checked yet; another call checks the next ones
    next_step_hint: str
    shortlist: list[JobCard] = []
    eligible_total: int = 0
    doubtful_total: int = 0
    discarded: dict[str, int] = {}  # by reason, including "not_eligible"
    profile_questions: list[str] = []  # aggregated: asked once, not job by job
    common_gaps: list[CommonGap] = []  # asked once, with the profile questions
    # Open jobs no earlier search of this user had judged; None on the user's first search.
    new_since_last_search: int | None = None
    disclaimer: str = ""
