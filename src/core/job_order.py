"""The order judged jobs are shown in by `list_jobs`.

Most useful first: the verdict (eligible before doubtful), then the fit band, then the newest
posting; the title's closeness to the target roles only breaks ties.

A job without a band (its posting lists nothing the code can score) goes last: in practice it
is an aggregator's summary of a paragraph, often naming another company than the card's, while
a Low one is a real posting the user can judge.
"""

from datetime import datetime

from src.core.relevance import title_relevance

_ELIGIBILITY_RANK = {"eligible": 0, "doubtful": 1}
_BAND_RANK = {"high": 0, "medium": 1, "low": 2, None: 3}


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
        _BAND_RANK.get(fit_band, 3),
        -(posted_at.timestamp() if posted_at else 0.0),
        -title_relevance(title, target_roles),
    )
