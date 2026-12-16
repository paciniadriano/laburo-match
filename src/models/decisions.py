"""The `record_decision` contract: what the user did with a job."""

from typing import Literal

from pydantic import BaseModel

DecisionStatus = Literal["saved", "discarded", "applied"]
# The user's report that the fit band should be higher or lower; "" = no report.
FitWrong = Literal["", "higher", "lower"]


class RecordDecisionResult(BaseModel):
    job_id: str
    title: str
    status: DecisionStatus
    reason: str
    # True once the user has reported the job's verdict as wrong, even in an earlier call.
    eligibility_wrong: bool
    # The user's latest report that the fit band is wrong, even from an earlier call.
    fit_wrong: FitWrong
    next_step_hint: str
