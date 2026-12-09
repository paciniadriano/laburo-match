"""How well the user meets one requirement of a job: computed in code, never by the LLM."""

from typing import Literal

from pydantic import BaseModel

# not_assessable: soft skills (a CV cannot show them), conditions (shown apart) and requirements
# the code cannot read. None of them is scored.
Level = Literal["met", "partial", "missing", "not_assessable"]
GapSize = Literal["small", "large", ""]


class RequirementLevel(BaseModel):
    level: Level
    # Why, as a stable code the card turns into words: "cefr_lower", "education_unfinished"...
    reason: str
    gap_size: GapSize = ""  # partial only
    years: float | None = None  # the years counted, when years were compared
    evidence: list[str] = []  # labels of the evidence the level rests on ("E4")
    # Labels of similar but different items: an argument the user can make, never coverage.
    related: list[str] = []
    self_assessed: bool = False  # a language level the user stated, not a certificate
    # Parts with no evidence at all, as the split wrote them: what the user can be asked about.
    # An `any` requirement lists its alternatives only when every one of them is missing.
    missing: list[str] = []
    # Parts the CV only lists while the posting asks a level of them ("solid HTML"): where the
    # user used them is what they can be asked, and the answer can make them met.
    listed_only: list[str] = []
    # Parts an item read from the CV shows (not basic), with that item's labels: the CV backs
    # them, so a part whose name the CV never writes is a word to add to it ("JavaScript"
    # shown by a front-end job). Items the user told are left out: they are suggested with
    # their own words.
    cv_shown: dict[str, list[str]] = {}


class Gap(BaseModel):
    """A scored requirement the user does not fully meet, as stored on `run_jobs.gaps` and
    shown on the card; `explain_match` recomputes the full table from today's evidence."""

    text: str  # the requirement in English, as extracted
    required: Literal["required", "nice_to_have", "unspecified"]
    level: Literal["partial", "missing"]
    reason: str  # the level's reason code ("years_short", "no_evidence"...)
    gap_size: GapSize = ""
    min_years: float = 0  # years the posting asks; 0 = none
    years: float | None = None  # years counted for the user, when years were compared
    qualifier: str = ""  # "advanced", "strong"...: shown as a badge
    missing: list[str] = []  # parts with no evidence (`RequirementLevel.missing`)
    listed_only: list[str] = []  # parts the CV only lists (`RequirementLevel.listed_only`)
