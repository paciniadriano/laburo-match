"""The client's input box, driven with prompt_toolkit's pipe input: no real terminal."""

from prompt_toolkit.application import create_app_session
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput

from client.input import echo, make_session, read_message

ENTER = "\r"
ALT_ENTER = "\x1b\r"
PASTE_START, PASTE_END = "\x1b[200~", "\x1b[201~"


async def _read(keys: str) -> str | None:
    with create_pipe_input() as pipe, create_app_session(input=pipe, output=DummyOutput()):
        pipe.send_text(keys)
        return await read_message(make_session())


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


def test_a_short_message_is_echoed_whole_under_the_prompt():
    assert echo("1- Docker: yes\n2- AWS: no") == "you> 1- Docker: yes\n     2- AWS: no"


def test_a_long_paste_is_echoed_by_its_first_lines_and_its_size():
    """The editor shows at most a screenful: a tall paste looked cut although it was sent whole."""
    posting = "\n".join(f"line {n}" for n in range(1, 63))

    assert echo(posting) == (
        "you> line 1\n     line 2\n     line 3\n"
        f"     … (62 lines, {len(posting):,} characters sent)"
    )
