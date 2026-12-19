"""Turn the model's reading of a CV into evidence that code has checked.

The model proposes; this module decides what becomes evidence:
1. An item that carries a personal identifier is dropped, whatever else it says.
2. An item whose quote is not in the CV is dropped: unsupported evidence could match a
   requirement the person does not meet. The user can still add it in conversation.
3. Dates become periods in code; a job still going on stays open, counted until `as_of` until
   the user confirms it. A skill keeps no dates: it records the kept jobs, studies and projects
   that use it (`based_on`), and its years are computed from those jobs when needed, so studies
   and projects prove a skill without adding years and a corrected job corrects its skills.
4. A skill the model calls `detailed` without any kept job, study or project behind it is a
   `mention`: the claim lost its support.
5. Skills are merged by name and languages by code, so a layout that repeats a section, or a
   CV that lists a language twice, never doubles an item.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date

from src.app.profile.periods import Period, parse_period, present_date
from src.app.profile.personal_data import looks_personal, strip_street
from src.app.profile.quotes import contains_verbatim
from src.config.data.levels import certificate_level
from src.core.text import normalize_name
from src.models.cv_profile import (
    CvExperience,
    CvInferredFields,
    CvLanguage,
    CvOtherItem,
    CvProfileDraft,
    CvSkill,
)

_STRENGTH_RANK = {"weak": 0, "mention": 1, "detailed": 2}
MAX_SUGGESTED_ROLES = 3


@dataclass
class EvidenceDraft:
    """One verified item, ready to be stored (labels are assigned when it is stored).

    `ref` names the item by where the model gave it ("experience:0", "other:2"), so a skill can
    point at the items it rests on before any of them has a label.
    """

    kind: str
    name: str
    quote: str
    strength: str
    ref: str = ""
    periods: list[Period] = field(default_factory=list)
    counted_until: date | None = None  # set on an open period: counted until the CV's "present"
    based_on: list[str] = field(default_factory=list)  # refs of the items it rests on
    language: str | None = None
    cefr: str | None = None
    level_source: str | None = None
    education_level: str | None = None
    education_status: str | None = None


@dataclass(frozen=True)
class VerifiedCv:
    evidence: list[EvidenceDraft]
    inferred: CvInferredFields


@dataclass
class _Counts:
    unverified: int = 0
    personal: int = 0


def verify_cv_draft(
    draft: CvProfileDraft, cv_text: str, today: date, document_date: date | None = None
) -> VerifiedCv:
    """`document_date` is when the PDF says it was saved: an older CV's "present" meant then."""
    as_of = present_date(today, document_date, _stated_dates(draft))
    counts = _Counts()

    def kept(name: str, quote: str) -> bool:
        if looks_personal(name) or looks_personal(quote):
            counts.personal += 1
            return False
        if not contains_verbatim(quote, cv_text):
            counts.unverified += 1
            return False
        return True

    jobs = {
        i: _experience(i, job, as_of)
        for i, job in enumerate(draft.experiences)
        if kept(_job_name(job), job.quote)
    }
    others = {
        i: _other_item(i, item, as_of)
        for i, item in enumerate(draft.other_items)
        if kept(item.name, item.quote)
    }
    skills = _merge_skills(
        [
            *(
                _skill(skill, jobs, others)
                for skill in draft.skills
                if kept(skill.name, skill.quote)
            ),
            *_item_technologies(draft, jobs, others, cv_text),
        ]
    )
    languages = _merge_languages(
        _language(lang) for lang in draft.languages if kept(lang.name, lang.quote)
    )
    evidence = [*jobs.values(), *others.values(), *skills, *languages]
    return VerifiedCv(evidence, _inferred(draft, counts, as_of))


def _stated_dates(draft: CvProfileDraft) -> list[str]:
    items = [*draft.experiences, *draft.other_items]
    return [value for item in items for value in (item.start, item.end)]


def _job_name(job: CvExperience) -> str:
    return f"{job.title} at {job.company}" if job.company else job.title


def _experience(position: int, job: CvExperience, as_of: date) -> EvidenceDraft:
    period = parse_period(job.start, job.end, as_of)
    return EvidenceDraft(
        kind="experience",
        name=_job_name(job),
        quote=job.quote,
        strength="detailed",
        ref=f"experience:{position}",
        periods=[period] if period else [],
        counted_until=_open_until(period, as_of),
    )


def _open_until(period: Period | None, as_of: date) -> date | None:
    """An open period counts until the CV's "present" until the user confirms it."""
    return as_of if period is not None and period[1] is None else None


