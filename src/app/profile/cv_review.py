"""The general CV review: what to change in the base CV, counted over the user's open jobs.

Code only, from what is already known, and nothing written in the user's name:
- a skill or certification the user told in conversation (`source = user`) that open jobs ask
  for: either the CV never names it, or it only names it without showing where it was used.
  Their own words come with it; they write the line.
- a part the CV only lists where enough open jobs ask a level of it ("solid HTML"), with the
  common gaps' threshold: saying where it was used is what shows the level.
Told items come first (already confirmed, they only need writing), each kind the most asked
first, at most MAX_CV_REVIEW_ITEMS in all. Ongoing jobs to confirm are not here: `build_profile`
already asks them among its questions.

For one job, its draft, `told_additions` is the same told rule, and `unwritten_terms` adds the
posting's names for parts the CV shows without writing them ("JavaScript" next to a front-end
job): that needs each part's supporting items, which only a fresh levelling has, so the general
review leaves it out. The additions a draft suggests come from here, never from the model.
"""

import re
from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.matching.common_gaps import count_parts
from src.app.matching.split import atom_key, stored_atom_keys
from src.app.profile.store import active_cv_text, load_judging_profile
from src.app.screening.listing import open_verdicts
from src.app.screening.screening_hash import screening_hash
from src.config.constants import MAX_CV_REVIEW_ITEMS
from src.core.text import fold
from src.db.models import Evidence
from src.models.build_profile import CvReviewItem
from src.models.matching import Gap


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
class ShownPart:
    """A part of one job's requirement that items read from the CV show."""

    term: str  # as the split wrote it
    shown_by: Sequence[str]  # the CV items that show it, by name
    required: str  # "required", "unspecified" or "nice_to_have"


_NECESSITY = {"required": 0, "unspecified": 1, "nice_to_have": 2}


def unwritten_terms(parts: Iterable[ShownPart], posting_text: str, cv_text: str) -> list[ShownPart]:
    """The posting's names for parts the CV shows but never writes, the most needed first: a
    recruiter or a tracking system searching "JavaScript" misses a CV that shows it only as a
    front-end job. Only names, which the split writes with a capital ("TypeScript", "Claude
    Code"): an activity ("software development", "code reviews") is shown by every job and is
    no word to add; a name written in lower case (pytest) is missed, the safe side."""
    best: dict[str, ShownPart] = {}
    for part in parts:
        if (
            any(char.isupper() for char in part.term)
            and _writes(posting_text, part.term)
            and not _writes(cv_text, part.term)
        ):
            key = atom_key(part.term)
            if key not in best or _rank(part) < _rank(best[key]):
                best[key] = part
    return sorted(best.values(), key=_rank)


def _rank(part: ShownPart) -> int:
    return _NECESSITY.get(part.required, 1)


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
) -> list[CvReviewItem]:
    """`gaps_by_job` and `atom_keys_by_job` describe the same open jobs, in the same order."""
    total = len(gaps_by_job)
    if not total:
        return []
    told = told_items(evidence, cv_text)
    asked = {key: sum(key in keys for keys in atom_keys_by_job) for key in told}
    told_rows = sorted(
        (_told_item(told[key], n, total) for key, n in asked.items() if n),
        key=lambda item: -item.asked_in,
    )
    counts = count_parts(gaps_by_job)
    listed_rows = [
        _listed_item(counts.spelling(kind, key), n, total, counts.qualifiers.get(key))
        for kind, key, n in counts.common(("listed_only",), skip=told)
    ]
    return [*told_rows, *listed_rows][:MAX_CV_REVIEW_ITEMS]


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
    keys = await stored_atom_keys(session, [row.job_id for row in rows])
    return cv_review(
        judging.evidence,
        await active_cv_text(session, user_id),
        [[Gap.model_validate(gap) for gap in row.gaps] for row in rows],
        [keys[row.job_id] for row in rows],
    )
