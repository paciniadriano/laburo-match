"""What every eval suite returns to `run_eval.py`."""

from dataclasses import dataclass, field
from typing import Any

from src.llm.tasks import LLMTask


@dataclass(frozen=True)
class ItemScore:
    """One dataset item's scores, as Opik shows them next to other runs of the same eval.

    Only the id and numbers: the item's text stays in the local results file, since some evals
    read real CVs and the user's own profile."""

    item: str  # the id the results file uses for it ("07@AR", "p03-r02")
    scores: dict[str, float]  # binary rubrics are 0 or 1


@dataclass
class SuiteResult:
    report: str  # printed under the run header
    payload: dict[str, Any]  # saved in the results file next to the header
    passed: bool  # the suite's own gate; a failed gate makes the command exit 1
    task: LLMTask  # whose model and version hash the header shows
    readable: str = ""  # Markdown for a person to read, saved next to the results file
    items: list[ItemScore] = field(default_factory=list)  # published to Opik when there is a key
