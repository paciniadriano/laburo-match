"""What the draft tasks read about the candidate and the job, built from data already loaded.

A pure function, so the writer's context is testable without a database: the workflow loads
the job, its requirements with their atoms (the split) and levels (`level_job`, the computation
behind the card's band, so the draft can never contradict the card), the active evidence, the
writing style and the CV, and this module turns them into the sections the prompts describe.
Where the user lives, their citizenships and work authorizations are left out on purpose: a
draft never states them (the answer is a placeholder for the user), and a model that does not
have them cannot state them.

The model cites evidence by label (E3), so the requirement lines carry labels, not names. The
years of a job are rounded down: the guidelines forbid rounding up, and a model that never sees
a larger figure cannot copy one.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from src.app.drafting.habits import Habits, habits_of
from src.app.profile.cv_review import ShownPart, unwritten_terms
from src.app.profile.evidence import intervals_of, union_years, years_of
from src.config.constants import LETTER_MAX_WORDS, MAX_OWN_PARAGRAPHS, OWN_PARAGRAPH_MIN_WORDS
from src.core.text import stated_years
from src.db.models import Evidence, Job
from src.models.job_facts import Requirement
from src.models.matching import RequirementLevel
from src.models.profile import WritingStyle


@dataclass(frozen=True)
class DraftContext:
    """The model's input, and what the checks compare a draft with."""

    text: str  # the sections, in the order the prompts describe them
    evidence: dict[str, Evidence]  # active items by label: what a sentence may cite
    job_years: dict[str, float]  # label -> years shown for each dated job
    # label -> the dated job's periods: a sentence about experience in general may state the
    # years of the union of the jobs it cites.
    job_intervals: dict[str, list[tuple[date, date]]]
    # The requirements that ask for years, by their names (the text and its atoms), with the
    # years `level_job` counted for them (None = not shown): the only figure a sentence about
    # one of them may state, the same the card and `explain_match` show.
    years_asked: tuple[tuple[tuple[str, ...], float | None], ...]
    # What a gap sentence may name: the job's requirements not fully met, and their parts.
    gaps: tuple[str, ...]
    # Every atom of the job's requirements ("React", "TypeScript"), in English: what a sentence
    # names when it talks about what the job asks.
    atoms: tuple[str, ...]
    posting_language: str
    cv_language: str
    cv_text: str
    posting_text: str  # with the job's title and company: where a job sentence's facts come from
    title: str  # the job's title: a technology inside it ("Engineer (React)") is the job's
    # The most words the letter may have: shown to the writer in STYLE and enforced by the
    # checks, one number for both.
    letter_cap: int = LETTER_MAX_WORDS
    # The union of every dated job, as the model sees years (INTRODUCTION): what a sentence about
    # the candidate's experience in general may state. None without dated jobs.
    total_years: float | None = None
    # The posting's names for parts the CV shows but never writes, the most needed first
    # (`unwritten_terms`): CV suggestions code makes, never the model.
    unwritten: tuple[ShownPart, ...] = ()
    # What the user's own writing does that the form rules forbid: shown in STYLE, where it
    # outranks form, and no longer a failure for the checks. One value for both.
    habits: Habits = Habits()


def shown_years(item: Evidence, today: date) -> float | None:
    """The years of a dated item as the model sees them: one decimal, never rounded up."""
    return _floor(years_of(item, today))


def _floor(years: float | None) -> float | None:
    """Years as the model sees them: one decimal, never rounded up."""
    return None if years is None else math.floor(years * 10) / 10


