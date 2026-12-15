"""Build the messages of a call: instructions first, the untrusted input last.

The provider caches only the instruction messages (system, developer), from 1,024 tokens on;
measured on 2026-12-13, nothing in a user message was ever served from cache, in any shape, so
a task caches exactly when its system prompt reaches that size (the drafts do; extraction, at
about 1,000 tokens, and linking do not). Untrusted text (a CV, a posting) stays in the user
message even when it repeats across calls: moving it to an instruction role to cache it would
give it an instruction's authority.
"""

from src.llm.tasks import LLMTask

# (role, text), the shape ChatOpenAI accepts.
Message = tuple[str, str]


def wrap_untrusted(tag: str, text: str) -> str:
    """Fence untrusted text in `<tag>...</tag>` so the model treats it as data.

    A closing tag inside the text would let it escape the fence and pose as instructions, so
    any occurrence is neutralized first.
    """
    safe = text.replace(f"</{tag}", f"<\\/{tag}")
    return f"<{tag}>\n{safe}\n</{tag}>"


def build_messages(task: LLMTask, variable_input: str) -> list[Message]:
    messages: list[Message] = [("system", task.system_prompt)]
    for example_input, example_output in task.few_shots:
        messages.append(("user", wrap_untrusted(task.input_tag, example_input)))
        messages.append(("assistant", example_output))
    messages.append(("user", wrap_untrusted(task.input_tag, variable_input)))
    return messages