def _other_item(position: int, item: CvOtherItem, as_of: date) -> EvidenceDraft:
    period = parse_period(item.start, item.end, as_of)
    is_education = item.kind == "education"
    return EvidenceDraft(
        kind=item.kind,
        name=item.name,
        quote=item.quote,
        strength="mention",
        ref=f"other:{position}",
        periods=[period] if period else [],
        counted_until=_open_until(period, as_of),
        education_level=(item.level or None) if is_education else None,
        education_status=(item.status or "unknown") if is_education else None,
    )


def _skill(
    skill: CvSkill, jobs: dict[int, EvidenceDraft], others: dict[int, EvidenceDraft]
) -> EvidenceDraft:
    # Positions point into the model's lists; only items that survived verification count.
    based_on = _unique(
        [jobs[i].ref for i in skill.used_in_experiences if i in jobs]
        + [others[i].ref for i in skill.used_in_other if i in others]
    )
    strength = skill.strength
    if strength == "detailed" and not based_on:
        strength = "mention"
    return EvidenceDraft(
        kind="skill",
        name=skill.name,
        quote=skill.quote,
        strength=strength,
        based_on=based_on,
    )


def _item_technologies(
    draft: CvProfileDraft,
    jobs: dict[int, EvidenceDraft],
    others: dict[int, EvidenceDraft],
    cv_text: str,
) -> list[EvidenceDraft]:
    """Each technology a kept job, study or project names becomes a `detailed` skill resting on
    it, quoted by its own name: one written otherwise in the CV is left out, never counted as
    dropped, since the skills list usually names it too (merged by name after this)."""
    items = [
        *((jobs[i], job.technologies) for i, job in enumerate(draft.experiences) if i in jobs),
        *((others[i], o.technologies) for i, o in enumerate(draft.other_items) if i in others),
    ]
    return [
        EvidenceDraft(kind="skill", name=name, quote=name, strength="detailed", based_on=[item.ref])
        for item, names in items
        for name in _unique(name.strip() for name in names)
        if name and not looks_personal(name) and contains_verbatim(name, cv_text)
    ]


def _merge_skills(skills: Iterable[EvidenceDraft]) -> list[EvidenceDraft]:
    merged: dict[str, EvidenceDraft] = {}
    for skill in skills:
        key = normalize_name(skill.name)
        if key not in merged:
            merged[key] = skill
            continue
        current = merged[key]
        stronger = _STRENGTH_RANK[skill.strength] > _STRENGTH_RANK[current.strength]
        best = skill if stronger else current
        merged[key] = EvidenceDraft(
            kind="skill",
            name=best.name,
            quote=best.quote,
            strength=best.strength,
            based_on=_unique([*current.based_on, *skill.based_on]),
        )
    return list(merged.values())


def _language(lang: CvLanguage) -> EvidenceDraft:
    # A certificate the table knows decides the level; otherwise the model's reading stands.
    # The score may sit in either field ("IELTS" / "7.5").
    from_table = (
        certificate_level(f"{lang.certificate} {lang.stated_level}") if lang.certificate else None
    )
    cefr = from_table or lang.cefr_estimate or None
    return EvidenceDraft(
        kind="language",
        name=lang.name or lang.language,
        quote=lang.quote,
        strength="mention",
        language=lang.language.strip().lower(),
        cefr=cefr,
        # A certificate level is still shown "to confirm"; it is never applied on its own.
        level_source="certificate" if lang.certificate else ("self_assessed" if cefr else None),
    )


def _merge_languages(languages: Iterable[EvidenceDraft]) -> list[EvidenceDraft]:
    """One item per language: the one with a certificate wins, then the one with a level."""
    best: dict[str, EvidenceDraft] = {}
    for lang in languages:
        code = lang.language or ""  # always set for language items
        current = best.get(code)
        if current is None or _language_rank(lang) > _language_rank(current):
            best[code] = lang
    return list(best.values())


def _language_rank(lang: EvidenceDraft) -> int:
    return {"certificate": 2, "self_assessed": 1}.get(lang.level_source or "", 0)


def _inferred(draft: CvProfileDraft, counts: _Counts, as_of: date) -> CvInferredFields:
    location = strip_street(draft.stated_location)
    roles = [role.strip() for role in draft.suggested_target_roles if role.strip()]
    citizenships = _unique(
        code.strip().upper()
        for code in draft.stated_citizenships
        if len(code.strip()) == 2 and code.strip().isalpha()
    )
    return CvInferredFields(
        cv_language=draft.cv_language.strip().lower(),
        suggested_target_roles=[r for r in roles if not looks_personal(r)][:MAX_SUGGESTED_ROLES],
        suggested_seniority=draft.suggested_seniority or None,
        stated_location="" if looks_personal(location) else location,
        stated_citizenships=citizenships,
        counted_until=as_of,
        dropped_unverified=counts.unverified,
        dropped_personal=counts.personal,
    )


def _unique[T](items: Iterable[T]) -> list[T]:
    """Order-preserving de-duplication."""
    return list(dict.fromkeys(items))
