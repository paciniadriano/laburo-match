"""One job as the user sees it: the only shape a job is shown in, from `list_jobs`."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class JobCard(BaseModel):
    job_id: str  # the canonical id: what every other tool takes
    title: str
    company: str
    source: str  # shown to the user: some sources' terms require naming them
    # `filtered`: left out before screening (too old, office abroad...), with `reason` saying why.
    eligibility: Literal["eligible", "doubtful", "not_eligible", "filtered"]
    reason: str
    quotes: list[str] = []  # verbatim from the posting
    recruiter_questions: list[str] = []  # what to ask the employer when the verdict is doubtful
    # None when the posting asks for nothing the code can score, or the job was not matched.
    fit_band: Literal["high", "medium", "low"] | None = None
    fit_summary: str = ""  # "Meets 7 of 9 requirements; missing: Kubernetes (required)"
    badges: list[str] = []  # short notes that never change the verdict or the order
    apply_url: str  # the best route: the page where the user applies
    posted_at: datetime | None
    # Arrived with the user's latest search that brought new jobs (never on their first search).
    new: bool = False
