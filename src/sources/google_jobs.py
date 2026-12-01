"""Google Jobs through SerpApi (paid per search, needs a key).

This file is built in steps; so far it holds the two readers of what Google says about a posting.
"""

import base64
import binascii
import json
import re
from datetime import datetime, timedelta
from typing import Any

from src.core import clock
from src.sources.base import SourceJob, SourceModality

NAME = "google_jobs"

# "hace 27 días", "5 days ago", "17 hours ago": Google writes the age in the language of `hl`.
# A month is counted as 30 days: the text only says "2 months", so the day is a guess anyway.
_AGE = re.compile(
    r"^(?:hace\s+)?(?P<n>\d+)\s+(?P<unit>hora|horas|hour|hours|d[ií]a|d[ií]as|day|days"
    r"|semana|semanas|week|weeks|mes|meses|month|months)(?:\s+ago)?$",
    re.IGNORECASE,
)
_UNIT_DELTA = {
    "hora": timedelta(hours=1),
    "hour": timedelta(hours=1),
    "dia": timedelta(days=1),
    "day": timedelta(days=1),
    "semana": timedelta(weeks=1),
    "week": timedelta(weeks=1),
    "mes": timedelta(days=30),
    "month": timedelta(days=30),
}


def parse_posted_at(text: str | None) -> datetime | None:
    """The moment a posting was published, counted back from now; `None` when Google gave no
    age or one we do not understand. `None` never discards a job: an unknown age is not an old one.
    """
    if not text:
        return None
    match = _AGE.match(text.strip())
    if match is None:
        return None
    unit = match["unit"].lower().replace("í", "i")
    unit = "mes" if unit in ("mes", "meses") else unit.removesuffix("s")  # "mes" ends in "s"
    return clock.now() - int(match["n"]) * _UNIT_DELTA[unit]


def stable_external_id(job_id: str) -> str:
    """The posting's own id (`htidocid`), which is the same in every search that finds it.

    SerpApi's `job_id` is base64 JSON that also carries the search (`uule`, `gl`, `hl`, `fc`), so
    the same posting would get a different id in each search. If it cannot be decoded, the whole
    string is the best id left.
    """
    try:
        padded = job_id + "=" * (-len(job_id) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except binascii.Error, ValueError:  # UnicodeDecodeError and JSONDecodeError are ValueErrors
        return job_id
    htidocid = payload.get("htidocid") if isinstance(payload, dict) else None
    return htidocid if isinstance(htidocid, str) and htidocid else job_id


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def build_body(item: dict[str, Any]) -> str:
    """The description, then each of Google's highlight lists as a `[Title]` section, the layout
    the other source's bodies use so extraction reads both the same way."""
    blocks = [_text(item.get("description"))]
    highlights = item.get("job_highlights")
    for group in highlights if isinstance(highlights, list) else []:
        if not isinstance(group, dict):
            continue
        entries = group.get("items")
        lines = (
            [f"- {e.strip()}" for e in entries if isinstance(e, str) and e.strip()]
            if (isinstance(entries, list))
            else []
        )
        if lines and _text(group.get("title")):
            blocks.append(f"[{_text(group['title'])}]\n" + "\n".join(lines))
    return "\n\n".join(block for block in blocks if block)


def best_apply_url(item: dict[str, Any]) -> str:
    """The first apply link Google lists, or "" when it lists none.

    Never reordered: Google groups other postings under one card (a dLocal job next to a
    JPMorgan Chase one), so a later link, even one naming the company, may be another opening.
    The first was the `via` portal's own link in all 53 recorded postings. The link is only
    shown to the user, never fetched.
    """
    options = item.get("apply_options")
    for option in options if isinstance(options, list) else []:
        if isinstance(option, dict) and _text(option.get("link")):
            return _text(option["link"])
    return ""


def parse_job(item: Any, language: str = "") -> SourceJob | None:
    """Turn one `jobs_results` entry into a `SourceJob`; None if it lacks what we cannot do
    without (a title, an id, or any link to send the applicant to)."""
    if not isinstance(item, dict):
        return None
    title, job_id = _text(item.get("title")), _text(item.get("job_id"))
    apply_url = best_apply_url(item)
    url = _text(item.get("source_link")) or _text(item.get("share_link")) or apply_url
    if not (title and job_id and url):
        return None
    extensions = item.get("detected_extensions")
    extensions = extensions if isinstance(extensions, dict) else {}
    # Google's `location: "Anywhere"` means anywhere in the searched country, so it is only a
    # place; who may apply stays unknown (`residence_text` empty) rather than "worldwide".
    modality: SourceModality = "remote" if extensions.get("work_from_home") is True else "unknown"
    return SourceJob(
        source=NAME,
        external_id=stable_external_id(job_id),
        title=title,
        company=_text(item.get("company_name")),
        url=url,
        apply_url=apply_url or url,
        location_text=_text(item.get("location")),
        body=build_body(item),
        language=language,
        posted_at=parse_posted_at(_text(extensions.get("posted_at"))),
        modality=modality,
    )
