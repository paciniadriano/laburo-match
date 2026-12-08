"""The `record_decision` contract: what the user did with a job."""

from typing import Literal

from pydantic import BaseModel

DecisionStatus = Literal["saved", "discarded", "applied"]


class RecordDecisionResult(BaseModel):
    job_id: str
    title: str
    status: DecisionStatus
    reason: str
    # True once the user has reported the job's verdict as wrong, even in an earlier call.
    eligibility_wrong: bool
    next_step_hint: str
