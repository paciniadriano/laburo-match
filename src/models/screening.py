"""Typed result of the `screen_batch` tool."""

from typing import Literal

from pydantic import BaseModel

GapKind = Literal["missing", "listed_only"]


class CommonGap(BaseModel):
    """Something several of the user's open jobs ask for that the CV does not show, or only
    lists while the jobs ask a level of it."""

    item: str  # "Kubernetes"
    kind: GapKind  # not in the CV at all, or only listed
    asked_in: int  # open jobs of this search that ask for it
    question: str  # ready to ask; the answer goes to `update_profile` as evidence


class ScreenBatchResult(BaseModel):
    """What one round judged: totals, discards and the questions to ask; `partial` while some
    jobs are not analyzed yet, and the host calls again at once. It shows no jobs: `list_jobs`
    does, so the questions can come first and the user never reads cards their answers are
    about to change.

    A call is one round of about `SCREEN_ROUND_SECONDS`, so the user hears back within the
    wait they accept instead of after the whole run.
    """

    status: Literal["partial", "done"]
    processed: int  # jobs that got a verdict
    failed: int  # jobs that could not be processed after a retry
    remaining: int  # jobs not analyzed yet; the host calls again until none remain
    next_step_hint: str
    eligible_total: int = 0
    doubtful_total: int = 0
    discarded: dict[str, int] = {}  # by reason, including "not_eligible"
    # Once every job is analyzed: one sentence per reason, most jobs first, with the profile's
    # values and, where the profile can change it, the exact words that change it.
    discard_reasons: list[str] = []
    profile_questions: list[str] = []  # aggregated: asked once, not job by job
    common_gaps: list[CommonGap] = []  # asked once, with the profile questions
    # Of this search's jobs, the ones judged before with another profile: not new to the user.
    judged_again: int = 0
    disclaimer: str = ""
    # The decision list this run judged again with today's profile ("saved"); "" for a search,
    # whose totals and questions are the ones above.
    list_status: str = ""
