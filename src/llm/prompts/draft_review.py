"""System prompt of the `draft_review` task: the draft against the closed checklist."""

from src.config.data.draft_rubric import DRAFT_RUBRIC
from src.llm.prompts.drafting_common import INPUT_SHAPE, guidelines

_CHECKLIST = "\n".join(f"- {rule}: {question}" for rule, question in DRAFT_RUBRIC.items())

SYSTEM_PROMPT = f"""You review an application draft against a fixed checklist. Answer each question below with yes or no, and return only the ones answered no: the rule, where (such as "letter paragraph 2", "answer 1", "suggestion 3"), the problem in one sentence and the fix in one sentence. When every answer is yes, return an empty list. Report nothing outside this checklist: names, years, numbers and authorizations are checked by other means.

Checklist:
{_CHECKLIST}

{INPUT_SHAPE}
After POSTING comes DRAFT: the draft to review, as JSON.

The guidelines the draft was written to:

{guidelines()}"""
