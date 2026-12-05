"""The line the user types, read with a small editor instead of `input()`.

`input()` printed arrow keys as raw escape codes, garbled backspace across wrapped lines and
sent every line of a pasted posting as its own message. Here Enter sends; Alt+Enter (Esc, then
Enter) adds a line break; a paste stays whole; arrows and history work. Terminals send the
same bytes for Enter and Shift+Enter, so Shift+Enter breaks a line only where the editor maps
it to Esc+Enter (the README has the VS Code keybinding).

A long paste is held aside and shown in the editor as one marker, "[Pasted text #1: 62 lines,
3,002 characters]", which is replaced by the text itself when the message is sent: the editor
shows at most a screenful, so a posting taller than the terminal showed only its last lines and
looked cut although it was sent whole. The user can still type around the marker. Terminals
announce a paste (bracketed paste: VS Code, Windows Terminal), which is how it is told apart
from typing.

History and held pastes live in memory only: a file would keep the user's profile answers and
postings on disk.
"""

from prompt_toolkit import PromptSession
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings, KeyPressEvent
from prompt_toolkit.keys import Keys

PROMPT = "you> "
# A paste longer than this is held aside behind a marker; a shorter one is typed in, editable.
INLINE_PASTE_MAX_LINES = 8
INLINE_PASTE_MAX_CHARS = 800


class InputBox:
    """The editor and the pastes it holds aside, for one client session."""

    def __init__(self) -> None:
        self._pastes: dict[str, str] = {}  # marker -> pasted text; kept so history recalls work
        self.session: PromptSession[str] = PromptSession(
            PROMPT, multiline=True, key_bindings=self._key_bindings(), history=InMemoryHistory()
        )

    async def read(self) -> str | None:
        """The next message, markers replaced by their text and stripped; None when the user
        leaves with Ctrl-D. Ctrl-C clears the line and asks again, as a shell does."""
        while True:
            try:
                return self.expand(await self.session.prompt_async()).strip()
            except KeyboardInterrupt:
                continue
            except EOFError:
                return None

    def hold(self, text: str) -> str:
        """Keep a long paste aside and return the marker that stands for it in the editor."""
        lines = len(text.splitlines()) or 1
        marker = f"[Pasted text #{len(self._pastes) + 1}: {lines} lines, {len(text):,} characters]"
        self._pastes[marker] = text
        return marker

    def expand(self, message: str) -> str:
        """The message as sent: every marker still whole in it becomes its text. A marker the
        user partly deleted is no longer one, and stays as typed."""
        for marker, text in self._pastes.items():
            message = message.replace(marker, text)
        return message

    def _key_bindings(self) -> KeyBindings:
        bindings = KeyBindings()

        @bindings.add("enter")
        def _send(event: KeyPressEvent) -> None:
            event.current_buffer.validate_and_handle()

        @bindings.add("escape", "enter")  # what Alt+Enter, and a mapped Shift+Enter, send
        def _new_line(event: KeyPressEvent) -> None:
            event.current_buffer.insert_text("\n")

        @bindings.add(Keys.BracketedPaste)
        def _paste(event: KeyPressEvent) -> None:
            # Line endings as prompt_toolkit's own paste handler normalizes them.
            text = event.data.replace("\r\n", "\n").replace("\r", "\n")
            if _is_long(text):
                text = self.hold(text)
            event.current_buffer.insert_text(text)

        return bindings


def _is_long(text: str) -> bool:
    return len(text.splitlines()) > INLINE_PASTE_MAX_LINES or len(text) > INLINE_PASTE_MAX_CHARS
