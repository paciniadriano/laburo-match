"""Child process: read PDF bytes from stdin, write the text of each page as JSON to stdout.

It runs in its own process, started with `python -I`, so a malicious or broken PDF that loops
or eats memory can be killed by the parent without touching the server. It imports nothing
from `src/` on purpose: isolated mode does not put the project on the import path.

Usage: python -I pdf_worker.py <max_pages> <memory_bytes>
"""

import io
import json
import resource
import sys

# How far apart (in character widths) two glyphs may be and still sit on one line. Justified
# text stretches its spaces past pdfminer's default of 2, which split one sentence into pieces
# and printed them out of order; 4 kept every real CV tested in order and changed no text of
# the others (sample, two-column and design-tool CVs alike).
CHAR_MARGIN = 4.0


def extract_pages(content: bytes, max_pages: int) -> list[str]:
    """One string per page, in reading order by position. Stops one page past the cap: the
    parent only needs to know the cap was exceeded, not how long the whole file is."""
    from pdfminer.high_level import extract_pages as pdfminer_pages
    from pdfminer.layout import LAParams, LTTextContainer

    pages: list[str] = []
    for page in pdfminer_pages(io.BytesIO(content), laparams=LAParams(char_margin=CHAR_MARGIN)):
        pages.append("".join(el.get_text() for el in page if isinstance(el, LTTextContainer)))
        if len(pages) > max_pages:
            break
    return pages


def main() -> None:
    max_pages, memory_bytes = int(sys.argv[1]), int(sys.argv[2])
    # Above this the OS refuses more memory and the parser fails here, not in the server.
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    pages = extract_pages(sys.stdin.buffer.read(), max_pages)
    json.dump({"pages": pages}, sys.stdout)


if __name__ == "__main__":
    main()
