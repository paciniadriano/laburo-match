"""Output contract of the `requirement_split` task: each requirement as atoms and a combinator.

An atom is one thing a candidate can have ("React", "data engineering"). The combinator says
how the atoms add up: `all` needs every one, `any` accepts one of them ("React or Vue"). Code
combines the atoms' levels later; the model never judges a whole requirement.
"""

from typing import Literal

from pydantic import BaseModel

Combinator = Literal["all", "any"]


class AtomGroup(BaseModel):
    key: str  # "r3": the requirement's position in `JobFacts.requirements`
    combinator: Combinator
    atoms: list[str]


class RequirementSplit(BaseModel):
    groups: list[AtomGroup]
