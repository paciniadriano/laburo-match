"""Host-facing texts, assembled from the shared fragments.

`server_instructions` is sent at connection time (and injected by the terminal client into
its system prompt): short, every flow in a line. The prompts carry one flow step by step, with
the places where the host must stop and wait for the user.
"""

from src.prompts import fragments


def server_instructions() -> str:
    lines = [
        fragments.PURPOSE,
        fragments.PROFILE_SETUP_SUMMARY + " If a tool returns PROFILE_REQUIRED, set it up first.",
        fragments.SEARCH_SUMMARY,
        *fragments.HOST_RULES,
    ]
    return "\n".join(lines)


def setup_profile_prompt() -> str:
    lines = [
        fragments.PURPOSE,
        "Help the user set up their profile from their CV. Follow these steps in order:",
        *fragments.PROFILE_SETUP_STEPS,
        "Rules:",
        *fragments.HOST_RULES,
    ]
    return "\n".join(lines)
