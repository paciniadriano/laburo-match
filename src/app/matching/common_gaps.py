"""What several of the user's open jobs ask for and the CV does not show: one question each.

A part that is missing in many jobs is often something the person has and never wrote down.
Asked once at the review stop, the answer becomes evidence through `update_profile`, and the
next search judges those jobs again. Parts are compared by `atom_key`, so "NodeJS" in one
posting and "Node.js" in another are one question. Nice-to-have requirements ask nothing: the
question would ask for more than the postings do.
"""

from collections import Counter
from collections.abc import Iterable, Sequence

from src.app.matching.split import atom_key
from src.config.constants import COMMON_GAP_MIN_JOBS, MAX_COMMON_GAPS
from src.models.matching import Gap
from src.models.screening import CommonGap


def common_gaps(gaps_by_job: Iterable[Sequence[Gap]]) -> list[CommonGap]:
    """`gaps_by_job` holds the gaps of each open job; a part counts once per job."""
    jobs_missing: Counter[str] = Counter()
    spellings: dict[str, Counter[str]] = {}
    total = 0
    for gaps in gaps_by_job:
        total += 1
        parts = {
            atom_key(part): part
            for gap in gaps
            if gap.required != "nice_to_have"
            for part in gap.missing
        }
        for key, part in parts.items():
            jobs_missing[key] += 1
            spellings.setdefault(key, Counter())[part] += 1

    common = [(key, count) for key, count in jobs_missing.items() if count >= COMMON_GAP_MIN_JOBS]
    # Counter keeps first-seen order among equals, so ties follow the jobs' own order.
    common.sort(key=lambda pair: -pair[1])
    return [
        _question(spellings[key].most_common(1)[0][0], count, total)
        for key, count in common[:MAX_COMMON_GAPS]
    ]


def _question(item: str, missing_in: int, total: int) -> CommonGap:
    question = (
        f"{item}: {missing_in} of the {total} jobs you may apply to ask for it, and your CV does "
        "not show it. Do you have it? If so, where did you use it?"
    )
    return CommonGap(item=item, missing_in=missing_in, question=question)
