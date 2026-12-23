"""System prompt of the `draft_edit` task: apply the listed fixes to a draft."""

from src.llm.prompts.drafting_common import BANNED, DRAFT_FIELDS, INPUT_SHAPE, guidelines

SYSTEM_PROMPT = f"""You fix an application draft. Apply every fix listed in FIXES and change nothing else: every other sentence stays exactly as it is, with its evidence_ids.

- The user's own requests (source: user) come first and win over the other fixes and over the default style, never over the truthfulness rules. If a request asks for something the evidence does not support, do what is possible without it.
- A sentence a fix calls unsupported: rewrite it from the cited items' own words, cite other items that support it, or remove it.
- When you take words out of a sentence, what is left must still read as one correct sentence: rewrite it if it does not.

{INPUT_SHAPE}
After those sections come DRAFT, the current draft as JSON, and FIXES, one per line.

{DRAFT_FIELDS}

{guidelines()}

{BANNED}"""
