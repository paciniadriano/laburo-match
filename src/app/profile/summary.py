"""Turn the stored reading of a CV into what the user reviews in one stop.

Pure functions over evidence rows, so every rule is testable without a database or a model.
Questions are gathered into one list, because the review stop asks once, never item by item:
ongoing jobs not yet confirmed (an old CV's "present" may be long over), language levels, the
language the CV is written in when it does not list it, vague claims, and the required fields
still missing.
"""

from collections.abc import Collection, Sequence
from datetime import date, timedelta

from src.app.profile.diff import ProfileBlocks
from src.app.profile.evidence import years_of
from src.app.profile.language_levels import cv_writes_level
from src.config.constants import MAX_SEARCHED_ROLES
from src.config.data.education import EDUCATION_ORDER
from src.core.text import group_same_skills, skill_key
from src.db.models import Evidence
from src.models.build_profile import (
    CertificationLine,
    EducationLine,
    ExperienceLine,
    LanguageLine,
    OtherLine,
    ProjectLine,
    SavedConstraints,
    SavedProfile,
    SkillLine,
    VagueMention,
)
from src.models.cv_profile import CvInferredFields

MAX_TOP_SKILLS = 12
MAX_VAGUE_MENTIONS = 3


def saved_profile(blocks: ProfileBlocks) -> SavedProfile:
    """The profile as the user confirmed it, the one shape `build_profile` and `profile://me`
    both show, so the two can never disagree."""
    return SavedProfile(
        constraints=SavedConstraints.of(blocks.constraints),
        preferences=blocks.preferences,
        exclusions=blocks.exclusions,
        writing_style=blocks.writing_style,
    )


MAX_ONGOING_QUESTIONS = 3
MAX_EDUCATION_QUESTIONS = 4
_STRENGTH_RANK = {"detailed": 0, "mention": 1, "weak": 2}


def skills_used_at(rows: Sequence[Evidence]) -> dict[str, list[str]]:
    """The skills used at each job, study or project, by the item's label, alphabetically.

    `based_on` points from a skill to the items it rests on; a person asks the other way
    round ("which did I use at each job?"), and a host that could not see it guessed from the
    job titles (Claude Desktop, 2026-12-19). A skill read from the CV and the same one told
    by the user are one name, used wherever either rests."""
    groups = group_same_skills((row for row in rows if row.kind == "skill"), lambda r: r.name)
    named = sorted(
        ((min(group, key=_skill_rank).name, group) for group in groups),
        key=lambda pair: pair[0].casefold(),
    )
    used: dict[str, list[str]] = {}
    for name, group in named:
        for label in dict.fromkeys(label for row in group for label in row.based_on):
            used.setdefault(label, []).append(name)
    return used


def experience_lines(rows: Sequence[Evidence], today: date) -> list[ExperienceLine]:
    """Most recent first, with years as of today. An open period is a job still going on."""
    jobs = [row for row in rows if row.kind == "experience"]
    jobs.sort(key=lambda row: _latest_period(row)[0] if row.periods else "", reverse=True)
    used = skills_used_at(rows)
    return [_experience(row, today, used.get(row.label, [])) for row in jobs]


def _experience(row: Evidence, today: date, skills: list[str]) -> ExperienceLine:
    if not row.periods:
        return ExperienceLine(
            label=row.label,
            name=row.name,
            period="dates unknown",
            years=None,
            ongoing=False,
            counted_until=None,
            skills=skills,
        )
    start, end = _latest_period(row)
    ongoing = end is None
    if not ongoing:
        until = _last_month(end)
    elif row.counted_until is not None:
        until = f"present (counted until {row.counted_until.isoformat()}, to confirm)"
    else:
        until = "present"
    return ExperienceLine(
        label=row.label,
        name=row.name,
        period=f"{start[:7]} to {until}",
        years=years_of(row, today),
        ongoing=ongoing,
        counted_until=row.counted_until if ongoing else None,
        skills=skills,
    )


def _latest_period(row: Evidence) -> tuple[str, str | None]:
    start, end = max(row.periods, key=lambda period: period[0])
    return start, end


def _last_month(end: str) -> str:
    """Stored ends are the day after the period ("Feb 2022" ends on 2022-03-01): show Feb."""
    return (date.fromisoformat(end) - timedelta(days=1)).isoformat()[:7]


def skill_lines(
    rows: Sequence[Evidence], open_jobs: Sequence[Collection[str]]
) -> tuple[list[SkillLine], list[str]]:
    """The skills the user's open jobs ask for most, and the name of every skill in the same
    order. `open_jobs` holds what each open job asks for, part by part; with none (before a
    search) or on a tie, the ones shown in use come first, then the ones used in more jobs,
    studies or projects. Alphabetical order said nothing about what their market rewards. A
    skill has no years of its own (see `intervals_of`). A skill both read from the CV and told
    by the user is one line, its strongest row: two rows of one name are by design (see
    `merge`), two lines are noise. Every name goes with the first few because a host read the
    first ten as the whole list and told the user React was missing from their CV (React was
    used at one job, so it sorted below the skills of three)."""
    groups = group_same_skills((row for row in rows if row.kind == "skill"), lambda r: r.name)
    skills = [min(group, key=_skill_rank) for group in groups]
    job_keys = [{skill_key(atom) for atom in atoms} for atoms in open_jobs]
    asked = {row.label: sum(skill_key(row.name) in keys for keys in job_keys) for row in skills}
    skills.sort(key=lambda row: (-asked[row.label], *_skill_rank(row), row.name))
    top = [
        SkillLine.model_validate(
            {
                "label": row.label,
                "name": row.name,
                "strength": row.strength,
                "asked_by_jobs": asked[row.label],
            }
        )
        for row in skills[:MAX_TOP_SKILLS]
    ]
    return top, [row.name for row in skills]


