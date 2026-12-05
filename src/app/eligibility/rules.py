"""Eligibility verdicts, decided in code from the extracted restrictions and the profile.

Definitions (CLAUDE.md, `specs/system.md` 11.3):
- not_eligible: an explicit, uncontradicted restriction that the profile's known values do not meet.
- eligible: every explicit restriction is met, at least one explicit location signal is met,
  and nothing is doubtful.
- doubtful: everything else.

The LLM only extracts; it never decides. Facts must already have gone through `verify_facts`.
What the source declares in its own fields (`declared.py`) is explicit evidence too. Places are
compared here; citizenship, the right to work and clearances in `requirements.py`. A visa
requirement is never compared: the profile does not record which visas a person holds.

Where the job is (`job_places.py`) arrives resolved: its offices, which `reach.py` measures
against the person's office areas (in an office job, a city a location restriction names is one
of them and leaves the location judgement), and the whole country names the table lacks. An
office within an area is a compatible location signal; an office outside all of them rules a
job out only when its modality is stated, like a modality the person does not accept.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field

from src.app.eligibility.declared import Declared, DeclaredSignal, read_declared
from src.app.eligibility.job_places import JobPlaces
from src.app.eligibility.reach import OfficeReach, office_reach
from src.app.eligibility.requirements import (
    RequirementCheck,
    check_requirement,
    is_us_payroll,
    quote_has_any,
    text_has_any,
)
from src.app.eligibility.result import EligibilityResult
from src.config.data.locations import COUNTRIES, EXCLUSION_MARKERS, MODALITY_WORDS
from src.core.places import PlaceResolution, resolve_places
from src.models.job_facts import JobFacts, Restriction
from src.models.profile import Constraints

_LABEL = {
    "location": "where you must live",
    "citizenship": "citizenship",
    "work_authorization": "work authorization",
    "payroll": "the type of contract",
    "visa": "a visa",
    "timezone": "working hours",
    "modality": "remote or on-site work",
}


@dataclass(frozen=True)
class _Issue:
    """Something that stops the code from being sure either way."""

    reason: str
    quotes: list[str] = field(default_factory=list)
    recruiter_question: str = ""
    profile_question: str = ""
    # "place": a place the code could not read. The source's own policy can settle that one.
    kind: str = ""


@dataclass(frozen=True)
class _Unmet:
    """An explicit, uncontradicted restriction the profile does not meet."""

    reason: str  # the sentence of the verdict
    conflict: str  # what the posting asks, set against a source that says the job is open
    quotes: list[str]


@dataclass
class _Findings:
    located: JobPlaces = field(default_factory=lambda: JobPlaces([]))
    met: list[Restriction] = field(default_factory=list)  # places the user may work from
    anywhere: list[Restriction] = field(default_factory=list)  # the met ones that say "anywhere"
    unmet: list[_Unmet] = field(default_factory=list)
    declared_no: DeclaredSignal | None = None  # the source's own policy rules the user out
    issues: list[_Issue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _country_name(iso: str) -> str:
    return COUNTRIES.get(iso, (iso,))[0]


def _first_quote(restriction: Restriction) -> str:
    return restriction.quotes[0] if restriction.quotes else ""


def _judge_location(
    restriction: Restriction, constraints: Constraints, contradicted: set[str], found: _Findings
) -> None:
    kept = [place for place in restriction.places if place not in found.located.office_places]
    if restriction.places and not kept:
        return  # the office of an office job: `reach.py` measures it, it is not where to live
    restriction = restriction.model_copy(update={"places": kept})
    country = constraints.country
    if country is None:  # never asked: it can only make the job doubtful
        found.issues.append(
            _Issue(
                "Your country is not in your profile yet.",
                restriction.quotes,
                profile_question="Which country do you live in?",
            )
        )
        return

    if restriction.excluded_places:
        if _judge_excluded(restriction, country, contradicted, found):
            return
        # The user is not left out; what remains is where the job is open, if it says.
        left = [place for place in restriction.places if place not in restriction.excluded_places]
        if not left and restriction.place_scope != "worldwide":
            return  # "Not open to candidates in Brazil" alone says nothing else
        restriction = restriction.model_copy(update={"places": left})
    elif _excludes_places(restriction):
        # Not a "place" issue: a source's own "open to anyone" must not turn it into a note.
        found.issues.append(
            _Issue(
                "The posting leaves some places out, and the code cannot be sure which.",
                restriction.quotes,
                recruiter_question=f"Is the role open to candidates living in "
                f"{_country_name(country)}?",
            )
        )
        return

    places = _with_country_names(restriction.places, found.located.country_names)
    if country in places.countries:
        if restriction.evidence_kind == "explicit":
            found.met.append(restriction)  # an inferred hint is never a compatible signal
        return

    # "Work from anywhere" and nothing else about places: open to the user too. Any other
    # restriction of the posting is still judged on its own and can exclude them.
    pure_anywhere = (
        places.worldwide or (not restriction.places and restriction.place_scope == "worldwide")
    ) and not (places.countries or places.ambiguous or places.unknown)
    if pure_anywhere:
        if restriction.evidence_kind == "explicit":
            found.met.append(restriction)
            found.anywhere.append(restriction)
        return

    where = ", ".join(restriction.places) or "an unspecified place"
    question = f"Is the role open to candidates living in {_country_name(country)}?"
    undetermined = (
        places.ambiguous
        or places.unknown
        or places.worldwide
        or not restriction.places
        or restriction.place_scope == "worldwide"
    )
    if undetermined:
        # The unreadable part might include the user's country: not enough to rule them out.
        found.issues.append(
            _Issue(
                f"The posting names a place that cannot be matched to your country ({where}).",
                restriction.quotes,
                recruiter_question=question,
                kind="place",
            )
        )
    elif restriction.evidence_kind == "explicit" and restriction.kind not in contradicted:
        found.unmet.append(
            _Unmet(
                f'The posting is limited to {where} ("{_first_quote(restriction)}"), and your '
                f"profile says {_country_name(country)}.",
                f"the posting limits it to {where}",
                restriction.quotes,
            )
        )
    else:
        found.issues.append(
            _Issue(
                f"The posting hints at a restriction to {where}, which does not include "
                f"{_country_name(country)}.",
                restriction.quotes,
                recruiter_question=question,
                kind="place",
            )
        )


def _with_country_names(places: list[str], country_names: dict[str, str]) -> PlaceResolution:
    """The places as the country table reads them, with whole country names it lacks ("Japan")
    read from GeoNames. Any other place it cannot read leaves the restriction unknown."""
    unread = [place for place in places if resolve_places([place]).unknown]
    if not unread or any(place not in country_names for place in unread):
        return resolve_places(places)
    known = resolve_places([place for place in places if place not in unread])
    return PlaceResolution(
        countries=known.countries | frozenset(country_names[place] for place in unread),
        worldwide=known.worldwide,
        ambiguous=known.ambiguous,
        unknown=known.unknown,
        names=list(places),
    )


def _judge_excluded(
    restriction: Restriction, country: str, contradicted: set[str], found: _Findings
) -> bool:
    """Places the restriction leaves out, named by its verified quotes ("Remote in LATAM, not
    open to Brazil"). True when that settles the restriction for this user.

    Leaving out the user's country is a "no" like any explicit restriction (a doubt when it is
    only inferred or contradicted); leaving out only other countries says nothing against the
    user, so the rest of the restriction is judged as if the exclusion were not there. Excluded
    places the code cannot read keep the job doubtful: they might include the user.
    """
    excluded = _with_country_names(restriction.excluded_places, found.located.country_names)
    where = ", ".join(restriction.excluded_places)
    question = f"Is the role open to candidates living in {_country_name(country)}?"
    if country in excluded.countries:
        if restriction.evidence_kind == "explicit" and restriction.kind not in contradicted:
            found.unmet.append(
                _Unmet(
                    f'The posting leaves out {where} ("{_first_quote(restriction)}"), and your '
                    f"profile says {_country_name(country)}.",
                    f"the posting leaves out {where}",
                    restriction.quotes,
                )
            )
        else:
            found.issues.append(
                _Issue(
                    f"The posting may leave out {where}, which includes {_country_name(country)}.",
                    restriction.quotes,
                    recruiter_question=question,
                )
            )
        return True
    if excluded.unknown or excluded.ambiguous or excluded.worldwide:
        found.issues.append(
            _Issue(
                f"The posting leaves out {where}, and the code cannot be sure whether that "
                f"includes {_country_name(country)}.",
                restriction.quotes,
                recruiter_question=question,
            )
        )
        return True
    return False


def _excludes_places(restriction: Restriction) -> bool:
    """The restriction's own words leave places out ("not open to candidates in Brazil"), but the
    extraction named no excluded place the quotes confirm.

    Always doubtful, whoever the user is: the code cannot say which places are left out, and a
    marker can also appear in a sentence that excludes nothing ("Must reside in Chile,
    except during onboarding"), so neither a yes nor a no would be safe. The quotes are
    verified against the posting, so this reads the employer's words, not the model's.
    """
    return quote_has_any(restriction, EXCLUSION_MARKERS)


def _judge(
    restriction: Restriction, constraints: Constraints, contradicted: set[str], found: _Findings
) -> None:
    label = _LABEL[restriction.kind]
    quote = _first_quote(restriction)
    if restriction.kind == "timezone":  # decided in spike 1.5: shown, never blocks
        found.warnings.append(f'Working hours: "{quote}"' if quote else "Working hours mentioned.")
    elif restriction.evidence_kind == "contradictory":
        found.issues.append(
            _Issue(
                f"The posting contradicts itself about {label}.",
                restriction.quotes,
                recruiter_question=f"The posting says conflicting things about {label}. "
                "Which one applies?",
            )
        )
    elif restriction.kind == "modality":
        return  # covered by `work_modality`
    elif restriction.kind == "payroll" and not is_us_payroll(restriction):
        # An ordinary contract type says nothing about where you may live: a badge, not a verdict.
        # A "1099 contractor" too: a contractor abroad signs a W-8BEN instead, so it rules no one
        # out by itself.
        note = " (abroad, contractors usually sign a W-8BEN instead)" if "1099" in quote else ""
        found.warnings.append(
            f'Contract type: "{quote}"{note}' if quote else "Contract type mentioned."
        )
    elif restriction.kind == "location":
        _judge_location(restriction, constraints, contradicted, found)
    elif restriction.evidence_kind == "explicit" and restriction.kind == "visa":
        found.issues.append(
            _Issue(
                "The posting asks for a visa, which is not checked: your profile does not "
                "record visas.",
                restriction.quotes,
                recruiter_question="The posting mentions a visa. Does it apply to me?",
            )
        )
    elif restriction.evidence_kind == "explicit" and _excludes_places(restriction):
        # "Not open to US citizens" comes back with the place "US": read as a requirement, it
        # would rule out everyone but the people it excludes.
        found.issues.append(
            _Issue(
                f"The posting leaves some people out of {label}, and the code cannot be sure whom.",
                restriction.quotes,
                recruiter_question=f"The posting mentions {label}. Does it apply to me?",
            )
        )
    elif restriction.evidence_kind == "explicit":  # citizenship, work authorization, US payroll
        for check in check_requirement(restriction, constraints):
            _record(check, restriction, restriction.kind in contradicted, found)
    else:
        found.warnings.append(f"Possible requirement about {label} (inferred, not checked).")


def _record(
    check: RequirementCheck, restriction: Restriction, contradicted: bool, found: _Findings
) -> None:
    """Where one requirement check leaves the job. A met one adds nothing: it says who may be
    hired, not where the work can be done from. An unmet one the posting contradicts elsewhere
    is only a doubt."""
    quote = _first_quote(restriction)
    if check.outcome == "unmet" and contradicted:
        found.issues.append(
            _Issue(
                f"The posting asks for {check.asks_for} and says otherwise elsewhere.",
                restriction.quotes,
                recruiter_question=f"Does the role require {check.asks_for}?",
            )
        )
    elif check.outcome == "unmet":
        found.unmet.append(
            _Unmet(
                f'The posting asks for {check.asks_for} ("{quote}"), and your profile does not '
                "have it.",
                f"the posting asks for {check.asks_for}",
                restriction.quotes,
            )
        )
    elif check.outcome == "ask_user":
        found.issues.append(
            _Issue(
                f"The posting asks for {check.asks_for}, and your profile does not say yet.",
                restriction.quotes,
                profile_question=check.question,
            )
        )
    elif check.outcome == "unclear":
        found.issues.append(
            _Issue(
                f"The posting asks for {check.asks_for}, which cannot be matched to your profile.",
                restriction.quotes,
                recruiter_question=check.question,
            )
        )


def _not_eligible(found: _Findings, constraints: Constraints) -> EligibilityResult:
    country = _country_name(constraints.country or "")
    parts = [unmet.reason for unmet in found.unmet]
    quotes = [quote for unmet in found.unmet for quote in unmet.quotes]
    if found.declared_no is not None:
        parts.append(f"{found.declared_no.reason}, and your profile says {country}.")
        quotes.append(found.declared_no.quote)
    return EligibilityResult(
        "not_eligible", " ".join(parts), quotes=quotes, warnings=found.warnings
    )


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(item for item in items if item))


def _weigh_declared(signal: DeclaredSignal, found: _Findings, country: str) -> None:
    """Fold the source's own policy into what the text said.

    Open to the user: places the code could not read become notes ("Remote (New York - EST)"),
    and a clear exclusion in the text becomes a contradiction. Closed: a "no", whatever the text
    says (user decision).
    """
    question = f"Is the role open to candidates living in {country}?"
    if signal.open:
        for unmet in found.unmet:
            found.issues.append(
                _Issue(
                    f"{signal.reason}, but {unmet.conflict}.",
                    [signal.quote, *unmet.quotes],
                    recruiter_question=question,
                )
            )
        found.unmet = []
        for issue in [i for i in found.issues if i.kind == "place"]:
            found.issues.remove(issue)
            quote = issue.quotes[0] if issue.quotes else ""
            found.warnings.append(
                f'Place mentioned: "{quote}"' if quote else "A place is mentioned."
            )
        return
    # Closed: the employer's own policy rules the user out, whatever the text says.
    found.declared_no = signal


def _modality_evidence(
    facts: JobFacts, declared: Declared | None, contradicted: set[str]
) -> tuple[str, list[str]]:
    """The job's modality and the evidence that states it; no evidence when it is only the
    model's reading. The employer's own field beats a reading of the text."""
    if declared is not None and declared.modality != "unknown":
        kind = declared.modality.replace("onsite", "on-site")
        where = f" in {declared.offices}" if declared.offices else ""
        source = declared.source or "the source"
        return declared.modality, [f"As listed on {source}: {kind} job{where}"]
    if "modality" in contradicted:
        return facts.work_modality, []
    quotes = [
        quote
        for restriction in facts.restrictions
        if restriction.kind == "modality" and restriction.evidence_kind == "explicit"
        for quote in restriction.quotes
    ]
    return facts.work_modality, quotes


def _offered_quote(quotes: list[str], accepted: Sequence[str] | None) -> str:
    """A quote that offers only a modality the user accepts, "" if none.

    A posting may set the modality by place ("Buenos Aires: hibrido", "Resto del pais: 100%
    remoto"): then the job depends on where the user lives and is never ruled out for its
    modality. A quote that names other modalities too offers nothing: "2 dias presenciales + 3
    dias remotos" is a hybrid job.
    """
    for quote in quotes:
        named = {name for name, words in MODALITY_WORDS.items() if text_has_any(quote, words)}
        if len(named) == 1 and named <= set(accepted or ()):
            return quote
    return ""


def _modality_not_accepted(
    modality: str, quotes: list[str], constraints: Constraints, warnings: list[str]
) -> EligibilityResult | None:
    """A hybrid or on-site job, stated by the posting or the source, that the user said they do
    not accept. Only a stated modality rules a job out; the model's reading alone never does."""
    accepted = constraints.accepted_modalities
    if modality not in ("hybrid", "onsite") or not accepted or modality in accepted or not quotes:
        return None
    names = " or ".join(m.replace("onsite", "on-site") for m in accepted)
    return EligibilityResult(
        "not_eligible",
        f'The job is {modality.replace("onsite", "on-site")} ("{quotes[0]}"), and your profile '
        f"accepts only {names} work.",
        quotes=quotes,
        warnings=warnings,
    )


def _office_outside(
    office: OfficeReach, modality: str, stated: list[str], found: _Findings
) -> EligibilityResult | None:
    """Fold the office's reach into the findings; a "no" when it is certainly out of reach.

    Out of reach rules the job out only when its modality is stated (the source's field or a
    verified quote), like a modality the person does not accept: the model's reading alone
    never discards a job.
    """
    kind = modality.replace("onsite", "on-site")
    where = office.office.written if office.office else ""
    if office.reach == "reachable":
        found.warnings.append(f"Office: {office.describe()}")
        return None
    if office.reach == "unreachable":
        distance = office.describe() if office.distance_km is not None else ""
        position = distance or (
            f"in {_country_name(office.office.country)}" if office.office else "elsewhere"
        )
        reason = f"its office ({where}) is {position}, outside your office areas"
        if stated:
            return EligibilityResult(
                "not_eligible",
                f'The job is {kind} ("{stated[0]}"), and {reason}.',
                quotes=stated,
                warnings=found.warnings,
            )
        found.issues.append(
            _Issue(
                f"If the job is {kind}, {reason}.",
                recruiter_question="Is the job remote, or must I go to the office?",
            )
        )
        return None
    missing_areas = office.why == "your office areas are not set"
    found.issues.append(
        _Issue(
            f"The job is {kind}, and {office.why}.",
            recruiter_question="" if missing_areas else "Where exactly is the office?",
            profile_question="Where can you go to an office? Tell me where you live and how "
            "many km you would travel, or the neighbourhoods or zones you accept."
            if missing_areas
            else "",
        )
    )
    return None


def evaluate_eligibility(
    facts: JobFacts,
    constraints: Constraints,
    declared: Declared | None = None,
    located: JobPlaces | None = None,
) -> EligibilityResult:
    """`located`: where the job is, resolved beforehand (`locate_job`); without it, offices
    cannot be measured and every place the country table cannot read stays unknown."""
    if not facts.is_job_posting:
        return EligibilityResult("doubtful", "The text does not look like a job posting.")

    contradicted = {r.kind for r in facts.restrictions if r.evidence_kind == "contradictory"}
    found = _Findings(located=located or JobPlaces([]))
    for restriction in facts.restrictions:
        _judge(restriction, constraints, contradicted, found)

    signal = read_declared(declared, constraints.country) if declared else None
    country = _country_name(constraints.country or "")
    if signal is not None:
        _weigh_declared(signal, found, country)

    if found.unmet or found.declared_no:  # a certain "no" outweighs any doubt elsewhere
        return _not_eligible(found, constraints)

    modality, modality_quotes = _modality_evidence(facts, declared, contradicted)
    rejected = _modality_not_accepted(modality, modality_quotes, constraints, found.warnings)
    # Only a modality the user does not accept can be offered "somewhere else" by the posting.
    offered = _offered_quote(modality_quotes, constraints.accepted_modalities) if rejected else ""
    if rejected is not None and not offered:
        return rejected
    if offered and modality in ("hybrid", "onsite"):
        found.issues.append(
            _Issue(
                f"The modality depends on where you live, and the posting offers work you "
                f'accept somewhere ("{offered}").',
                [offered],
                recruiter_question="Which work modality would apply where I live?",
            )
        )
    office: OfficeReach | None = None
    accepted = constraints.accepted_modalities
    if modality in ("hybrid", "onsite") and not offered and accepted and modality not in accepted:
        # Only the model's reading (a stated one returned above): ask the recruiter, and never
        # ask someone who does not go to offices where they would go to one.
        names = " or ".join(m.replace("onsite", "on-site") for m in accepted)
        found.issues.append(
            _Issue(
                f"The posting reads as {modality.replace('onsite', 'on-site')} work without "
                f"stating it, and your profile accepts only {names} work.",
                recruiter_question="Is the job remote, or must I go to the office?",
            )
        )
    elif modality in ("hybrid", "onsite") and not offered:
        office = office_reach(found.located.offices, constraints.office_areas)
        outside = _office_outside(office, modality, modality_quotes, found)
        if outside is not None:
            return outside

    if found.issues:
        return EligibilityResult(
            "doubtful",
            " ".join(issue.reason for issue in found.issues),
            quotes=_unique([q for issue in found.issues for q in issue.quotes]),
            profile_questions=_unique([i.profile_question for i in found.issues]),
            recruiter_questions=_unique([i.recruiter_question for i in found.issues]),
            warnings=found.warnings,
        )

    if office is not None and office.reach == "reachable":
        return EligibilityResult(
            "eligible",
            f"The office is {office.describe()}, within your office areas, and no restriction "
            "you do not meet was found.",
            quotes=modality_quotes + [q for r in found.met for q in r.quotes],
            warnings=found.warnings,
        )
    if found.met:
        first = found.met[0]
        audience = "candidates anywhere" if first in found.anywhere else country
        return EligibilityResult(
            "eligible",
            f'The posting is open to {audience} ("{_first_quote(first)}") and no '
            "restriction you do not meet was found.",
            quotes=[q for r in found.met for q in r.quotes]
            + ([signal.quote] if signal and signal.open else []),
            warnings=found.warnings,
        )
    if signal is not None and signal.open:
        return EligibilityResult(
            "eligible",
            f"{signal.reason}, and no restriction you do not meet was found.",
            quotes=[signal.quote],
            warnings=found.warnings,
        )
    return EligibilityResult(
        "doubtful",
        "The posting says nothing about where you can work from.",
        recruiter_questions=[f"Can this role be done from {country or 'my country'}?"],
        warnings=found.warnings,
    )
