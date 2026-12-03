"""Output contract of the `requirement_linking` task: which evidence items bear on each atom.

The model only links; it never sees dates, years or strength, and never decides a level.
`direct`: the item IS that thing under any name. `related`: similar but different, an argument
the user can make, never coverage.
"""

from typing import Literal

from pydantic import BaseModel

Relation = Literal["direct", "related"]


class EvidenceLink(BaseModel):
    evidence_id: str  # a label from the evidence block ("E5")
    relation: Relation


class AtomAnswer(BaseModel):
    atom_id: str  # "a3": the atom's id inside this one call
    links: list[EvidenceLink]


class AtomLinking(BaseModel):
    results: list[AtomAnswer]