def _skill_rank(row: Evidence) -> tuple[int, int]:
    return (_STRENGTH_RANK[row.strength], -len(row.based_on))


def project_lines(rows: Sequence[Evidence]) -> list[ProjectLine]:
    used = skills_used_at(rows)
    return [
        ProjectLine(label=row.label, name=row.name, skills=used.get(row.label, []))
        for row in rows
        if row.kind == "project"
    ]


def about_text(rows: Sequence[Evidence]) -> str:
    """The active "about me" (there is at most one), as the user wrote it."""
    return next((row.quote for row in rows if row.kind == "about"), "")


def education_lines(rows: Sequence[Evidence]) -> list[EducationLine]:
    used = skills_used_at(rows)
    return [
        EducationLine(
            label=row.label,
            name=row.name,
            level=row.education_level,
            status=row.education_status,
            skills=used.get(row.label, []),
        )
        for row in rows
        if row.kind == "education"
    ]


def certification_lines(rows: Sequence[Evidence]) -> list[CertificationLine]:
    return [
        CertificationLine(label=row.label, name=row.name)
        for row in rows
        if row.kind == "certification"
    ]


def other_lines(rows: Sequence[Evidence]) -> list[OtherLine]:
    return [OtherLine(label=row.label, name=row.name) for row in rows if row.kind == "other"]


def language_lines(rows: Sequence[Evidence]) -> list[LanguageLine]:
    """One line per language and level: a level the user confirmed in conversation and the
    same level a later CV writes are one fact, shown once, as the confirmed one."""
    languages = [row for row in rows if row.kind == "language"]
    confirmed = {
        (row.language, row.cefr) for row in languages if row.level_source == "user_confirmed"
    }
    shown = [
        row
        for row in languages
        if row.level_source == "user_confirmed" or (row.language, row.cefr) not in confirmed
    ]
    return [
        LanguageLine(
            label=row.label,
            language=row.language or "",
            name=row.name,
            cefr=row.cefr,
            level_source=row.level_source,
            to_confirm=_to_confirm(row),
        )
        for row in shown
    ]


def _to_confirm(row: Evidence) -> bool:
    """A certificate's level and one the model read from words; never a level the CV writes."""
    if row.level_source == "user_confirmed":
        return False
    return not (
        row.level_source == "self_assessed" and cv_writes_level(row.quote, row.name, row.cefr)
    )


def vague_mentions(rows: Sequence[Evidence]) -> list[VagueMention]:
    """What the CV itself calls basic, unless the user has said something about it since.

    The user's own "Docker: basic" is an answer, not a claim to strengthen: asking it again
    after every search made them repeat themselves and stored the answer twice (phase 5 demo).
    """
    answered = {row.normalized_name for row in rows if row.source == "user"}
    weak = [
        row
        for row in rows
        if row.strength == "weak" and row.source == "cv" and row.normalized_name not in answered
    ]
    return [
        VagueMention(label=row.label, name=row.name, quote=row.quote)
        for row in weak[:MAX_VAGUE_MENTIONS]
    ]


def _cv_language_question(code: str) -> str:
    """Ask the level of the language the CV is written in but does not list.

    A CV written in a language other than English is almost always in the person's own
    language, so "native" is proposed and a plain "ok" can accept it. English is a common second
    language for CVs, so it gets no proposal. The person's country is never used: living in a
    country says nothing about which language someone grew up with.
    """
    if code == "en":
        return (
            f"Your CV is written in '{code}' but does not list it as a language: what is your "
            "level? (A1 to C2, or native)"
        )
    return (
        f"Your CV is written in '{code}' but does not list it as a language: is it your native "
        "language? If not, what is your level (A1 to C2)?"
    )


def _native_language_known(languages: list[LanguageLine]) -> bool:
    """Whether a CV written in English already tells which language is the person's own.

    English at C2 does not: "English (Fluent)" is often the only language such a CV lists,
    and the person's native language would then be missing from every requirement it meets.
    Another language at C2 does, and so does any level the user confirmed as native, so a
    native English speaker who said so is not asked again.
    """
    return any(
        lang.cefr == "C2" and (lang.language != "en" or lang.level_source == "user_confirmed")
        for lang in languages
    )


