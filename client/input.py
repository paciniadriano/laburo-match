"""The line the user types, read with a small editor instead of `input()`.

`input()` printed arrow keys as raw escape codes, garbled backspace across wrapped lines and
sent every line of a pasted posting as its own message. Here Enter sends; Alt+Enter (Esc, then
Enter) adds a line break; a paste stays whole; arrows and history work. Terminals send the
same bytes for Enter and Shift+Enter, so Shift+Enter breaks a line only where the editor maps
it to Esc+Enter (the README has the VS Code keybinding).

History lives in memory only: a file would keep the user's profile answers on disk.
"""

from prompt_toolkit import PromptSession
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent

PROMPT = "you> "


def _key_bindings() -> KeyBindings:
    bindings = KeyBindings()

    @bindings.add("enter")
    def _send(event: KeyPressEvent) -> None:
        event.current_buffer.validate_and_handle()

    @bindings.add("escape", "enter")  # what Alt+Enter, and a mapped Shift+Enter, send
    def _new_line(event: KeyPressEvent) -> None:
        event.current_buffer.insert_text("\n")

    return bindings


def make_session() -> PromptSession[str]:
    """Multiline so a paste keeps its line breaks; Enter is rebound to send."""
    return PromptSession(
        PROMPT, multiline=True, key_bindings=_key_bindings(), history=InMemoryHistory()
    )


async def read_message(session: PromptSession[str]) -> str | None:
    """The next message, stripped; None when the user leaves with Ctrl-D. Ctrl-C clears the
    line and asks again, as a shell does."""
    while True:
        try:
            return (await session.prompt_async()).strip()
        except KeyboardInterrupt:
            continue
        except EOFError:
            return None
