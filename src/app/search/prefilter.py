"""Deterministic filters that discard a job only when it cannot be useful."""

from datetime import datetime

from src.app.jobs.candidate import Candidate
from src.config.data.seniority import LEVEL_WORDS, RANK, stated_levels, title_levels
from src.core.job_age import too_old
from src.core.places import resolve_places
from src.core.text import has_word
from src.models.profile import Seniority


def _declared_elsewhere(declared: str, country: str) -> bool:
    """Every place the source declares is a known country that is not the user's.

    The employer's own policy decides, whatever the prose says (user decision: a "Mexico only"
    policy rules out a user in Argentina even if a company blurb says "work globally"). Doubt
    about the declaration itself keeps the job: a place the table cannot read, a list that
    includes the user's country, or "anywhere".
    """
    places = resolve_places([place.strip() for place in declared.split(",") if place.strip()])
    if not places.countries or places.unknown or places.ambiguous or places.worldwide:
        return False
    return country not in places.countries


def office_abroad(candidate: Candidate, country: str | None) -> bool:
    """Hybrid or on-site, with every office in a known country that is not the user's.

    A border cannot be crossed every day, so the city does not matter. Modality and country
    come from the source's own fields, not from reading the text.
    """
    if country is None or candidate.modality not in ("hybrid", "onsite"):
        return False
    return _declared_elsewhere(candidate.location_text, country)


def residence_abroad(candidate: Candidate, country: str | None) -> bool:
    """Remote, but the source says candidates must live in countries that are not the user's
    (for example "Locally remote only: candidates must reside in Chile")."""
    if country is None or candidate.modality != "remote":
        return False
    return _declared_elsewhere(candidate.residence_text, country)


def modality_not_accepted(candidate: Candidate, accepted: tuple[str, ...]) -> bool:
    """Hybrid or on-site as the source declares it, and the user does not accept it. A profile
    that does not say, or a source that does not declare, keeps the job: screening reads the
    text. The profile is assumed stable while someone searches, so this discard is not undone."""
    return (
        bool(accepted)
        and candidate.modality in ("hybrid", "onsite")
        and (candidate.modality not in accepted)
    )


def excluded_company(candidate: Candidate, companies: tuple[str, ...]) -> bool:
    """The employer is one the user excluded: their name as whole words in the employer's
    ("Acme" excludes "Acme Corp", not "Acmetrics"). No employer named, nothing to compare."""
    return bool(candidate.company) and has_word(candidate.company, companies)


def excluded_keyword(candidate: Candidate, keywords: tuple[str, ...]) -> bool:
    """A word the user excluded appears in the title or the posting text. The user chose these
    words, so a mention anywhere is enough."""
    return has_word(f"{candidate.title}\n{candidate.raw_text}", keywords)


def below_seniority(candidate: Candidate, floor: Seniority | None) -> bool:
    """The job states levels, and every one is below the lowest the user wants: "Junior
    Developer" under a floor of mid. "Jr/SSr" names mid too, so it stays. A title that names no
    level is judged by the level its source declares; with neither, the job always stays."""
    if floor is None:
        return False
    levels = stated_levels(candidate.title, candidate.declared_seniority)
    return bool(levels) and max(RANK[level] for level in levels) < RANK[floor]


def prefilter_reason(
    candidate: Candidate,
    now: datetime,
    max_age_days: int,
    country: str | None = None,
    accepted_modalities: tuple[str, ...] = (),
    excluded_companies: tuple[str, ...] = (),
    excluded_keywords: tuple[str, ...] = (),
    min_seniority: Seniority | None = None,
) -> str | None:
    """Why the job is discarded, or None to keep it.

    A job with no date is judged by when we first saw it: it was published at least that long
    ago, so that is a fact, not a guess. One we have just met is always kept: absence of
    information is never a reason to discard.
    """
    if too_old(candidate.posted_at, candidate.first_seen_at, now, max_age_days):
        return "too_old"
    if office_abroad(candidate, country):
        return "office_abroad"
    if residence_abroad(candidate, country):
        return "residence_abroad"
    if modality_not_accepted(candidate, accepted_modalities):
        return "modality"
    if excluded_company(candidate, excluded_companies):
        return "excluded_company"
    if excluded_keyword(candidate, excluded_keywords):
        return "excluded_keyword"
    if below_seniority(candidate, min_seniority):
        return "below_seniority"
    return None


def discard_detail(
    reason: str,
    candidate: Candidate,
    max_age_days: int,
    excluded_companies: tuple[str, ...] = (),
    excluded_keywords: tuple[str, ...] = (),
) -> str:
    """The concrete value behind a discard, for the user to read: the age limit, the place the
    source declares, the job's modality, the excluded name or word found, the title's level.
    A reason code alone ("excluded_keyword") tells a person nothing they can act on."""
    text = f"{candidate.title}\n{candidate.raw_text}"
    found = {
        "too_old": lambda: str(max_age_days),
        "office_abroad": lambda: candidate.location_text,
        "residence_abroad": lambda: candidate.residence_text,
        "modality": lambda: candidate.modality or "",
        "excluded_company": lambda: _first_found(candidate.company, excluded_companies),
        "excluded_keyword": lambda: _first_found(text, excluded_keywords),
        "below_seniority": lambda: _stated_level(candidate),
    }.get(reason)
    return found()[:DETAIL_MAX_CHARS] if found else ""


# Enough for a list of places or technologies; a card line, not a paragraph.
DETAIL_MAX_CHARS = 120


def _first_found(text: str, names: tuple[str, ...]) -> str:
    return next((name for name in names if has_word(text, (name,))), "")


def _stated_level(candidate: Candidate) -> str:
    """The highest level the job states and where it says it: "junior, from its title"."""
    levels = stated_levels(candidate.title, candidate.declared_seniority)
    if not levels:
        return ""
    origin = "from its title" if title_levels(candidate.title) else "as the job site lists it"
    return f"{LEVEL_WORDS[max(levels, key=lambda level: RANK[level])]}, {origin}"
