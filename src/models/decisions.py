"""The `record_decision` contract: what the user did with one or several jobs."""

from typing import Literal

from pydantic import BaseModel

DecisionStatus = Literal["saved", "archived", "applied"]
# The user's report that the fit band should be higher or lower; "" = no report.
FitWrong = Literal["", "higher", "lower"]


class DecidedJob(BaseModel):
    job_id: str
    title: str


class RecordDecisionResult(BaseModel):
    jobs: list[DecidedJob]  # every job the decision was recorded for, in the order given
    status: DecisionStatus
    reason: str
    # True once the user has reported the job's verdict as wrong, even in an earlier call.
    # Reports are about one job: with several jobs they are never set.
    eligibility_wrong: bool
    # The user's latest report that the fit band is wrong, even from an earlier call.
    fit_wrong: FitWrong
    next_step_hint: str
