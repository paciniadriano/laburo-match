"""Job portals the server never fetches or scrapes: the single list.

Their terms forbid it, and the server never fetches a posting URL anyway. The list tells hosts to
ask the user to paste the text, and ranks apply links so that a company or ATS page comes before a
portal's.
"""

from urllib.parse import urlsplit

# The brand as a whole label of the host, so `ar.indeed.com` and `indeed.com.ar` both match and
# `notlinkedin.com` does not.
BLOCKED_BRANDS = frozenset({"linkedin", "bumeran", "zonajobs", "computrabajo", "indeed"})


def is_known_site(url: str) -> bool:
    """True when the URL's host belongs to one of the blocked portals."""
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return False
    return any(label in BLOCKED_BRANDS for label in host.lower().split("."))
