"""Child process: read PDF bytes from stdin, write each page's text and the document date as
JSON to stdout.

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


def document_date(content: bytes) -> str | None:
    """When the PDF was last saved, as "YYYY-MM-DD", or None if it does not say.

    An old CV that says "present" means present *then*: this date bounds it. PDF dates look
    like "D:20140206094544-03'00'". Anything odd gives None, never an error: the date only
    narrows a count, and the user confirms ongoing jobs anyway.
    """
    from pdfminer.pdfdocument import PDFDocument
    from pdfminer.pdfparser import PDFParser
    from pdfminer.pdftypes import resolve1

    try:
        info = PDFDocument(PDFParser(io.BytesIO(content))).info
        for key in ("ModDate", "CreationDate"):
            for entry in info:
                raw = resolve1(entry.get(key))
                if isinstance(raw, bytes):
                    raw = raw.decode("latin-1")
                if isinstance(raw, str):
                    digits = raw.removeprefix("D:")[:8]
                    if len(digits) == 8 and digits.isdigit() and digits >= "19900101":
                        return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"
    except Exception:  # metadata is optional; a broken one must not fail the upload
        return None
    return None


def link_targets(content: bytes, max_pages: int) -> list[str]:
    """The web addresses the PDF's clickable areas open, in page order, each once.

    A template may show "GitHub" and keep the address only in the link, which the text never
    has; letters can name only links they read. Only http(s): a mailto or tel link carries
    contact data the CV's reading must not keep. Anything odd gives fewer links, never an
    error: the text is what the CV is read from.
    """
    from pdfminer.pdfdocument import PDFDocument
    from pdfminer.pdfpage import PDFPage
    from pdfminer.pdfparser import PDFParser
    from pdfminer.pdftypes import resolve1

    found: list[str] = []
    try:
        document = PDFDocument(PDFParser(io.BytesIO(content)))
        for number, page in enumerate(PDFPage.create_pages(document)):
            if number >= max_pages:
                break
            for annotation in resolve1(page.annots) or []:
                action = resolve1(resolve1(annotation).get("A"))
                uri = resolve1(action.get("URI")) if isinstance(action, dict) else None
                if isinstance(uri, bytes):
                    uri = uri.decode("utf-8", "replace")
                if isinstance(uri, str) and uri.strip().lower().startswith(("http://", "https://")):
                    found.append(uri.strip())
    except Exception:  # links are extra; a broken annotation must not fail the upload
        return list(dict.fromkeys(found))
    return list(dict.fromkeys(found))


def main() -> None:
    max_pages, memory_bytes = int(sys.argv[1]), int(sys.argv[2])
    # Above this the OS refuses more memory and the parser fails here, not in the server.
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    content = sys.stdin.buffer.read()
    pages = extract_pages(content, max_pages)
    json.dump(
        {
            "pages": pages,
            "document_date": document_date(content),
            "links": link_targets(content, max_pages),
        },
        sys.stdout,
    )


if __name__ == "__main__":
    main()