def draft_context(
    job: Job,
    requirements: Sequence[Requirement],
    atoms: Sequence[Sequence[str]],  # one list per requirement, as the split wrote them
    levels: Sequence[RequirementLevel],
    evidence: Sequence[Evidence],
    style: WritingStyle,
    cv_text: str,
    cv_language: str,
    today: date,
    examples: Sequence[str] = (),  # letters the user corrected and sent for other jobs
    sign_off: str = "",  # the one in their corrected letters in the posting's language
    letter_cap: int = LETTER_MAX_WORDS,
    # (the system's letter, the letter they sent) for the latest letters they changed by hand
    hand_written: Sequence[tuple[str, str]] = (),
) -> DraftContext:
    active = [item for item in evidence if item.active]
    own = own_paragraphs(active)
    habits = habits_of(own, hand_written, style.phrases_to_avoid or ())
    job_years = {
        item.label: years
        for item in active
        if item.kind == "experience" and (years := shown_years(item, today)) is not None
    }
    job_intervals = {
        item.label: intervals_of(item, today) for item in active if item.label in job_years
    }
    pairs = list(zip(requirements, levels, strict=True))
    triples = list(zip(requirements, atoms, levels, strict=True))
    total_years = _floor(union_years([i for p in job_intervals.values() for i in p]) or None)
    introduction = _introduction_lines(active, job_years, job_intervals, total_years)
    sections = [
        "## EVIDENCE\n" + "\n".join(_evidence_line(item, job_years) for item in active),
        *(["## INTRODUCTION\n" + introduction] if introduction else []),
        "## STYLE\n" + _style_lines(style, sign_off, letter_cap, habits),
        "## JOB\n" + _job_lines(job, pairs, cv_language),
        "## CV\n" + cv_text.strip(),
        "## POSTING\n" + job.raw_text.strip(),
        # Last, right before the model writes: what it reads last weighs most, and the letters
        # they corrected are closer to a letter than their own paragraphs.
        *(["## THEIR WRITING\n" + "\n\n---\n\n".join(own)] if own else []),
        *(["## STYLE EXAMPLES\n" + "\n\n---\n\n".join(examples)] if examples else []),
    ]
    return DraftContext(
        text="\n\n".join(sections),
        evidence={item.label: item for item in active},
        job_years=job_years,
        job_intervals=job_intervals,
        years_asked=tuple(
            ((requirement.text, *names), _floor(level.years))
            for requirement, names, level in triples
            if requirement.min_years
        ),
        gaps=_gaps(triples),
        atoms=tuple(dict.fromkeys(atom for group in atoms for atom in group)),
        posting_language=job.language,
        cv_language=cv_language,
        cv_text=cv_text,
        posting_text="\n".join([job.title, job.company or "", job.raw_text]),
        title=job.title,
        letter_cap=letter_cap,
        total_years=total_years,
        habits=habits,
        unwritten=tuple(
            unwritten_terms(
                _shown_parts(requirements, levels, {item.label: item for item in active}),
                job.raw_text,
                cv_text,
                [item.name for item in active],
            )
        ),
    )


def _shown_parts(
    requirements: Sequence[Requirement],
    levels: Sequence[RequirementLevel],
    by_label: dict[str, Evidence],
) -> list[ShownPart]:
    """Every part an item read from the CV shows, with those items by name."""
    return [
        ShownPart(
            term=term,
            shown_by=[by_label[label].name for label in labels if label in by_label],
            required=requirement.required,
        )
        for requirement, level in zip(requirements, levels, strict=True)
        for term, labels in level.cv_shown.items()
    ]


def own_paragraphs(active: Sequence[Evidence]) -> list[str]:
    """What the user wrote about themselves, for their voice: their "about me" first, then the
    longest of what they told in conversation, newest first; never the CV (written as a
    résumé) and never a letter the model wrote."""
    about = [item.quote for item in active if item.kind == "about" and item.quote.strip()]
    told = [
        item.quote
        for item in sorted(active, key=lambda item: _label_number(item.label), reverse=True)
        if item.source == "user"
        and item.kind != "about"
        and len(item.quote.split()) >= OWN_PARAGRAPH_MIN_WORDS
    ]
    return [*about, *told][:MAX_OWN_PARAGRAPHS]


def _label_number(label: str) -> int:
    return int(label[1:]) if label[1:].isdigit() else 0


def _introduction_lines(
    active: Sequence[Evidence],
    job_years: dict[str, float],
    job_intervals: dict[str, list[tuple[date, date]]],
    total_years: float | None,
) -> str:
    """Who the candidate is, computed so the model never adds up years itself: the years of all
    their dated jobs (overlaps once), the latest job and the longest one. "" without dated jobs.

    When the user's "about me" states years, the total is left out: their own figure ("almost
    20 years") is the one the letter says, and two figures for one career would be told twice."""
    if not job_years or total_years is None:
        return ""
    by_label = {item.label: item for item in active}
    about = next((item.quote for item in active if item.kind == "about"), "")
    # Latest: the one that ends last (an ongoing job ends today), then the one that started last.
    latest = max(
        job_intervals, key=lambda label: max((end, start) for start, end in job_intervals[label])
    )
    longest = max(job_years, key=lambda label: job_years[label])
    total = (
        []
        if stated_years(about)
        else [f"Years of work in total: {total_years} (every dated job, overlaps counted once)"]
    )
    return "\n".join(
        [
            *total,
            f"Latest job: {latest} | {by_label[latest].name}",
            f"Longest job: {longest} | {by_label[longest].name} | {job_years[longest]} years",
        ]
    )


