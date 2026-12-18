"""Add to a CV's text the links it shows only behind a word.

A template may write "GitHub" and keep "https://github.com/ana" in the clickable area alone.
The text is all the reading and the letters see, and a letter may name only a link it read,
so such a link could never reach a letter that asks for one. One line at the end carries them;
links the text already writes are not repeated.
"""

from collections.abc import Sequence

from src.app.profile.personal_data import looks_personal
from src.core.links import links_in

LINKS_LABEL = "Links:"


def with_hidden_links(pages: Sequence[str], links: Sequence[str]) -> list[str]:
    """The pages, the last one ending in one "Links: …" line when the PDF links addresses its
    text does not write. A link with a personal identifier (a phone in a WhatsApp link, an
    email) is left out: the CV's reading never keeps one. Added after the readability check,
    so a scanned PDF cannot pass it on its links alone."""
    if not pages:
        return list(pages)
    written = links_in("\n".join(pages))
    hidden = [
        link
        for link in dict.fromkeys(links)
        if links_in(link) and not links_in(link) <= written and not looks_personal(link)
    ]
    if not hidden:
        return list(pages)
    last = f"{pages[-1].rstrip()}\n{LINKS_LABEL} {', '.join(hidden)}\n"
    return [*pages[:-1], last]
