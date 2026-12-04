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

from src.app.matching.split import atom_key
from src.config.constants import COMMON_GAP_MIN_JOBS, COMMON_GAP_MIN_SHARE, MAX_COMMON_GAPS
from src.models.matching import Gap
from src.models.screening import CommonGap, GapKind


def common_gaps(
    gaps_by_job: Iterable[Sequence[Gap]], asked_before: Collection[str] = ()
) -> list[CommonGap]:
    """`gaps_by_job` holds the gaps of each open job; a part counts once per job and kind.
    Parts in `asked_before` (atom keys an earlier search asked) are never asked again: the
    answer, whatever it was, is already given, and their place goes to the next part."""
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

    least = max(COMMON_GAP_MIN_JOBS, math.ceil(COMMON_GAP_MIN_SHARE * total))
    common = [
        (kind_key, n)
        for kind_key, n in jobs_asking.items()
        if n >= least and kind_key[1] not in asked_before
    ]
    # Counter keeps first-seen order among equals, so ties follow the jobs' own order.
    common.sort(key=lambda pair: -pair[1])
    return [
        _question(
            kind, spellings[kind, key].most_common(1)[0][0], count, total, qualifiers.get(key)
        )
        for (kind, key), count in common[:MAX_COMMON_GAPS]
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
