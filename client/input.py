"""The line the user types, read with a small editor instead of `input()`.

`input()` printed arrow keys as raw escape codes, garbled backspace across wrapped lines and
sent every line of a pasted posting as its own message. Here Enter sends; Alt+Enter (Esc, then
Enter) adds a line break; a paste stays whole; arrows and history work. Terminals send the
same bytes for Enter and Shift+Enter, so Shift+Enter breaks a line only where the editor maps
it to Esc+Enter (the README has the VS Code keybinding).

History lives in memory only: a file would keep the user's profile answers on disk.

The editor can show at most a screenful: a pasted posting taller than the terminal left only
its last lines on screen, so it looked cut although it was sent whole. The editor is erased on
Enter and the client prints its own echo instead: short messages whole, long ones by their
first lines and their size.
"""

from prompt_toolkit import PromptSession
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent

PROMPT = "you> "
ECHO_MAX_LINES = 8  # a longer message is echoed by its first lines and its size
ECHO_HEAD_LINES = 3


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
        PROMPT,
        multiline=True,
        key_bindings=_key_bindings(),
        history=InMemoryHistory(),
        erase_when_done=True,  # `echo` prints what was sent, whole or summed up
    )


def echo(message: str) -> str:
    """What stays on screen for a sent message: all of it when short, else its first lines and
    how much was sent, so a long paste is visibly whole."""
    lines = message.splitlines()
    if len(lines) <= ECHO_MAX_LINES:
        return PROMPT + message.replace("\n", "\n" + " " * len(PROMPT))
    head = ("\n" + " " * len(PROMPT)).join(lines[:ECHO_HEAD_LINES])
    size = f"{len(lines)} lines, {len(message):,} characters sent"
    return f"{PROMPT}{head}\n{' ' * len(PROMPT)}… ({size})"


async def read_message(session: PromptSession[str]) -> str | None:
    """The next message, stripped; None when the user leaves with Ctrl-D. Ctrl-C clears the
    line and asks again, as a shell does."""
    while True:
        try:
            message = (await session.prompt_async()).strip()
            if message:
                print(echo(message))
            return message
        except KeyboardInterrupt:
            continue
        except EOFError:
            return None
