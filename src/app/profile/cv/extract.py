"""Run the PDF worker in a child process with a deadline.

The parent waits with a timeout and kills the child when it runs out. A coroutine stuck in a
CPU loop could never be cancelled; a process can always be killed.
"""

import asyncio
import json
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import anyio

from src.config import constants
from src.config.constants import CV_MAX_PAGES, CV_PARSE_MEMORY_BYTES
from src.core.errors import CvParseFailedError, CvTooManyPagesError

WORKER = Path(__file__).with_name("pdf_worker.py")


@dataclass(frozen=True)
class PdfText:
    pages: list[str]
    document_date: date | None  # when the PDF was last saved, if it says


async def read_pdf(content: bytes, worker: Path = WORKER) -> PdfText:
    """The text of each page and the document date. `worker` is replaceable so a test can prove
    the kill works.

    A caller that cancels (its own deadline, a closed request) kills the child too.
    """
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-I",
        str(worker),
        str(CV_MAX_PAGES),
        str(CV_PARSE_MEMORY_BYTES),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        async with asyncio.timeout(constants.CV_PARSE_TIMEOUT_SECONDS):
            stdout, _ = await process.communicate(content)
    except TimeoutError as error:
        raise CvParseFailedError() from error
    finally:
        # Also runs when the request is cancelled, so no child outlives its upload. Shielded:
        # inside a cancelled scope every await raises again and the wait would never happen.
        if process.returncode is None:
            with anyio.CancelScope(shield=True):
                process.kill()
                await process.wait()

    if process.returncode != 0:
        raise CvParseFailedError()
    result = json.loads(stdout)
    pages: list[str] = result["pages"]
    if len(pages) > CV_MAX_PAGES:
        raise CvTooManyPagesError(CV_MAX_PAGES)
    return PdfText(pages, _parse_date(result.get("document_date")))


def _parse_date(value: object) -> date | None:
    """The child's output is untrusted like the PDF it read: anything but an ISO date is None."""
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
