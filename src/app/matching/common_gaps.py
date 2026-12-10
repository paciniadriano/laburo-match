"""What several of the user's open jobs ask for and the CV does not show: one question each.

A part that is missing in many jobs is often something the person has and never wrote down.
A part the CV only lists, where the jobs ask a level of it ("solid HTML"), is often something
they used at a job the CV describes without naming it; asked where, the answer makes it met.
Asked once at the review stop, the answer becomes evidence through `update_profile`, and the
next search judges those jobs again. Parts are compared by `atom_key`, so "NodeJS" in one
posting and "Node.js" in another are one question. Nice-to-have requirements ask nothing: the
question would ask for more than the postings do.
"""

import math
from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

from src.app.matching.split import atom_key
from src.config.constants import COMMON_GAP_MIN_JOBS, COMMON_GAP_MIN_SHARE, MAX_COMMON_GAPS
from src.models.matching import Gap
from src.models.screening import CommonGap, GapKind


@dataclass(frozen=True)
class PartCounts:
    """How many open jobs ask for each part, by kind and atom key."""

    jobs_asking: Counter[tuple[GapKind, str]]
    spellings: dict[tuple[GapKind, str], Counter[str]]  # how the postings write each part
    qualifiers: dict[str, Counter[str]]  # the level asked of a listed part ("solid")
    total: int  # open jobs counted

    @property
    def least(self) -> int:
        """Jobs a part needs to be common: COMMON_GAP_MIN_JOBS and COMMON_GAP_MIN_SHARE."""
        return max(COMMON_GAP_MIN_JOBS, math.ceil(COMMON_GAP_MIN_SHARE * self.total))

    def common(
        self, kinds: Collection[GapKind], skip: Collection[str] = ()
    ) -> list[tuple[GapKind, str, int]]:
        """(kind, key, jobs) of the parts asked by enough jobs, the most asked first, ties by
        key: the open jobs come in no particular order, so first-seen order would vary."""
        found: list[tuple[GapKind, str, int]] = [
            (kind, key, n)
            for (kind, key), n in self.jobs_asking.items()
            if kind in kinds and n >= self.least and key not in skip
        ]
        return sorted(found, key=lambda triple: (-triple[2], triple[1]))

    def spelling(self, kind: GapKind, key: str) -> str:
        return self.spellings[kind, key].most_common(1)[0][0]


def count_parts(gaps_by_job: Iterable[Sequence[Gap]]) -> PartCounts:
    """`gaps_by_job` holds the gaps of each open job; a part counts once per job and kind."""
    jobs_asking: Counter[tuple[GapKind, str]] = Counter()
    spellings: dict[tuple[GapKind, str], Counter[str]] = {}
    qualifiers: dict[str, Counter[str]] = {}
    total = 0
    for gaps in gaps_by_job:
        total += 1
        counted = [gap for gap in gaps if gap.required != "nice_to_have"]
        missing = {atom_key(part): part for gap in counted for part in gap.missing}
        listed = {
            atom_key(part): (part, gap.qualifier) for gap in counted for part in gap.listed_only
        }
        for key, part in missing.items():
            jobs_asking["missing", key] += 1
            spellings.setdefault(("missing", key), Counter())[part] += 1
        for key, (part, qualifier) in listed.items():
            jobs_asking["listed_only", key] += 1
            spellings.setdefault(("listed_only", key), Counter())[part] += 1
            qualifiers.setdefault(key, Counter())[qualifier] += 1
    return PartCounts(jobs_asking, spellings, qualifiers, total)


def common_gaps(
    gaps_by_job: Iterable[Sequence[Gap]], asked_before: Collection[str] = ()
) -> list[CommonGap]:
    """Parts in `asked_before` (atom keys an earlier search asked) are never asked again: the
    answer, whatever it was, is already given, and their place goes to the next part."""
    counts = count_parts(gaps_by_job)
    common = counts.common(("missing", "listed_only"), asked_before)
    return [
        _question(kind, counts.spelling(kind, key), n, counts.total, counts.qualifiers.get(key))
        for kind, key, n in common[:MAX_COMMON_GAPS]
    ]


def _question(
    kind: GapKind, item: str, asked_in: int, total: int, qualifiers: Counter[str] | None
) -> CommonGap:
    jobs = f"{asked_in} of the {total} jobs you may apply to"
    if kind == "missing":
        question = (
            f"{item}: {jobs} ask for it, and your CV does not show it. Do you have it? If so, "
            "where did you use it?"
        )
    else:
        level = qualifiers.most_common(1)[0][0] if qualifiers else ""
        asked = f'a "{level}" level of it' if level else "a level of it"
        question = (
            f"{item}: {jobs} ask for {asked}, and your CV only lists it, so it counts as partly "
            "met. Where did you use it (a job, a project, a course), and how much?"
        )
    return CommonGap(item=item, kind=kind, asked_in=asked_in, question=question)


def asked_keys(gaps: Sequence[CommonGap]) -> list[str]:
    """The atom keys of the questions asked, as a later search compares them."""
    return [atom_key(gap.item) for gap in gaps]
