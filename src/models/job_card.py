"""One job as the user sees it: the only shape a job is shown in, from `list_jobs`."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from src.models.decisions import DecisionStatus


class JobCard(BaseModel):
    job_id: str  # the canonical id: what every other tool takes
    title: str
    company: str = ""
    source: str  # shown to the user: some sources' terms require naming them
    # `filtered`: left out before screening (too old, office abroad...), with `reason` saying why.
    # None: no verdict to show (the source no longer lists the job, or it was never judged).
    eligibility: Literal["eligible", "doubtful", "not_eligible", "filtered"] | None = None
    reason: str = ""
    quotes: list[str] = []  # verbatim from the posting
    recruiter_questions: list[str] = []  # what to ask the employer when the verdict is doubtful
    # None when the posting asks for nothing the code can score, or the job was not matched.
    fit_band: Literal["high", "medium", "low"] | None = None
    fit_summary: str = ""  # "Meets 7 of 9 requirements; missing: Kubernetes (required)"
    badges: list[str] = []  # short notes that never change the verdict or the order
    apply_url: str = ""  # the best route: the page where the user applies
    # The site that link goes to ("jobleads.com"), read from the link: Google Jobs sends most
    # postings to sites that repost them, and a link shows no address in a chat.
    apply_site: str = ""
    posted_at: datetime | None = None
    # Arrived with the user's latest search that brought new jobs (never on their first search).
    new: bool = False
    decision: DecisionStatus | None = None  # what the user did with it, if anything
    # In a decision list: the source stopped listing it, so only the title is shown.
    no_longer_listed: bool = False
