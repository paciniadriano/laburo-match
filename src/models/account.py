"""The `delete_my_data` contract."""

from typing import Literal

from pydantic import BaseModel


class DeleteMyDataResult(BaseModel):
    # confirm: nothing was deleted yet, `code` confirms it; deleted: it is gone;
    # nothing_stored: the caller has no account here.
    status: Literal["confirm", "deleted", "nothing_stored"]
    code: str = ""
    stored: dict[str, int] = {}  # what is (or was) stored, by kind
    next_step_hint: str
