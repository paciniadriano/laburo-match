"""The eligibility baseline's answer: the model alone deciding, for the eval only.

The product never asks a model for a verdict (it extracts facts and code decides); this
contract exists so the eval can measure what that design buys against the obvious one.
"""

from typing import Literal

from pydantic import BaseModel, Field


class BaselineVerdict(BaseModel):
    verdict: Literal["eligible", "doubtful", "not_eligible"]
    reason: str = Field(description="One sentence: why, in terms of the candidate.")
    quotes: list[str] = Field(
        description=(
            "Exact quotes, copied character for character from the posting or the source's "
            "block, that support the verdict. Empty only when nothing in them speaks to it."
        )
    )