def review_questions(
    experiences: list[ExperienceLine],
    languages: list[LanguageLine],
    education: list[EducationLine],
    vague: list[VagueMention],
    inferred: CvInferredFields,
    missing: list[str],
    has_about: bool = False,
    has_min_seniority: bool = False,
) -> list[str]:
    """Everything the user should answer, in the order a person would go through it. While the
    profile is being set up, the last ones offer the lowest level to show and invite what only
    the user can tell: their "about me" and projects the CV leaves out."""
    # Only jobs still to confirm: once the user says they are still there, it is never re-asked.
    questions = [
        f"Are you still working as {job.name}? Its time is counted until "
        f"{job.counted_until.isoformat()}."
        for job in experiences
        if job.counted_until is not None
    ][:MAX_ONGOING_QUESTIONS]

    unknown = [lang.name for lang in languages if lang.cefr is None]
    if unknown:
        questions.append(f"What is your level of {', '.join(unknown)}? (A1 to C2, or native)")
    known = [
        f"{lang.name} {lang.cefr} ({_level_origin(lang.level_source)})"
        for lang in languages
        if lang.cefr is not None and lang.to_confirm
    ]
    if known:
        questions.append(f"Confirm your language levels: {', '.join(known)}.")
    listed = {lang.language for lang in languages}
    if inferred.cv_language and inferred.cv_language not in listed:
        questions.append(_cv_language_question(inferred.cv_language))
    if inferred.cv_language == "en" and not _native_language_known(languages):
        questions.append("What is your native language? Your CV does not say.")

    # Only degrees: a course never meets a degree requirement, so its outcome changes nothing.
    unfinished = [
        item.name
        for item in education
        if item.level in EDUCATION_ORDER and item.status in (None, "", "unknown")
    ]
    if unfinished:
        questions.append(
            "Your CV does not say how these studies ended: "
            + "; ".join(unfinished[:MAX_EDUCATION_QUESTIONS])
            + ". Did you complete them, are you still studying, or did you leave them?"
        )

    if vague:
        names = ", ".join(item.name for item in vague)
        questions.append(
            f"Your CV calls these basic or vague: {names}. If you have done more with any of "
            "them, tell me what, so it counts as real experience."
        )

    questions += [_missing_field_question(field, inferred) for field in missing if field != "cv"]
    if missing:  # setting up: once, in the one review stop, never after the profile is complete
        if not has_min_seniority:
            questions.append(_LOWEST_LEVEL)
        questions.append(_ABOUT_AND_PROJECTS if not has_about else _PROJECTS)
    return questions


# Optional, and said so: what it buys is said in the question, since the user decides whether
# writing a few lines is worth it (user decision, 2026-12-15).
_PROJECT_ASK = (
    "project you built that your CV does not show (a side project, open source, a course's "
    "final work)? Your letters and the job matching can use it."
)
_PROJECTS = f"Optional: any {_PROJECT_ASK}"
# Never proposed from the CV: an "ok" to a CV's "lead" would leave out every Senior job.
_LOWEST_LEVEL = (
    "Optional: the lowest level of job to show, if any (for example 'nothing below mid'): jobs "
    "whose title, or the job site when the title names none, gives only lower levels are left "
    "out. Sites label levels unevenly, so one level below yours keeps the jobs you could take. "
    "Skip it to see every level."
)
_ABOUT_AND_PROJECTS = (
    "Optional, and it helps your letters: a few lines in your own words about who you are, what "
    "you have mostly done and what interests you, so your letters take your voice and style and "
    "read more naturally. If your CV opens with a summary you wrote, you can paste it; your "
    "letters already read the rest of your CV, so add what it does not say, like what "
    f"interests you. And any {_PROJECT_ASK}"
)


def _level_origin(level_source: str | None) -> str:
    return "from a certificate" if level_source == "certificate" else "as the CV describes it"


def _missing_field_question(field: str, inferred: CvInferredFields) -> str:
    if field == "country":
        if inferred.stated_location:  # proposed, so "ok" answers it
            return (
                f"Your CV says you live in {inferred.stated_location}: 'ok' keeps that country, "
                "or tell me which country you live in."
            )
        return "Which country do you live in?"
    if field == "work_authorizations":
        cited = ", ".join(inferred.stated_citizenships)
        hint = f" The CV states citizenship: {cited}." if cited else ""
        return f"In which countries or regions may you legally work?{hint}"
    if field == "accepted_modalities":
        return "Which work modalities do you accept: remote, hybrid, on-site?"
    if field == "office_areas":
        hint = f" The CV says: {inferred.stated_location}." if inferred.stated_location else ""
        return (
            "Where can you go to an office for hybrid or on-site work? Tell me where you live and "
            f"how many km you would travel, or the neighbourhoods or zones you accept.{hint}"
        )
    if field == "target_roles":
        roles = ", ".join(inferred.suggested_target_roles)
        hint = f" The CV suggests: {roles}." if roles else ""
        return (
            f"Which roles are you looking for? Separate them with commas, up to "
            f"{MAX_SEARCHED_ROLES}: each one is searched on its own, and variants of one role "
            "('Frontend Developer', 'Frontend Engineer') bring almost the same jobs, so one per "
            "kind of work is enough. Not sure what they are called? Ask me and I suggest some."
            f"{hint}"
        )
    return f"Please tell me your {field.replace('_', ' ')}."
