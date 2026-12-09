"""The general CV review: what to change in the base CV, counted over the user's open jobs.

Code only, from what is already known, and nothing written in the user's name:
- a skill or certification the user told in conversation (`source = user`) that open jobs ask
  for: either the CV never names it, or it only names it without showing where it was used.
  Their own words come with it; they write the line.
- a term the postings write ("JavaScript") for something the user meets, that the CV never
  writes: a recruiter or an applicant tracking system searching for the word does not find it.
  Only parts of requirements whose every part is needed count: in "React or Vue" met through
  React, nothing says Vue was used. A part met only as related is not one: the common-gap
  questions ask about it, and a told answer becomes a told item.
- a part the CV only lists where enough open jobs ask a level of it ("solid HTML"), with the
  common gaps' threshold: saying where it was used is what shows the level.
Told items come first (already confirmed, they only need writing), then unwritten terms, then
listed parts, each kind the most asked first, at most MAX_CV_REVIEW_ITEMS in all. Ongoing jobs
to confirm are not here: `build_profile` already asks them among its questions.

`told_additions` and `unnamed_terms` are the same rules for one job, for its draft: the
additions the draft suggests come from here, never from the model.
"""

import math
import re
from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.matching.common_gaps import count_parts
from src.app.matching.split import atom_key, current_splits, stored_atom_keys
from src.app.profile.store import active_cv_text, load_judging_profile
from src.app.screening.listing import open_verdicts
from src.app.screening.screening_hash import screening_hash
from src.config.constants import COMMON_GAP_MIN_JOBS, COMMON_GAP_MIN_SHARE, MAX_CV_REVIEW_ITEMS
from src.core.text import fold
from src.db.models import Evidence, Job
from src.models.build_profile import CvReviewItem
from src.models.matching import Gap
from src.models.requirement_split import AtomGroup


@dataclass(frozen=True)
class Told:
    """A skill or certification the user told, as the CV should show it."""

    name: str
    words: str  # the user's own statement
    named_in_cv: bool  # the CV names it, but did not show its use until the user told


def told_items(evidence: Iterable[Evidence], cv_text: str) -> dict[str, Told]:
    """By atom key. A basic one ("Python, a little") is left out: it would not add to a CV."""
    told: dict[str, Told] = {}
    for item in evidence:
        if (
            item.active
            and item.source == "user"
            and item.kind in ("skill", "certification")
            and item.strength != "weak"
        ):
            told.setdefault(
                atom_key(item.name), Told(item.name, item.quote, _names(cv_text, item.name))
            )
    return told


def told_additions(
    job_atom_keys: Collection[str], evidence: Iterable[Evidence], cv_text: str
) -> list[Told]:
    """What the user told that this job asks for, in the order they told it."""
    return [told for key, told in told_items(evidence, cv_text).items() if key in job_atom_keys]


@dataclass(frozen=True)
class AskedPart:
    """One requirement of a job as the review reads it."""

    atoms: Sequence[str]  # its parts, as the split wrote them
    all_needed: bool  # an "all" requirement, or one with a single part
    unmet: Collection[str]  # atom keys of its parts missing or only listed
    required: str  # "required", "unspecified" or "nice_to_have"


_NECESSITY = {"required": 0, "unspecified": 1, "nice_to_have": 2}


def unnamed_terms(parts: Iterable[AskedPart], posting_text: str, cv_text: str) -> list[str]:
    """The posting's words for parts the user meets that the CV never writes, the most needed
    first: "JavaScript", met through the evidence, written in the posting, absent from the CV."""
    found: dict[str, int] = {}
    for part in parts:
        if not part.all_needed:
            continue
        for atom in part.atoms:
            if (
                atom_key(atom) not in part.unmet
                and _writes(posting_text, atom)
                and not _writes(cv_text, atom)
            ):
                rank = _NECESSITY.get(part.required, 1)
                found[atom] = min(rank, found.get(atom, rank))
    return sorted(found, key=lambda atom: found[atom])


def _writes(text: str, term: str) -> bool:
    """Whether `text` writes `term` as whole words, ignoring case, accents and the dots, dashes
    and spaces inside it: "Node.js", "NodeJS" and "node js" are one term, and "Java" is not
    in "JavaScript"."""
    chunks = fold(term).split()
    if not chunks:
        return False
    joined = "".join(chunks)
    pattern = r"[ ]?".join(re.escape(char) for char in joined)
    return re.search(rf"(?<![a-z0-9]){pattern}(?![a-z0-9])", fold(text)) is not None


