"""A pasted posting is cleaned before anything reads it; the link is only a reference."""

import pytest

from src.app.jobs.pasted import (
    checked_company,
    checked_text,
    checked_url,
    clean_pasted_text,
    split_title,
)
from src.config.constants import JOB_TEXT_MAX_CHARS, PASTED_TITLE_MAX_CHARS
from src.core.errors import InvalidInputError


def test_a_page_source_becomes_plain_text_without_its_scripts():
    html = "<h1>Frontend Engineer</h1><p>Remote.</p><script>steal()</script><ul><li>React</li></ul>"

    assert clean_pasted_text(html) == "Frontend Engineer\nRemote.\n- React"


def test_invisible_characters_that_could_hide_text_are_removed():
    """Zero-width and other format or control characters show nothing to a person."""
    text = "Front​end⁠ Engineer﻿\n\x07Remote‮."

    assert clean_pasted_text(text) == "Frontend Engineer\nRemote."


def test_line_endings_and_blank_runs_are_tidied_and_the_size_capped():
    assert clean_pasted_text("Title\r\n\r\n\r\n\r\nBody  \r\n") == "Title\n\nBody"
    assert len(clean_pasted_text("x" * (JOB_TEXT_MAX_CHARS + 10))) == JOB_TEXT_MAX_CHARS


@pytest.mark.parametrize(
    "text", ["", "   \n ", "https://www.linkedin.com/jobs/view/1", "www.x.com/j"]
)
def test_no_text_or_only_a_link_asks_for_the_text(text: str):
    with pytest.raises(InvalidInputError, match="does not open links"):
        checked_text(text)


def test_the_link_is_kept_only_when_it_is_an_http_link():
    assert checked_url("  https://jobs.example.com/1 ") == "https://jobs.example.com/1"
    assert checked_url("") == ""
    for bad in ("javascript:alert(1)", "ftp://x.com/a", "https://", "x" * 3000):
        with pytest.raises(InvalidInputError):
            checked_url(bad)


def test_the_first_line_is_the_title_and_title_plus_body_is_the_text():
    assert split_title("Frontend Engineer\n\nRemote.") == ("Frontend Engineer", "Remote.")
    long_line = "a" * (PASTED_TITLE_MAX_CHARS + 50)
    title, body = split_title(long_line)
    assert len(title) == PASTED_TITLE_MAX_CHARS + 1 and title.endswith("…")
    assert body == long_line  # nothing the model should read is lost


def test_the_company_is_kept_only_when_the_text_writes_it():
    text = "AI Engineer\n\nAcciona IT\nMartínez, Argentina\nBuscamos un AI Engineer."

    assert checked_company("  Acciona   IT ", text) == "Acciona IT"
    assert checked_company("acciona it", text) == "acciona it"  # case ignored, as written by host
    assert checked_company("Acciona IT S.A.", text) == ""  # not in the text: never guessed
    assert checked_company("Accenture", text) == ""
    assert checked_company("Acciona", text) == "Acciona"  # whole words of the text
    assert checked_company("", text) == ""
