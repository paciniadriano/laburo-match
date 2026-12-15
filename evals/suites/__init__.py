"""One module per eval. `run_eval.py` shares the budget, cache, results file and exit code;
a suite owns what differs: how its items run, what it measures and what makes it fail.

Adding an eval is a new module with a `run(dataset, concurrency)` function and one line here."""

from collections.abc import Awaitable, Callable
from typing import Any

from evals.result import SuiteResult
from evals.suites import (
    ask_posting,
    drafts,
    eligibility,
    eligibility_baseline,
    letters,
    matching,
    profile_build,
)

Suite = Callable[[dict[str, Any], int], Awaitable[SuiteResult]]

SUITES: dict[str, Suite] = {
    "ask_posting": ask_posting.run,
    "drafts": drafts.run,
    "eligibility": eligibility.run,
    "eligibility_baseline": eligibility_baseline.run,
    "letters": letters.run,
    "matching": matching.run,
    "profile_build": profile_build.run,
}
