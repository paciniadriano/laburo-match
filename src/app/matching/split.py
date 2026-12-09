"""Split a job's requirements into atoms: what the model reads and how its answer is checked.

Only skills, experience and credentials are split: they are what the LLM later links to the
CV. Languages and education are compared in code, soft skills cannot be assessed from a CV,
and conditions (travel, own equipment) are shown apart.

Like the extraction, the split describes the posting, not the user: it is computed once per
job, stored on the extraction row it was made from, and shared by every user.

The model's answer is trusted only for what it can be checked against: a group for a key that
was never asked is dropped, and a requirement left without atoms becomes one atom of its own
text, so nothing the posting asks for disappears from the fit.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src import llm
from src.app.jobs.extraction import Extracted, extraction_version, posting_text
from src.config.settings import get_settings
from src.db.models import Job, JobExtraction
from src.db.session import release_connection
from src.llm.backend import Usage
from src.llm.tasks import REQUIREMENT_SPLIT
from src.llm.versioning import version_hash
from src.models.job_facts import Requirement
from src.models.requirement_split import AtomGroup, RequirementSplit

SPLIT_TYPES = frozenset({"skill", "experience", "credential"})


# Spacing, hyphens and dots change how a name is written, not what it names; "#" and "+" do
# change it ("C#", "C++" and "C" are three languages), so they stay.
_SPELLING = re.compile(r"[\s\-_.]+")


def atom_key(atom: str) -> str:
    """The form two atoms are compared in: "TypeScript", "typescript" and "Type Script" are one
    atom, as are "Node.js" and "NodeJS"."""
    return _SPELLING.sub("", atom.casefold())


def requirement_key(index: int) -> str:
    """A requirement's key inside its job: its position in the extraction ("r3").

    The position, because it is what the stored facts keep in order; the text is not unique (a
    posting can ask for "React" twice)."""
    return f"r{index}"


def requirements_to_split(requirements: Sequence[Requirement]) -> dict[str, Requirement]:
    """The requirements the LLM splits, by key."""
    return {
        requirement_key(index): requirement
        for index, requirement in enumerate(requirements)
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


@dataclass(frozen=True)
class Split:
    groups: dict[str, AtomGroup]  # key ("r3") -> atoms, for every requirement that is split
    llm_called: bool
    usage: Usage  # zero when nothing was asked of the model


async def split_requirements(session: AsyncSession, job: Job, extracted: Extracted) -> Split:
    """The job's requirements as atoms: stored if this extraction was already split with the
    current prompt and model, else one LLM call whose checked answer is stored."""
    requirements = requirements_to_split(extracted.facts.requirements)
    if not requirements:  # nothing to link: no call, nothing to store
        return Split({}, llm_called=False, usage=Usage())

    row = _extraction_row(job, extracted)
    current_version = version_hash(REQUIREMENT_SPLIT, get_settings())
    stored = await session.scalar(
        select(JobExtraction.split).where(*row, JobExtraction.split_version_hash == current_version)
    )
    if stored is not None:
        groups = RequirementSplit.model_validate(stored).groups
        return Split({group.key: group for group in groups}, llm_called=False, usage=Usage())

    await release_connection(session)
    verified, usage, asked_with = await ask_split(requirements)
    # Two workers may split the same job at once: both answers are valid, the last one stays.
    await session.execute(
        update(JobExtraction)
        .where(*row)
        .values(
            split=RequirementSplit(groups=list(verified.groups.values())).model_dump(mode="json"),
            split_version_hash=asked_with,
        )
    )
    return Split(verified.groups, llm_called=True, usage=usage)


async def ask_split(requirements: dict[str, Requirement]) -> tuple[VerifiedSplit, Usage, str]:
    """One LLM call and its checked answer, with no cache: the stored path above and the
    matching eval both go through here. Returns the version hash the answer was made with."""
    result = await llm.run(REQUIREMENT_SPLIT.name, split_input(requirements))
    assert isinstance(result.output, RequirementSplit)
    return verify_split(requirements, result.output), result.usage, result.version_hash


def _extraction_row(job: Job, extracted: Extracted) -> tuple:
    """The conditions that name the stored extraction these facts came from."""
    return (
        JobExtraction.job_id == job.id,
        JobExtraction.version_hash == extracted.version_hash,
        JobExtraction.content_hash == job.content_hash,
        JobExtraction.chars_read == len(posting_text(job)),
    )


async def stored_atom_keys(session: AsyncSession, job_ids: Sequence[UUID]) -> dict[UUID, set[str]]:
    """The atom keys every stored split of each job holds: what the job asks for, part by part.
    Any stored version counts, since this only counts jobs and never decides a level."""
    rows = await session.execute(
        select(JobExtraction.job_id, JobExtraction.split).where(
            JobExtraction.job_id.in_(job_ids), JobExtraction.split.is_not(None)
        )
    )
    keys: dict[UUID, set[str]] = {job_id: set() for job_id in job_ids}
    for job_id, split in rows.all():
        for group in RequirementSplit.model_validate(split).groups:
            keys[job_id].update(atom_key(atom) for atom in group.atoms)
    return keys


async def current_splits(session: AsyncSession, jobs: Sequence[Job]) -> dict[UUID, list[AtomGroup]]:
    """Each job's split made with today's extraction and split setup, the one its current
    verdict was levelled with; a job without one is left out, never read from an older split
    whose parts the verdict's gaps may not name."""
    by_id = {job.id: job for job in jobs}
    rows = await session.execute(
        select(JobExtraction).where(
            JobExtraction.job_id.in_(by_id),
            JobExtraction.version_hash == extraction_version(),
            JobExtraction.split_version_hash == version_hash(REQUIREMENT_SPLIT, get_settings()),
            JobExtraction.status == "ok",
            JobExtraction.split.is_not(None),
        )
    )
    splits: dict[UUID, list[AtomGroup]] = {}
    for row in rows.scalars():
        job = by_id[row.job_id]
        if row.content_hash == job.content_hash and row.chars_read == len(posting_text(job)):
            splits[job.id] = RequirementSplit.model_validate(row.split).groups
    return splits