def cv_review(
    evidence: Iterable[Evidence],
    cv_text: str,
    gaps_by_job: Sequence[Sequence[Gap]],
    atom_keys_by_job: Sequence[Collection[str]],
    unnamed_by_job: Sequence[Sequence[str]] = (),
) -> list[CvReviewItem]:
    """`gaps_by_job`, `atom_keys_by_job` and `unnamed_by_job` (`unnamed_terms` of each job)
    describe the same open jobs, in the same order."""
    total = len(gaps_by_job)
    if not total:
        return []
    told = told_items(evidence, cv_text)
    asked = {key: sum(key in keys for keys in atom_keys_by_job) for key in told}
    told_rows = sorted(
        (_told_item(told[key], n, total) for key, n in asked.items() if n),
        key=lambda item: -item.asked_in,
    )
    unnamed_rows = _unnamed_rows(unnamed_by_job, total, skip=told)
    counts = count_parts(gaps_by_job)
    listed_rows = [
        _listed_item(counts.spelling(kind, key), n, total, counts.qualifiers.get(key))
        for kind, key, n in counts.common(("listed_only",), skip=told)
    ]
    return [*told_rows, *unnamed_rows, *listed_rows][:MAX_CV_REVIEW_ITEMS]


def _unnamed_rows(
    unnamed_by_job: Sequence[Sequence[str]], total: int, skip: Collection[str]
) -> list[CvReviewItem]:
    """Terms enough open jobs write (the common gaps' threshold), the most asked first."""
    jobs: Counter[str] = Counter()
    spelling: dict[str, str] = {}
    for terms in unnamed_by_job:
        for term in {atom_key(t): t for t in terms}.values():
            jobs[atom_key(term)] += 1
            spelling.setdefault(atom_key(term), term)
    least = max(COMMON_GAP_MIN_JOBS, math.ceil(COMMON_GAP_MIN_SHARE * total))
    return [
        CvReviewItem(
            kind="unnamed",
            item=spelling[key],
            asked_in=n,
            open_jobs=total,
            advice=(
                f"{spelling[key]}: {n} of your {total} open jobs ask for it and your profile "
                f'meets it, but your CV never writes "{spelling[key]}". Write it where you used '
                "it, so a recruiter or a search for the word finds it."
            ),
        )
        for key, n in jobs.most_common()
        if n >= least and key not in skip
    ]


def _told_item(told: Told, asked_in: int, total: int) -> CvReviewItem:
    jobs = f"{asked_in} of your {total} open jobs ask for it"
    if told.named_in_cv:
        advice = (
            f"{told.name}: your CV names it but does not show where you used it; you told me "
            f'"{told.words}". Write it in that job or project: {jobs}.'
        )
    else:
        advice = (
            f'{told.name}: your CV does not mention it; you told me "{told.words}". Add it '
            f"where you used it: {jobs}."
        )
    return CvReviewItem(
        kind="told_listed" if told.named_in_cv else "told_missing",
        item=told.name,
        asked_in=asked_in,
        open_jobs=total,
        told=told.words,
        advice=advice,
    )


def _listed_item(
    item: str, asked_in: int, total: int, qualifiers: Counter[str] | None
) -> CvReviewItem:
    level = qualifiers.most_common(1)[0][0] if qualifiers else ""
    asked = f'a "{level}" level of it' if level else "a level of it"
    return CvReviewItem(
        kind="listed_only",
        item=item,
        asked_in=asked_in,
        open_jobs=total,
        advice=(
            f"{item}: your CV only lists it, and {asked_in} of your {total} open jobs ask for "
            f"{asked}. Write where you used it (a job or a project), so it shows."
        ),
    )


def _names(text: str, name: str) -> bool:
    """Whether `text` names `name` as whole words, ignoring case, accents and punctuation."""
    folded = fold(name)
    return bool(folded) and re.search(rf"(?<!\w){re.escape(folded)}(?!\w)", fold(text)) is not None


async def load_cv_review(session: AsyncSession, user_id: UUID) -> list[CvReviewItem]:
    """The review over the user's open jobs, judged with today's profile. Needs a complete
    profile (the caller checks): without one no verdict is current."""
    judging = await load_judging_profile(session, user_id)
    rows = await open_verdicts(session, user_id, screening_hash(judging))
    job_ids = [row.job_id for row in rows]
    keys = await stored_atom_keys(session, job_ids)
    jobs = {job.id: job for job in await session.scalars(select(Job).where(Job.id.in_(job_ids)))}
    splits = await current_splits(session, list(jobs.values()))
    cv_text = await active_cv_text(session, user_id)
    gaps_by_job = [[Gap.model_validate(gap) for gap in row.gaps] for row in rows]
    return cv_review(
        judging.evidence,
        cv_text,
        gaps_by_job,
        [keys[row.job_id] for row in rows],
        [
            unnamed_terms(
                _parts(splits.get(row.job_id, []), gaps), jobs[row.job_id].raw_text, cv_text
            )
            for row, gaps in zip(rows, gaps_by_job, strict=True)
        ],
    )


def _parts(groups: Iterable[AtomGroup], gaps: Iterable[Gap]) -> list[AskedPart]:
    """A job's requirements as the review reads them. The stored gaps name the parts not met,
    for the whole job: the same part is levelled from the same evidence wherever it appears.
    How necessary each one is does not matter here, where jobs are counted."""
    unmet = {atom_key(part) for gap in gaps for part in (*gap.missing, *gap.listed_only)}
    return [
        AskedPart(
            atoms=group.atoms,
            all_needed=len(group.atoms) == 1 or group.combinator == "all",
            unmet=unmet,
            required="unspecified",
        )
        for group in groups
    ]
