"""Links in free text, read one way everywhere.

A letter may only carry a link found in what its writer read, and a CV's hidden links are
added to its text only when the text does not already write them: both compare links in the
same form, so they live here rather than in either domain.
"""

import re

# A link: with its scheme, from "www.", or a lowercase host followed by a path
# ("github.com/user/repo"). A bare host ("martina.dev") is not read as one: telling it from a
# name needs a list of domain endings, and names have them too ("Socket.io", "ASP.NET").
LINK = re.compile(r"(?:https?://|www\.)[^\s<>\"]+|\b[a-z0-9-]+(?:\.[a-z0-9-]+)+/[^\s<>\"]*")
LINK_END = ".,;:!?)]'\"”»"  # punctuation after a link belongs to the sentence


def links_in(text: str) -> set[str]:
    """The links of a text, in the form they are compared in: "https://www.GitHub.com/ana/"
    and "github.com/ana" are one link."""
    keys: set[str] = set()
    for match in LINK.finditer(text):
        link = match.group(0).rstrip(LINK_END).lower()
        link = re.sub(r"^https?://", "", link).removeprefix("www.")
        keys.add(link.rstrip("/"))
    return keys


def link_tail(link: str) -> str:
    """The sentence's punctuation the link pattern took ("…/repo." ends the clause)."""
    return link[len(link.rstrip(LINK_END)) :]
