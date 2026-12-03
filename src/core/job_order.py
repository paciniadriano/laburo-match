"""The order judged jobs are shown in, the same in the shortlist and in `list_jobs`.

Most useful first: the verdict (eligible before doubtful), then the fit band, then the newest
posting; the title's closeness to the target roles only breaks ties.

A job without a band (its posting asks for nothing the code can score) goes between Medium and
Low: Low is evidence of a poor fit, no band is no evidence either way, and an unknown never
pushes a job below one known to fit badly.
"""

from datetime import datetime

from src.core.relevance import title_relevance

_ELIGIBILITY_RANK = {"eligible": 0, "doubtful": 1}
_BAND_RANK = {"high": 0, "medium": 1, None: 2, "low": 3}


def most_useful_first(
    eligibility: str | None,
    fit_band: str | None,
    posted_at: datetime | None,
    title: str,
    target_roles: tuple[str, ...],
) -> tuple[int, int, float, int]:
    """A sort key; an undated posting counts as the oldest."""
    return (
        _ELIGIBILITY_RANK.get(eligibility or "", 2),
        _BAND_RANK.get(fit_band, 2),
        -(posted_at.timestamp() if posted_at else 0.0),
        -title_relevance(title, target_roles),
    )
