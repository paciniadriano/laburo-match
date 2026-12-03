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
