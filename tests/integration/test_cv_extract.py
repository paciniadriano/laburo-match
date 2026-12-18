"""PDF text extraction in a child process: real parser, real processes, fictional PDFs only."""

import os
from datetime import date
from pathlib import Path

import anyio
import pytest

from src.app.profile.cv import extract
from src.app.profile.cv.extract import read_pdf
from src.app.profile.cv.hidden_links import LINKS_LABEL
from src.app.profile.cv.intake import read_cv_pages
from src.app.profile.cv.text_quality import ensure_readable
from src.core.errors import (
    CvParseFailedError,
    CvScannedError,
    CvTooManyPagesError,
    CvUnreadableError,
)
from tests.pdf_factory import CV_PAGE, make_pdf

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"


@pytest.mark.parametrize("name", ["sample_cv.pdf", "hard/two_column.pdf"])
async def test_text_based_cvs_are_read(name: str):
    pages = (await read_pdf((SAMPLES / name).read_bytes())).pages
    ensure_readable(pages)
    assert "React" in "".join(pages)


async def test_justified_lines_are_read_in_order():
    # Each tab is a wide justified space. With pdfminer's default margin the left halves came
    # out as one column and the right halves as another, mixing the sentences.
    page = "\n".join(
        [
            "Led the QA team\tof the payments platform",
            "Cut the release\tbugs by half in a year",
            "Wrote the test\tplan for every sprint",
        ]
    )

    text = (await read_pdf(make_pdf([page]))).pages[0]

    lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
    assert lines == [
        "Led the QA team of the payments platform",
        "Cut the release bugs by half in a year",
        "Wrote the test plan for every sprint",
    ]


@pytest.mark.parametrize(
    ("mod_date", "expected"),
    [
        ("D:20140206094544-03'00'", date(2014, 2, 6)),
        ("", None),  # no /Info at all
        ("D:1985", None),  # unreadable
        ("D:19800101000000", None),  # before PDF CVs existed: a wrong clock, not a date
    ],
)
async def test_the_document_date_bounds_an_old_cv(mod_date: str, expected: date | None):
    pdf = await read_pdf(make_pdf([CV_PAGE], mod_date=mod_date))

    assert pdf.document_date == expected


GITHUB = "https://github.com/ana-example"
WRITTEN = "https://ana-example.dev"
LINKS = (GITHUB, WRITTEN, "mailto:ana@example.com", "https://wa.me/5491155550000")


async def test_the_worker_returns_only_web_links():
    pdf = await read_pdf(make_pdf([CV_PAGE], links=LINKS))

    assert pdf.links == (GITHUB, WRITTEN, "https://wa.me/5491155550000")


async def test_only_the_hidden_link_reaches_the_cv_text():
    # "GitHub" shows no address; the portfolio is written; the mail and WhatsApp links carry
    # contact data.
    page = f"{CV_PAGE}\nGitHub\nPortfolio: {WRITTEN}"

    pages, _ = await read_cv_pages(make_pdf([page], links=LINKS))

    assert pages[-1].rstrip().endswith(f"{LINKS_LABEL} {GITHUB}")
    assert "mailto" not in pages[-1] and "wa.me" not in pages[-1]


async def test_links_do_not_make_a_pdf_without_text_readable():
    with pytest.raises(CvScannedError):
        await read_cv_pages(make_pdf([""], links=(GITHUB,)))


def _worker_answering(tmp_path: Path, links: str) -> Path:
    """A worker whose answer is the given JSON for `links`, like a hostile or broken one."""
    worker = tmp_path / "links.py"
    worker.write_text(
        "import json, sys\nsys.stdin.buffer.read()\n"
        f"json.dump({{'pages': ['text'], 'links': {links}}}, sys.stdout)\n"
    )
    return worker


async def test_the_worker_links_are_checked_like_untrusted_data(tmp_path: Path):
    links = repr(
        [GITHUB, 7, "javascript:alert(1)", "https://a b.dev", "https://x.dev/" + "a" * 300]
        + [f"https://site{i}.dev" for i in range(30)]
    )

    pdf = await read_pdf(make_pdf([CV_PAGE]), worker=_worker_answering(tmp_path, links))

    assert pdf.links[0] == GITHUB
    assert len(pdf.links) == 20
    assert all(link.startswith("https://") and " " not in link for link in pdf.links)
    assert not any(len(link) > 300 for link in pdf.links)


async def test_a_worker_answer_without_a_list_of_links_gives_none(tmp_path: Path):
    worker = _worker_answering(tmp_path, "'https://github.com/ana-example'")

    assert (await read_pdf(make_pdf([CV_PAGE]), worker=worker)).links == ()


async def test_a_scanned_cv_is_rejected_before_any_llm_call():
    pages = (await read_pdf((SAMPLES / "hard/scanned.pdf").read_bytes())).pages
    with pytest.raises(CvScannedError):
        ensure_readable(pages)


async def test_a_cv_whose_fonts_map_to_no_characters_is_rejected():
    pages = (await read_pdf((SAMPLES / "hard/garbled.pdf").read_bytes())).pages
    with pytest.raises(CvUnreadableError):
        ensure_readable(pages)


async def test_ten_pages_pass_and_eleven_are_too_many():
    assert len((await read_pdf(make_pdf([CV_PAGE] * 10))).pages) == 10
    with pytest.raises(CvTooManyPagesError):
        await read_pdf(make_pdf([CV_PAGE] * 11))


async def test_bytes_that_only_start_like_a_pdf_fail_cleanly():
    with pytest.raises(CvParseFailedError):
        await read_pdf(b"%PDF-1.7\nthis is not really a pdf")


def _hanging_worker(tmp_path: Path) -> tuple[Path, Path]:
    """A worker stuck in a CPU loop, like a parser on a hostile PDF. It records its pid."""
    pid_file = tmp_path / "pid"
    worker = tmp_path / "hang.py"
    worker.write_text(
        f"import os, pathlib\npathlib.Path({str(pid_file)!r}).write_text(str(os.getpid()))\n"
        "while True:\n    pass\n"
    )
    return worker, pid_file


def _is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)  # signal 0 only checks that the process exists
    except ProcessLookupError:
        return False
    return True


async def test_a_worker_past_the_deadline_is_killed(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(extract.constants, "CV_PARSE_TIMEOUT_SECONDS", 0.5)
    worker, pid_file = _hanging_worker(tmp_path)

    with anyio.fail_after(5):  # the test itself never hangs
        with pytest.raises(CvParseFailedError):
            await read_pdf(make_pdf([CV_PAGE]), worker=worker)
    assert not _is_alive(int(pid_file.read_text()))


async def test_a_cancelled_upload_kills_its_worker(tmp_path: Path):
    # Cancelled from outside (the request closed), through an anyio scope like FastMCP's.
    worker, pid_file = _hanging_worker(tmp_path)

    with pytest.raises(TimeoutError):
        with anyio.fail_after(0.5):
            await read_pdf(make_pdf([CV_PAGE]), worker=worker)
    assert not _is_alive(int(pid_file.read_text()))
