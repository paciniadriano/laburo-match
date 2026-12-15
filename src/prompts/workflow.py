"""Host-facing texts, assembled from the shared fragments.

`server_instructions` is sent at connection time (and injected by the terminal client into
its system prompt): short, every flow in a line. The prompts carry one flow step by step, with
the places where the host must stop and wait for the user; `get_workflow_instructions` returns
the same texts for hosts that do not show prompts.
"""

from typing import Literal

from src.prompts import fragments

Workflow = Literal["setup_profile", "review_jobs"]


def server_instructions() -> str:
    lines = [
        f"{fragments.PURPOSE} {fragments.CAPABILITIES}",
        fragments.PROFILE_SETUP_SUMMARY + " If a tool returns PROFILE_REQUIRED, set it up first.",
        fragments.SEARCH_SUMMARY,
        f"{fragments.REVIEW_SUMMARY} {fragments.DRAFT_SUMMARY}",
        fragments.WORKFLOW_SUMMARY,
        *fragments.HOST_RULES,
    ]
    return "\n".join(lines)


def setup_profile_prompt() -> str:
    return _recipe(
        "Help the user set up their profile from their CV.", fragments.PROFILE_SETUP_STEPS
    )


def review_jobs_prompt() -> str:
    return _recipe(
        "Help the user find jobs they can apply to and review them.", fragments.REVIEW_STEPS
    )


def workflow_text(workflow: Workflow) -> str:
    """One workflow's full recipe: what both the prompt and the tool return."""
    return setup_profile_prompt() if workflow == "setup_profile" else review_jobs_prompt()


def _recipe(goal: str, steps: tuple[str, ...]) -> str:
    lines = [
        f"{fragments.PURPOSE} {fragments.CAPABILITIES}",
        f"{goal} Follow these steps in order:",
        *steps,
        "Rules:",
        *fragments.HOST_RULES,
    ]
    return "\n".join(lines)
