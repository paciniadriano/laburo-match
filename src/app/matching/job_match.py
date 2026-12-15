"""Match one job against one user: split, link, level, then band, seniority and gaps.

The two LLM steps are cached: the split once per job for every user, each atom's links once per
user for every job. A job whose atoms were all seen before costs no call. Everything after the
links is code, computed from today's evidence.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.jobs.extraction import Extracted
from src.app.matching.atom_links import link_atoms
from src.app.matching.avoided import avoided_parts
from src.app.matching.band import CREDIT, FitBand, fit_band
from src.app.matching.code_types import resolved_in_code
from src.app.matching.match import atom_needs, level_requirements, professional_years
from src.app.matching.seniority import SeniorityBadge, seniority_badge
from src.app.matching.split import requirement_key, split_requirements
from src.db.models import Evidence, Job
from src.llm.backend import Usage
from src.models.job_facts import Requirement
from src.models.matching import Gap, RequirementLevel
from src.models.profile import Seniority
from src.models.requirement_split import AtomGroup


@dataclass(frozen=True)
class MatchWork:
    """Who resolved the job's requirements: the share code and the caches take is a figure of
    the evaluation report (`make figures`), read from the run's funnel."""

    requirements: int = 0
    by_code: int = 0  # languages, studies, soft skills, conditions, amounts of experience
    atoms_linked: int = 0  # the other requirements' parts, once per job
    atoms_asked: int = 0  # parts sent to the model; the rest were in the user's link cache


@dataclass(frozen=True)
class JobMatch:
    band: FitBand | None
    seniority: SeniorityBadge | None
    gaps: list[Gap]
    met: int  # scored requirements fully met
    scored: int  # requirements that count for the band (not soft skills or conditions)
    llm_calls: int = 0
    usage: Usage = Usage()
    avoided: tuple[str, ...] = ()  # technologies of the user's avoided stack the job requires
    work: MatchWork = MatchWork()


@dataclass(frozen=True)
class Levelled:
    levels: list[RequirementLevel]  # one per requirement, in the posting's order
    # The split's atoms of each requirement, in the same order; [] for one never split
    # (languages, studies, soft skills): what a draft names when it talks about the job.
    atoms: list[list[str]]
    groups: dict[str, AtomGroup]  # the split itself, by requirement key ("r3")
    llm_calls: int
    usage: Usage
    work: MatchWork = MatchWork()


async def level_job(
    session: AsyncSession,
    user_id: UUID,
    job: Job,
    extracted: Extracted,
    evidence: Sequence[Evidence],
    today: date,
) -> Levelled:
    """Split, link and level every requirement of the job. The card's band and the
    `explain_match` table both come from here, so they can never disagree."""
    requirements = extracted.facts.requirements
    split = await split_requirements(session, job, extracted)
    needs = atom_needs(requirements, split.groups)
    linked = await link_atoms(session, user_id, needs, evidence, today) if needs else None
    links = linked.links if linked else {}
    groups = split.groups
    return Levelled(
        levels=level_requirements(requirements, groups, links, evidence, today),
        atoms=[
            groups[key].atoms if (key := requirement_key(index)) in groups else []
            for index in range(len(requirements))
        ],
        groups=groups,
        llm_calls=int(split.llm_called) + (linked.llm_calls if linked else 0),
        usage=split.usage + (linked.usage if linked else Usage()),
        work=MatchWork(
            requirements=len(requirements),
            by_code=sum(resolved_in_code(requirement) for requirement in requirements),
            atoms_linked=len(needs),
            atoms_asked=linked.asked if linked else 0,
        ),
    )


async def match_job(
    session: AsyncSession,
    user_id: UUID,
    job: Job,
    extracted: Extracted,
    evidence: Sequence[Evidence],
    seniority: Seniority | None,
    today: date,
    avoided_stack: tuple[str, ...] = (),
) -> JobMatch:
    """`evidence` is the user's active evidence; `seniority` the level they confirmed;
    `avoided_stack` the technologies whose jobs they do not want."""
    requirements = extracted.facts.requirements
    levelled = await level_job(session, user_id, job, extracted, evidence, today)
    levels = levelled.levels

    scored = [level for level in levels if level.level in CREDIT]
    badge = seniority_badge(
        extracted.facts.seniority, requirements, seniority, professional_years(evidence, today)
    )
    return JobMatch(
        band=fit_band(requirements, levels),
        seniority=badge,
        gaps=gap_entries(requirements, levels),
        met=sum(level.level == "met" for level in scored),
        scored=len(scored),
        llm_calls=levelled.llm_calls,
        usage=levelled.usage,
        avoided=tuple(avoided_parts(requirements, levelled.groups, avoided_stack, job.title)),
        work=levelled.work,
    )


_NECESSITY_ORDER = {"required": 0, "unspecified": 1, "nice_to_have": 2}
_LEVEL_ORDER = {"missing": 0, "partial": 1}


def gap_entries(
    requirements: Sequence[Requirement], levels: Sequence[RequirementLevel]
) -> list[Gap]:
    """The requirements not fully met, the ones that matter most first: required before
    unspecified before nice to have, missing before partial, then the posting's order."""
    gaps = [
        Gap(
            text=requirement.text,
            required=requirement.required,
            level=level.level,
            reason=level.reason,
            gap_size=level.gap_size,
            min_years=requirement.min_years,
            years=level.years,
            qualifier=requirement.qualifier,
            missing=level.missing,
            listed_only=level.listed_only,
        )
        for requirement, level in zip(requirements, levels, strict=True)
        if level.level in ("partial", "missing")
    ]
    # sorted() is stable: within the same necessity and level, the posting's order stays.
    return sorted(gaps, key=lambda gap: (_NECESSITY_ORDER[gap.required], _LEVEL_ORDER[gap.level]))
