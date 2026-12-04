"""The client's input box, driven with prompt_toolkit's pipe input: no real terminal."""

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from client.input import InputBox

ENTER = "\r"
ALT_ENTER = "\x1b\r"
PASTE_START, PASTE_END = "\x1b[200~", "\x1b[201~"


async def _read(keys: str) -> str | None:
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        pipe.send_text(keys)
        return await InputBox().read()


async def test_enter_sends_the_message():
    assert await _read(f"find me jobs{ENTER}") == "find me jobs"


async def test_alt_enter_adds_a_line_break_and_enter_still_sends():
    assert await _read(f"1- Docker: yes{ALT_ENTER}2- AWS: no{ENTER}") == (
        "1- Docker: yes\n2- AWS: no"
    )


async def test_a_pasted_posting_stays_one_message():
    # input() sent every line of a pasted posting as its own message.
    pasted = f"{PASTE_START}Senior Developer\nRemote in LATAM\nReact, Node.js{PASTE_END}"
    assert await _read(f"{pasted}{ENTER}") == "Senior Developer\nRemote in LATAM\nReact, Node.js"


async def test_ctrl_d_leaves():
    assert await _read("\x04") is None


async def test_a_long_paste_shows_a_marker_and_is_sent_whole_with_what_was_typed_around_it():
    """The editor shows at most a screenful: a tall paste looked cut although it was sent
    whole, so it is held aside behind a marker until Enter."""
    posting = "\n".join(f"line {n}" for n in range(1, 63))

    sent = await _read(f"check this: {PASTE_START}{posting}{PASTE_END} can I apply?{ENTER}")

    assert sent == f"check this: {posting} can I apply?"


def test_the_marker_says_how_much_was_pasted_and_only_a_whole_marker_expands():
    box = InputBox()
    marker = box.hold("a\nb\nc")

    assert marker == "[Pasted text #1: 3 lines, 5 characters]"
    assert box.expand(f"see {marker}") == "see a\nb\nc"
    assert box.expand(f"see {marker[:-1]}") == f"see {marker[:-1]}"  # partly deleted: as typed


async def test_a_pasted_windows_line_ending_becomes_a_line_break():
    assert await _read(f"{PASTE_START}React\r\nRemote{PASTE_END}{ENTER}") == "React\nRemote"