def _evidence_line(item: Evidence, job_years: dict[str, float]) -> str:
    """ID | kind | name | details | the words it rests on."""
    details: list[str] = []
    if item.label in job_years:
        details.append(f"{job_years[item.label]} years")
        details.append(_job_status(item))
    if item.based_on:
        details.append("used at " + ", ".join(item.based_on))
    if item.kind == "education":
        details.append(f"{item.education_level or 'level unknown'}, {item.education_status}")
    if item.kind == "language" and item.cefr:
        details.append(f"{item.cefr} ({item.level_source or 'level source unknown'})")
    if item.strength == "weak":
        details.append("basic")
    if item.source == "user":
        details.append("told by the user")
    words = item.quote or item.name
    return " | ".join([item.label, item.kind, item.name, "; ".join(details), words])


def _style_lines(style: WritingStyle, sign_off: str, letter_cap: int, habits: Habits) -> str:
    lines = [f"Tone {style.tone or 'default'}", f"Length: at most {letter_cap} words"]
    if style.phrases_to_avoid:
        lines.append("Phrases the user avoids: " + ", ".join(style.phrases_to_avoid))
    if described := habits.described():
        lines.append(
            "Their own writing uses (allowed in this letter, never required): "
            + ", ".join(described)
        )
    if style.signature:
        lines.append(f"Signature: {style.signature}")
    if sign_off:
        lines.append(
            f"Sign-off in their corrected letters in this language: {sign_off} "
            "(unless the style notes say otherwise)"
        )
    if style.notes:
        lines.append(f"Style notes: {style.notes}")
    return "\n".join(lines)


def _job_lines(
    job: Job, pairs: list[tuple[Requirement, RequirementLevel]], cv_language: str
) -> str:
    lines = [
        f"Title: {job.title}",
        f"Company: {job.company or 'not stated'}",
        f"Posting language: {job.language or 'unknown'}; CV language: {cv_language or 'unknown'}",
        "Requirements:",
    ]
    lines += [_requirement_line(requirement, level) for requirement, level in pairs]
    return "\n".join(lines)


def _requirement_line(requirement: Requirement, level: RequirementLevel) -> str:
    parts = [f"- [{requirement.required}] {requirement.text}: {level.level}"]
    if level.evidence:
        parts.append("evidence " + ", ".join(level.evidence))
    if requirement.min_years:
        counted = "not shown" if level.years is None else f"{_floor(level.years)}"
        parts.append(f"years asked {requirement.min_years:g}, counted {counted}")
    if requirement.qualifier:
        parts.append(f'asks "{requirement.qualifier}"')
    if level.missing:
        parts.append("missing parts: " + ", ".join(level.missing))
    if level.listed_only:
        parts.append("only listed in the CV: " + ", ".join(level.listed_only))
    if level.related:
        parts.append("related (hints): " + ", ".join(level.related))
    return "; ".join(parts)


def _gaps(
    triples: list[tuple[Requirement, Sequence[str], RequirementLevel]],
) -> tuple[str, ...]:
    """The requirements not fully met, by their text and by each of their atoms."""
    names: list[str] = []
    for requirement, atoms, level in triples:
        if level.level in ("partial", "missing"):
            names += [requirement.text, *atoms]
    return tuple(dict.fromkeys(names))


def _job_status(item: Evidence) -> str:
    """Whether a dated job goes on, as the profile holds it now. The CV's words may still say
    "Present" after the user said they left: the letter's tense follows this, never the CV."""
    ends = [end for _, end in item.periods]
    if None not in ends:
        return f"ended {max(e for e in ends if e)[:7]}"
    return "ongoing" if item.counted_until is None else "not confirmed as ongoing"
