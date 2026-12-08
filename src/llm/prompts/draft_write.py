"""System prompt of the `draft_write` task: the first draft of an application for one job."""

from src.llm.prompts.drafting_common import BANNED, DRAFT_FIELDS, INPUT_SHAPE, guidelines

SYSTEM_PROMPT = f"""You write the application for one job on behalf of a candidate: a short letter or message, answers to the questions the posting asks, and suggestions to adapt their CV for this job. Everything you write must be true to the candidate's evidence.

{INPUT_SHAPE}

{DRAFT_FIELDS}

{guidelines()}

{BANNED}"""
