"""Typed result of the `explain_match` tool: everything behind one card."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from src.models.job_facts import Necessity
from src.models.matching import Level


class RequirementRow(BaseModel):
    requirement: str  # in English, as extracted
    quote: str  # verbatim from the posting; "" when it could not be verified
    necessity: Necessity
    level: Level
    why: str  # the level's reason, in words
    evidence: list[str] = []  # names of the profile items the level rests on
    # Similar items that do not count as coverage, but are worth naming in a letter or an
    # interview ("Angular" for "Vue"): how to argue it.
    argue_with: list[str] = []
    years: str = ""  # "2.7 of 3 years" when the posting asks for years
    qualifier: str = ""  # "advanced", "strong"...: the CV cannot show it


class ExplainMatchResult(BaseModel):
    job_id: str
    title: str
    company: str
    source: str  # shown to the user: some sources' terms require naming them
    apply_url: str  # the page where the user applies
    apply_email: str = ""  # only when the posting states one, verified verbatim
    posted_at: datetime | None
    verdict: str  # one line: may the user apply, and how well they fit
    # `filtered`: left out before screening, by a rule on what the source declares.
    eligibility: Literal["eligible", "doubtful", "not_eligible", "filtered"]
    eligibility_reason: str
    quotes: list[str]  # verbatim from the posting
    recruiter_questions: list[str] = []  # what to ask the employer when the verdict is doubtful
    profile_questions: list[str] = []  # what the user's profile does not say yet
    fit_band: Literal["high", "medium", "low"] | None = None
    fit_summary: str = ""
    badges: list[str] = []  # notes that never change the verdict
    requirements: list[RequirementRow] = []  # empty when the user cannot apply: never matched
    not_stated: list[str] = []  # what the posting leaves unsaid, worth asking before applying
    disclaimer: str
    next_step_hint: str
