"""The registry of LLM tasks.

Every call to a model is a named task declared here: its prompt, its output contract and its
parameters. Callers say `llm.run("job_extraction", text)` and never touch a provider.
`temperature` is deliberately absent: the base model rejects it with a 400.
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from src.llm.prompts import draft_edit, draft_write, eligibility_baseline, profile_update_parse
from src.llm.prompts.job_extraction import SYSTEM_PROMPT as JOB_EXTRACTION_PROMPT
from src.llm.prompts.job_qa import SYSTEM_PROMPT as JOB_QA_PROMPT
from src.llm.prompts.profile_build import SYSTEM_PROMPT as PROFILE_BUILD_PROMPT
from src.llm.prompts.requirement_linking import SYSTEM_PROMPT as REQUIREMENT_LINKING_PROMPT
from src.llm.prompts.requirement_split import SYSTEM_PROMPT as REQUIREMENT_SPLIT_PROMPT
from src.models.atom_linking import AtomLinking
from src.models.cv_profile import CvProfileDraft
from src.models.drafting import DraftContent
from src.models.eligibility_baseline import BaselineVerdict
from src.models.job_facts import JobFacts
from src.models.posting_qa import PostingAnswer
from src.models.profile_update import ProfileDiff
from src.models.requirement_split import RequirementSplit


@dataclass(frozen=True)
class LLMTask:
    name: str
    system_prompt: str  # stable prefix: no dates, ids or user data
    output_schema: type[BaseModel]
    # Tag that fences the untrusted input in the user message, e.g. "posting".
    input_tag: str
    # (input, expected JSON) pairs, also part of the stable prefix.
    few_shots: tuple[tuple[str, str], ...] = ()
    model: str = ""  # an explicit model (eval variants); "" = the one `model_setting` names
    # The setting the model comes from: every task uses the base model but the letter's.
    model_setting: Literal["llm_base_model", "llm_draft_model"] = "llm_base_model"
    # `minimal` is rejected by the base model; `none` and `low` work.
    reasoning_effort: Literal["none", "low", "medium", "high"] = "low"
    # Includes reasoning tokens. Set on the tasks that run inside a screening round, from their
    # largest real answers: a runaway answer then fails fast instead of using the whole round.
    max_output_tokens: int | None = None


JOB_EXTRACTION = LLMTask(
    name="job_extraction",
    system_prompt=JOB_EXTRACTION_PROMPT,
    output_schema=JobFacts,
    input_tag="posting",
    # Without reasoning the eligibility eval scored the same as with `low` and requirements
    # agreed as often with the matching labels, while an extraction took ~6 s instead of ~10 s,
    # so a screening round judges more jobs.
    reasoning_effort="none",
    # Visible JSON of 66 real postings: p50 943, max 1,685 tokens (21 requirements); the
    # longest answer measured without reasoning was 3,656. 4,000 is also about what a 25 s
    # round can generate (~170 tokens/s).
    max_output_tokens=4000,
)

PROFILE_BUILD = LLMTask(
    name="profile_build",
    system_prompt=PROFILE_BUILD_PROMPT,
    output_schema=CvProfileDraft,
    input_tag="cv",
)

PROFILE_UPDATE_PARSE = LLMTask(
    name="profile_update_parse",
    system_prompt=profile_update_parse.SYSTEM_PROMPT,
    output_schema=ProfileDiff,
    input_tag="profile_update",
    few_shots=((profile_update_parse.EXAMPLE_INPUT, profile_update_parse.EXAMPLE_OUTPUT),),
)

REQUIREMENT_SPLIT = LLMTask(
    name="requirement_split",
    system_prompt=REQUIREMENT_SPLIT_PROMPT,
    output_schema=RequirementSplit,
    input_tag="requirements",
    max_output_tokens=1500,  # visible answer of 93 real splits: p90 224, max 308 tokens
)

REQUIREMENT_LINKING = LLMTask(
    name="requirement_linking",
    system_prompt=REQUIREMENT_LINKING_PROMPT,
    output_schema=AtomLinking,
    input_tag="linking",
    max_output_tokens=2000,  # visible answer of 138 real linkings: p90 323, max 397 tokens
)

JOB_QA = LLMTask(
    name="job_qa",
    system_prompt=JOB_QA_PROMPT,
    output_schema=PostingAnswer,
    input_tag="job_question",
    max_output_tokens=1500,  # a short answer and up to 3 quotes; the rest is reasoning
)

# The draft tasks run on request, one job at a time, never inside a screening round. Their caps
# only stop a runaway answer. They run on LLM_DRAFT_MODEL, a larger model by default: in the
# letter experiment (phase 7.1, 2026-12-11) the user, reading blind, would send its letter in 5
# of 5 postings and none of the base model's, for about $0.04 and 10 s more per letter.

DRAFT_WRITE = LLMTask(
    name="draft_write",
    system_prompt=draft_write.SYSTEM_PROMPT,
    output_schema=DraftContent,
    input_tag="draft",
    model_setting="llm_draft_model",
    max_output_tokens=6000,
)

DRAFT_EDIT = LLMTask(
    name="draft_edit",
    system_prompt=draft_edit.SYSTEM_PROMPT,
    output_schema=DraftContent,
    input_tag="draft",
    model_setting="llm_draft_model",
    max_output_tokens=6000,
)

# Eval only: the model alone deciding eligibility, measured against extraction + rules in code
# (phase 7.4). The same base model, with reasoning, since it decides where extraction only reads.
ELIGIBILITY_BASELINE = LLMTask(
    name="eligibility_baseline",
    system_prompt=eligibility_baseline.SYSTEM_PROMPT,
    output_schema=BaselineVerdict,
    input_tag="eligibility",
    max_output_tokens=2000,
)

LLM_TASKS: dict[str, LLMTask] = {
    task.name: task
    for task in (
        JOB_EXTRACTION,
        PROFILE_BUILD,
        PROFILE_UPDATE_PARSE,
        REQUIREMENT_SPLIT,
        REQUIREMENT_LINKING,
        JOB_QA,
        DRAFT_WRITE,
        DRAFT_EDIT,
        ELIGIBILITY_BASELINE,
    )
}


def get_task(name: str) -> LLMTask:
    try:
        return LLM_TASKS[name]
    except KeyError:
        raise KeyError(f"Unknown LLM task {name!r}. Known tasks: {sorted(LLM_TASKS)}") from None
