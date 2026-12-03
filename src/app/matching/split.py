"""Split a job's requirements into atoms: what the model reads and how its answer is checked.

Only skills, experience and credentials are split: they are what the LLM later links to the
CV. Languages and education are compared in code, soft skills cannot be assessed from a CV,
and conditions (travel, own equipment) are shown apart.

The model's answer is trusted only for what it can be checked against: a group for a key that
was never asked is dropped, and a requirement left without atoms becomes one atom of its own
text, so nothing the posting asks for disappears from the fit.
"""

from dataclasses import dataclass

from src.models.job_facts import JobFacts, Requirement
from src.models.requirement_split import AtomGroup, RequirementSplit

SPLIT_TYPES = frozenset({"skill", "experience", "credential"})


def atom_key(atom: str) -> str:
    """The form two atoms are compared in: "Type Script " and "type script" are one atom."""
    return " ".join(atom.casefold().split())


def requirements_to_split(facts: JobFacts) -> dict[str, Requirement]:
    """The requirements the LLM splits, keyed by their position in the extraction ("r3").

    The position is the key because it is what the stored facts keep in order; the text is
    not unique (a posting can ask for "React" twice)."""
    return {
        f"r{index}": requirement
        for index, requirement in enumerate(facts.requirements)
        if requirement.type in SPLIT_TYPES
    }


def split_input(requirements: dict[str, Requirement]) -> str:
    """The variable part of the prompt: one key and its English text per requirement."""
    return "\n---\n".join(f"key: {key}\ntext: {r.text}" for key, r in requirements.items())


@dataclass(frozen=True)
class VerifiedSplit:
    groups: dict[str, AtomGroup]  # one per requirement asked, in the posting's order
    unknown_keys: int = 0  # groups for keys that were never asked, dropped
    filled_in: int = 0  # requirements the model left without atoms: their text is the atom


def verify_split(requirements: dict[str, Requirement], output: RequirementSplit) -> VerifiedSplit:
    """Keep the model's groups for the keys that were asked, with clean atoms, and give every
    requirement it skipped one atom made of its own text."""
    answered: dict[str, AtomGroup] = {}
    unknown = 0
    for group in output.groups:
        if group.key not in requirements:
            unknown += 1
        elif group.key not in answered:  # a repeated key keeps its first answer
            answered[group.key] = group.model_copy(update={"atoms": _clean(group.atoms)})

    groups: dict[str, AtomGroup] = {}
    filled_in = 0
    for key, requirement in requirements.items():
        group = answered.get(key)
        if group is None or not group.atoms:
            filled_in += 1
            group = AtomGroup(key=key, combinator="all", atoms=[requirement.text.strip()])
        groups[key] = group
    return VerifiedSplit(groups, unknown_keys=unknown, filled_in=filled_in)


def _clean(atoms: list[str]) -> list[str]:
    """Atoms without blanks or repeats, in the order the model gave them."""
    seen: set[str] = set()
    clean: list[str] = []
    for atom in atoms:
        key = atom_key(atom)
        if key and key not in seen:
            seen.add(key)
            clean.append(" ".join(atom.split()))
    return clean
