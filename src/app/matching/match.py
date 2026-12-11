"""The level of every requirement of one job for one user, from its split and its atom links.

Pure: the caller brings the split (job level, stored), the links (user level, stored) and the
user's evidence. Screening and the matching eval both compute levels here, so the eval
measures exactly what the cards show.
"""

from collections.abc import Mapping, Sequence
from datetime import date

from src.app.matching.atom_links import AtomNeed
from src.app.matching.code_types import (
    code_level,
    general_experience_level,
    is_general_experience,
    relevant_years,
    resolved_in_code,
)
from src.app.matching.levels import atom_level, requirement_level
from src.app.matching.split import atom_key, requirement_key
from src.app.profile.evidence import intervals_of, union_years
from src.db.models import Evidence
from src.models.atom_linking import EvidenceLink
from src.models.job_facts import Requirement
from src.models.matching import RequirementLevel
from src.models.requirement_split import AtomGroup


def level_requirements(
    requirements: Sequence[Requirement],
    groups: Mapping[str, AtomGroup],
    links: Mapping[str, list[EvidenceLink]],
    evidence: Sequence[Evidence],
    today: date,
) -> list[RequirementLevel]:
    """One level per requirement, in the posting's order.

    `groups` holds the split by requirement key; `links` the links by atom key. A requirement
    the split lacks counts as one atom of its own text, and an atom without links (the model
    skipped it) as missing: both err on the side of a lower fit, never a higher one."""
    active = [item for item in evidence if item.active]
    by_label = {item.label: item for item in evidence}
    jobs = relevant_jobs(requirements, groups, links, by_label)
    job_years = relevant_years(jobs, today)
    levels: list[RequirementLevel] = []
    for index, requirement in enumerate(requirements):
        if is_general_experience(requirement):
            levels.append(general_experience_level(requirement, jobs, today))
            continue
        if resolved_in_code(requirement):
            levels.append(code_level(requirement, active, job_years))
            continue
        group = group_of(index, requirement, groups)
        atoms = [
            atom_level(
                links.get(atom_key(atom), []),
                by_label,
                requirement.min_years,
                today,
                requirement.qualifier,
            )
            for atom in group.atoms
        ]
        level = requirement_level(group.combinator, atoms)
        parts = {
            "missing": missing_parts(group, atoms),
            "listed_only": listed_only_parts(group, atoms),
            "cv_shown": cv_shown_parts(group, atoms, by_label),
        }
        levels.append(level.model_copy(update=parts))
    return levels


def missing_parts(group: AtomGroup, atoms: Sequence[RequirementLevel]) -> list[str]:
    """The atoms of one requirement that have no evidence at all. In an `any` requirement one
    covered alternative is enough, so it asks nothing unless every alternative is missing, and
    then each one is a part of its own: "React or Vue" in two jobs and "React" in two more give
    "React" (4) and "Vue" (2), never two questions that overlap."""
    missing = [
        atom for atom, level in zip(group.atoms, atoms, strict=True) if level.level == "missing"
    ]
    if group.combinator == "any" and len(missing) < len(group.atoms):
        return []
    return missing


def listed_only_parts(group: AtomGroup, atoms: Sequence[RequirementLevel]) -> list[str]:
    """The atoms the CV only lists while the posting asks a level of them ("solid HTML").

    Asking where the user used them can make them met. Parts that ask for years are not here:
    the answer would not show for how long, so the level would stay as it is. In an `any`
    requirement one met alternative is enough, so then it asks nothing."""
    if group.combinator == "any" and any(level.level == "met" for level in atoms):
        return []
    return [
        atom
        for atom, level in zip(group.atoms, atoms, strict=True)
        if level.reason == "listed_without_level"
    ]


def cv_shown_parts(
    group: AtomGroup, atoms: Sequence[RequirementLevel], by_label: Mapping[str, Evidence]
) -> dict[str, list[str]]:
    """Each atom an item read from the CV shows, with its labels. Per atom, so in "React or
    Vue" only the one the CV shows is here; a basic item shows nothing."""
    shown: dict[str, list[str]] = {}
    for atom, level in zip(group.atoms, atoms, strict=True):
        if level.reason == "weak_mention":
            continue
        labels = [label for label in level.evidence if by_label[label].source == "cv"]
        if labels:
            shown[atom] = labels
    return shown


def group_of(index: int, requirement: Requirement, groups: Mapping[str, AtomGroup]) -> AtomGroup:
    """The atoms of one requirement; one atom of its own text when the split lacks it."""
    key = requirement_key(index)
    return groups.get(key) or AtomGroup(key=key, combinator="all", atoms=[requirement.text])


def atom_needs(
    requirements: Sequence[Requirement], groups: Mapping[str, AtomGroup]
) -> dict[str, AtomNeed]:
    """Every atom the job's linked requirements use, once, with the most years any of them
    asks with it and whether any asks a level: a `met` reused from the cache must hold for the
    most demanding one."""
    needs: dict[str, AtomNeed] = {}
    for index, requirement in enumerate(requirements):
        if resolved_in_code(requirement):
            continue
        for atom in group_of(index, requirement, groups).atoms:
            key = atom_key(atom)
            known = needs.get(key)
            needs[key] = AtomNeed(
                text=known.text if known else atom,
                min_years=max(requirement.min_years, known.min_years if known else 0.0),
                qualified=bool(requirement.qualifier) or (known is not None and known.qualified),
            )
    return needs


def relevant_jobs(
    requirements: Sequence[Requirement],
    groups: Mapping[str, AtomGroup],
    links: Mapping[str, list[EvidenceLink]],
    by_label: Mapping[str, Evidence],
) -> list[Evidence]:
    """The user's active jobs behind the `direct` links of this posting's linked requirements:
    a job linked itself, or one a linked skill rests on (its `based_on`), since the linker
    links a requirement to the most specific item, usually a skill ("React", used at E1). A
    job of another field is behind none, so it never counts toward "5+ years of experience"
    or "equivalent experience"."""
    labels: dict[str, None] = {}
    for index, requirement in enumerate(requirements):
        if resolved_in_code(requirement):
            continue
        for atom in group_of(index, requirement, groups).atoms:
            for link in links.get(atom_key(atom), []):
                item = by_label.get(link.evidence_id)
                if link.relation != "direct" or item is None or not item.active:
                    continue
                labels.update(dict.fromkeys([item.label, *(item.based_on or [])]))
    items = (by_label.get(label) for label in labels)
    return [
        item for item in items if item is not None and item.active and item.kind == "experience"
    ]


def professional_years(evidence: Sequence[Evidence], today: date) -> float:
    """Years of paid work, overlaps counted once: the user's level when they confirmed none."""
    jobs = [item for item in evidence if item.active and item.kind == "experience"]
    intervals = [span for job in jobs for span in intervals_of(job, today)]
    return union_years(intervals) if intervals else 0.0
