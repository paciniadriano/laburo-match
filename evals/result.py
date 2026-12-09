"""What every eval suite returns to `run_eval.py`."""

from dataclasses import dataclass
from typing import Any

from src.llm.tasks import LLMTask


@dataclass
class SuiteResult:
    report: str  # printed under the run header
    payload: dict[str, Any]  # saved in the results file next to the header
    passed: bool  # the suite's own gate; a failed gate makes the command exit 1
    task: LLMTask  # whose model and version hash the header shows
    readable: str = ""  # Markdown for a person to read, saved next to the results file
