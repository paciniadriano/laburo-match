"""Deterministic checks of a draft: every rule is a yes-or-no question code can answer.

Truthfulness rules compare a sentence with the evidence it cites, never with a requirement's
matching level (a `met` can be wrong when a split drops a qualifier). The editor gets their
failures to fix; whatever still fails a truthfulness rule after the last round is deleted by
the safety net. Form rules (length, language, a gap label that is not one of the
job's, a sentence told twice) are fixed by the editor or trimmed, and never delete a sentence.

Every rule can be met by editing (reword with the item's words, cite the right item, or drop
the sentence), so no rule can keep the loop from ending.

Text inside a placeholder ("[To fill in: …]") is the user's to write and is never checked, and
evidence labels left in the text ("(E3)") are ignored here and removed before the draft is shown.
"""

import math
import re
import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Literal

from src.app.drafting.inputs import DraftContext
from src.app.drafting.letter import letter_text
from src.app.profile.evidence import union_years
from src.config.constants import MAX_JOB_SENTENCES
from src.config.data.banned_phrases import BANNED_PHRASES
from src.config.data.draft_terms import (
    AUTHORIZATION_OR_LOCATION,
    DOUBT,
    LACK,
    SALARY,
    STOPWORDS,
)
from src.core.links import LINK, LINK_END, link_tail, links_in
from src.core.text import YEARS, fold, stated_years
from src.db.models import Evidence
from src.models.drafting import DraftContent, Sentence
from src.models.profile import WritingStyle

# The rules whose failures the safety net deletes when they remain after the last round.
TRUTH_RULES = frozenset(
    {
        "unknown_evidence",
        "unsupported_name",
        "unknown_name",
        "invented_link",
        "years_overstated",
        "number_not_in_evidence",
        "salary_mentioned",
        "authorization_or_location",
        "banned_phrase",
        "uncited_names_evidence",
        "too_many_job_sentences",
        "lack_without_bridge",
        "self_doubt",
    }
)

# The letter's frame: lines around the body that cite nothing. They are checked as sentences
# that cite nothing, so a company copied from a style example ("Hi Tallo team,") is caught.
FRAME = ("greeting", "sign_off", "signature")

PLACEHOLDER = re.compile(r"\[[^\]]*\]")
LABELS = re.compile(r"\s*\(\s*E\d+(?:\s*[,;]\s*E\d+)*\s*\)")
# "5 years", "4.9 years", "3+ años" (accents removed first, so "años" reads "anos").
_YEARS = YEARS
_STANDALONE_NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)*(?!\w)")
_ANY_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_CURRENCY_AMOUNT = re.compile(
    r"(?:US\$|U\$S|R\$|\$|€|\b(?:USD|ARS|BRL|EUR|MXN|CLP|COP|PEN|UYU)\b)\s?\d"
)
# A letter sentence sharing this many words in a row with an earlier one tells it again. Read on
# 90 drafts (2026-12-09): 5 marked 19, all a proof retold in the gap sentence; checked on every
# sentence it also marked 4 openings such as "At Nimbus Logistics I" followed by different
# facts, an editor round for nothing, accepted (2026-12-10) to catch repeats anywhere.
_RETOLD_WORDS = 5
_SHORT_NAME = 3  # names this short ("Go", "R", "AWS") match case-sensitively: "go live" is no Go
_END_OF_CLAUSE = (".", ":", "!", "?", ";")
_TOKEN_EDGES = ".,;:!?()\"'“”«»¿¡"


@dataclass(frozen=True)
class Place:
    """Where a failure is: a letter sentence, an answer sentence, a piece of the letter's
    frame (greeting, sign-off, signature), or the draft."""

    part: Literal["letter", "answer", "draft", "greeting", "sign_off", "signature"]
    index: int = 0  # paragraph or answer number, from 1
    sentence: int = 0  # sentence number inside it, from 1; 0 for the whole part

    def __str__(self) -> str:
        if self.part == "draft":
            return "the draft"
        if self.part in FRAME:
            return f"the {self.part.replace('_', '-')}"
        name = "letter paragraph" if self.part == "letter" else self.part
        where = f"{name} {self.index}"
        return f"{where}, sentence {self.sentence}" if self.sentence else where


@dataclass(frozen=True)
class CheckFailure:
    rule: str
    place: Place
    problem: str  # in English, for the editor

    @property
    def truthfulness(self) -> bool:
        return self.rule in TRUTH_RULES


def check_draft(
    draft: DraftContent, context: DraftContext, style: WritingStyle, given: str = ""
) -> list[CheckFailure]:
    """`given` is what the user wrote for this version besides the profile: their feedback and
    the draft it corrects, whose links already passed. A link may come from there or from what
    the model read, and from nowhere else."""
    vocabulary = _alnum(context.text)
    links = links_in(context.text) | links_in(given)
    # A banned phrase the user writes themselves is their voice (`habits`); one they asked to
    # avoid never is.
    banned = (phrase for phrase in BANNED_PHRASES if phrase not in context.habits.phrases)
    avoided = (*banned, *(style.phrases_to_avoid or ()))
    failures: list[CheckFailure] = []
    questions = {a: answer.question for a, answer in enumerate(draft.answers, 1)}
    for place, sentence in sentences_of(draft):
        topic = questions.get(place.index, "") if place.part == "answer" else ""
        failures += _check_sentence(sentence, place, topic, context, vocabulary, avoided)
        failures += _invented_links(sentence.text, place, links)
    for part in FRAME:
        line = Sentence(text=getattr(draft, part), evidence_ids=[], gap="")
        if line.text.strip():
            failures += _check_sentence(line, Place(part), "", context, vocabulary, avoided)
            failures += _invented_links(line.text, Place(part), links)
    failures += _job_sentence_limit(draft, context)
    failures += _retells(draft)
    failures += _years_twice(draft, context)
    if not context.habits.semicolons:
        failures += _semicolons(draft)
    failures += _form(draft, context)
    return failures


def sentences_of(draft: DraftContent) -> Iterator[tuple[Place, Sentence]]:
    for p, paragraph in enumerate(draft.letter, 1):
        for s, sentence in enumerate(paragraph.sentences, 1):
            yield Place("letter", p, s), sentence
    for a, answer in enumerate(draft.answers, 1):
        for s, sentence in enumerate(answer.sentences, 1):
            yield Place("answer", a, s), sentence


def checkable(text: str) -> str:
    """The text code judges: without placeholders, evidence labels or links. A link is checked
    whole by `invented_link`; read as words, "github.com/ana/docker-demo" would name Docker."""
    without_links = LINK.sub(lambda link: " " + link_tail(link.group(0)), text)
    return LABELS.sub("", PLACEHOLDER.sub(" ", without_links))


# --- sentences -------------------------------------------------------------------------------


def _check_sentence(
    sentence: Sentence,
    place: Place,
    topic: str,  # the question an answer's sentence answers; "" in the letter
    context: DraftContext,
    vocabulary: str,
    avoided: Sequence[str],
) -> list[CheckFailure]:
    text = checkable(sentence.text)
    items, unknown = _cited(sentence.evidence_ids, context)
    failures = (
        [CheckFailure("unknown_evidence", place, f"Cites unknown {unknown}.")] if unknown else []
    )
    # A wrong gap label is a labelling problem, not a false claim: the editor fixes it, and it
    # never deletes the sentence. Only a real gap of the job may be named without evidence.
    gap = sentence.gap if any(_same_name(sentence.gap, g) for g in context.gaps) else ""
    if sentence.gap and not gap:
        failures.append(
            CheckFailure(
                "gap_unknown",
                place,
                f'"{sentence.gap}" is not one of the job\'s gaps. Copy one exactly: '
                + "; ".join(f'"{g}"' for g in context.gaps),
            )
        )
    if items:
        failures += _names_supported(text, items, gap, place, context)
        allowed_numbers = _numbers_of(items)
    else:
        failures += _uncited_names(text, place, context)
        allowed_numbers = _numbers_in(context.posting_text)
    if gap:
        # A gap names what the job asks, with its numbers ("Java 8", "WCAG 2.1"), and the label
        # may be a part the split wrote without them ("Java"), so any gap's numbers are allowed.
        allowed_numbers |= _numbers_in(" ".join(context.gaps))
    failures += _years_rule(text, topic, items, place, context)
    failures += _shared_rules(text, allowed_numbers, place, vocabulary, avoided)
    failures += _lack_rules(text, sentence, items, place)
    return failures


def _lack_rules(
    text: str, sentence: Sentence, items: Sequence[Evidence], place: Place
) -> list[CheckFailure]:
    """A draft may say what the candidate lacks only in a gap sentence that cites the real
    experience it bridges to ("I have not used Kubernetes; I deployed our services with
    Docker"), and never doubts them ("I am not sure", "no demostré"): a lack with nothing next
    to it, or a doubt, only takes away from the application. Both are truthful and still
    deleted: the draft is the user's case, and the interview checklist keeps the gaps."""
    folded = fold(text)
    if _has_any(folded, DOUBT):
        return [
            CheckFailure(
                "self_doubt",
                place,
                "Doubts the candidate's own ability or understanding: say what they did "
                "instead, citing it, or drop the sentence.",
            )
        ]
    bridged = bool(sentence.gap) and bool(items)
    if (sentence.gap or _has_any(folded, LACK)) and not bridged:
        return [
            CheckFailure(
                "lack_without_bridge",
                place,
                "Says what the candidate lacks without the real experience that bridges it: a "
                "lack goes only in the one gap sentence, labelled with its gap and citing that "
                "experience; otherwise drop it.",
            )
        ]
    return []


def _years_rule(
    text: str, topic: str, items: list[Evidence], place: Place, context: DraftContext
) -> list[CheckFailure]:
    """Years have one source, so a draft never states more than the card shows.

    A sentence about something the job asks years of (named in it, or in the question it
    answers) may state at most the years `level_job` counted for it, and never more years of a
    technology of the candidate's than the jobs the profile says it was used at add up to (a
    requirement such as "web applications with React" counts every web job, React or not);
    about a technology no requirement counts, none (a skill has no years of its own, and the
    jobs it was used at may have been spent mostly on other things); about experience in
    general, the union of the cited jobs' periods, or the total of every dated job the
    introduction gives (INTRODUCTION), the larger. Accepted limit: a figure up to that total
    passes even when the sentence ties it to one job; the model reads each job's own years in
    EVIDENCE, and a career's total is never more than the career. A figure the user wrote in
    their "about me", cited by the sentence, is theirs to round and always passes.
    """
    # The user's own figure, cited from their "about me", stands as they wrote it.
    own = {years for item in items if item.kind == "about" for years in stated_years(item.quote)}
    stated = [
        (match.group(0), years)
        for match in _YEARS.finditer(_deaccent(text).lower())
        if (years := float(match.group(1).replace(",", "."))) not in own
    ]
    if not stated:
        return []
    named = _mentions(f"{text} {topic}", _known_names(context))
    counted = [
        years
        for names, years in context.years_asked
        if any(_same_name(name, asked) for name in named for asked in names)
    ]
    skills = [name for name in named if name in _skill_names(context)]
    if counted:
        limit = None if None in counted else min(y for y in counted if y is not None)
        why = (
            f"the job's count for {', '.join(named)} is {limit}"
            if limit is not None
            else f"no years are shown for {', '.join(named)}"
        )
        for skill in skills:  # a cap, never a grant: the jobs it was used at
            used = _years_used(skill, context)
            if limit is not None and (used is None or used < limit):
                limit = used
                why = (
                    f"{skill} was used at jobs adding up to {used}"
                    if used is not None
                    else f"no dated job shows where {skill} was used"
                )
    elif skills:
        limit, why = None, f"no years are counted for {', '.join(skills)}"
    else:
        intervals = [i for item in items for i in context.job_intervals.get(item.label, [])]
        cited = math.floor(union_years(intervals) * 10) / 10 if intervals else None
        limit = max((y for y in (cited, context.total_years) if y is not None), default=None)
        why = (
            f"the candidate's jobs add up to {limit} in all"
            if limit is not None
            else "it cites no dated job"
        )
        named = []  # the limit is the career itself: nothing to move the figure away from
    return [
        CheckFailure(
            "years_overstated", place, _years_problem(words, years, why, limit, named, context)
        )
        for words, years in stated
        if limit is None or years > limit
    ]


def _years_problem(
    words: str,
    years: float,
    why: str,
    limit: float | None,
    named: list[str],
    context: DraftContext,
) -> str:
    """What the editor reads, so that it fixes the figure without breaking the sentence.

    A figure no larger than the career's total, in a sentence that names a skill or a
    requirement, may be the career itself ("18 years of experience, most recently at Publicis,
    where I worked on a media optimization platform"): the fix is a sentence of its own for it.
    Told only to leave the years out, the editor cut them and left "I'm a software engineer, most
    recently as a…" (Azure, 2026-12-18), and told only the job's count it could lower the career
    to that count. The check itself is unchanged: the figure still fails beside the name.
    """
    otherwise = "leave the years out" if limit is None else f"state at most {limit}"
    if not named:
        return f"States {words}, but {why}."
    if context.total_years is None or years > context.total_years:
        return (
            f"States {words}, but {why}; {otherwise}."
            if limit is None
            else f"States {words}, but {why}."
        )
    return (
        f"States {words}, but {why}. If {words} is the candidate's experience in general, say it "
        f"in a sentence of its own that does not name {', '.join(named)}, and the rest in the next "
        f"sentence; otherwise {otherwise}."
    )


def _years_used(skill: str, context: DraftContext) -> float | None:
    """The union of the dated jobs a skill rests on (`based_on`), as the model sees years."""
    item = next(e for e in context.evidence.values() if e.name == skill)
    intervals = [i for label in item.based_on or [] for i in context.job_intervals.get(label, [])]
    return math.floor(union_years(intervals) * 10) / 10 if intervals else None


def _shared_rules(
    text: str,
    allowed_numbers: set[str],
    place: Place,
    vocabulary: str,
    avoided: Sequence[str],
) -> list[CheckFailure]:
    """The rules every piece of draft text meets, cited or not."""
    failures: list[CheckFailure] = []
    plain = _deaccent(text).lower()
    years_spans = [match.span() for match in _YEARS.finditer(plain)]
    for match in _STANDALONE_NUMBER.finditer(plain):
        inside_years = any(start <= match.start() < end for start, end in years_spans)
        if not inside_years and _number_key(match.group(0)) not in allowed_numbers:
            failures.append(
                CheckFailure(
                    "number_not_in_evidence",
                    place,
                    f"The number {match.group(0)} is not in what it cites.",
                )
            )
    unknown_names = _unknown_names(text, vocabulary)
    if unknown_names:
        failures.append(
            CheckFailure(
                "unknown_name",
                place,
                f"Names {', '.join(unknown_names)}, found nowhere in the CV, the evidence or "
                "the posting.",
            )
        )
    folded = fold(text)
    if _has_any(folded, SALARY) or _CURRENCY_AMOUNT.search(text):
        failures.append(CheckFailure("salary_mentioned", place, "Talks about pay."))
    if _has_any(folded, AUTHORIZATION_OR_LOCATION):
        failures.append(
            CheckFailure(
                "authorization_or_location",
                place,
                "States authorization, citizenship, visa or where the candidate lives; leave "
                "a placeholder for the user instead.",
            )
        )
    used = [phrase for phrase in avoided if _has_term(folded, fold(phrase))]
    if used:
        failures.append(CheckFailure("banned_phrase", place, f"Uses {', '.join(map(repr, used))}."))
    return failures


def _names_supported(
    text: str, items: list[Evidence], gap: str, place: Place, context: DraftContext
) -> list[CheckFailure]:
    """A requirement or a skill the sentence names must be in the words of what it cites,
    except the gap it argues."""
    cited = {item.label for item in items}
    # A skill the profile says was used at a cited job is supported by citing the job: the
    # profile's reading already ties them ("React" at Pampa Fintech).
    used_there = [
        item.name
        for item in context.evidence.values()
        if item.kind == "skill" and cited & set(item.based_on or [])
    ]
    words = " ".join([*(f"{item.name} {item.quote}" for item in items), *used_there])
    missing = [
        name
        for name in _mentions(text, _known_names(context))
        if not (gap and _same_name(name, gap)) and not _names(words, name)
    ]
    if not missing:
        return []
    return [
        CheckFailure(
            "unsupported_name",
            place,
            f"Names {', '.join(missing)}, which the items it cites do not mention. "
            + " ".join(_holders(name, context) for name in missing),
        )
    ]


def _holders(name: str, context: DraftContext) -> str:
    """Which items name it, so the editor can cite them instead of guessing or deleting."""
    labels = [
        item.label
        for item in context.evidence.values()
        if _names(f"{item.name} {item.quote}", name)
    ]
    if not labels:
        return f"No item names {name}: drop it."
    return f"{name} is in {', '.join(labels)}: cite it, or drop the name."


def _uncited_names(text: str, place: Place, context: DraftContext) -> list[CheckFailure]:
    """A sentence that cites nothing may name what the job asks (its title included), never the
    candidate's skills."""
    atoms = {fold(atom) for atom in context.atoms}
    named = [
        name
        for name in _mentions(text, [*_known_names(context), context.title])
        if name in _skill_names(context) and fold(name) not in atoms
    ]
    if not named:
        return []
    return [
        CheckFailure(
            "uncited_names_evidence",
            place,
            f"Names the candidate's {', '.join(named)} without citing evidence.",
        )
    ]


def _job_sentence_limit(draft: DraftContent, context: DraftContext) -> list[CheckFailure]:
    """At most MAX_JOB_SENTENCES letter sentences that cite nothing may name what the job asks:
    the letter talks about the candidate, not the role. Each one past the limit fails."""
    naming = [
        place
        for place, sentence in sentences_of(draft)
        if place.part == "letter"
        and not sentence.evidence_ids
        and any(_names(checkable(sentence.text), atom) for atom in context.atoms)
    ]
    return [
        CheckFailure(
            "too_many_job_sentences",
            place,
            f"More than {MAX_JOB_SENTENCES} sentences without evidence talk about the job.",
        )
        for place in naming[MAX_JOB_SENTENCES:]
    ]


# --- form ------------------------------------------------------------------------------------


def _retells(draft: DraftContent) -> list[CheckFailure]:
    """A letter sentence must not tell again what an earlier one told: with a short CV the
    model repeats a proof (in a gap sentence most of all), and a reader notices it told twice.
    Form, never deleted: the editor points back to it or says something new."""
    failures: list[CheckFailure] = []
    earlier: list[tuple[Place, Sentence]] = []
    for place, sentence in sentences_of(draft):
        if place.part != "letter":
            continue
        retold = next(
            ((where, run) for where, told in earlier if (run := _shared_run(told, sentence))),
            None,
        )
        if retold:
            where, run = retold
            failures.append(
                CheckFailure(
                    "retells",
                    place,
                    f'Tells again what {where} said ("{run}"): point back to it in a few words '
                    '("that migration", "ese backend"), or say something new.',
                )
            )
        earlier.append((place, sentence))
    return failures


def _years_twice(draft: DraftContent, context: DraftContext) -> list[CheckFailure]:
    """Years of experience in general are said once, in the introduction.

    Only sentences that name no technology or requirement count: "4 years of React" next to
    "4 years at Publicis" are two facts, while "more than 14 years" next to "14 years of
    experience" is one fact told twice, which `_retells` (5 words in a row) does not see.
    """
    names = _known_names(context)
    said: dict[float, Place] = {}
    failures: list[CheckFailure] = []
    for place, sentence in sentences_of(draft):
        if place.part != "letter" or _mentions(sentence.text, names):
            continue
        for match in _YEARS.finditer(_deaccent(sentence.text).lower()):
            years = float(match.group(1).replace(",", "."))
            if years in said and said[years] != place:
                where = str(said[years])
                failures.append(
                    CheckFailure(
                        "years_twice",
                        place,
                        f"States {match.group(0)} again ({where} already did): say the years "
                        "of experience once, in the introduction.",
                    )
                )
            said.setdefault(years, place)
    return failures


def _shared_run(told: Sentence, sentence: Sentence) -> str:
    """The first run of `_RETOLD_WORDS` words of `sentence` that `told` also has, or ""."""
    told_words = fold(checkable(told.text)).split()
    told_runs = {
        tuple(told_words[i : i + _RETOLD_WORDS]) for i in range(len(told_words) - _RETOLD_WORDS + 1)
    }
    words = fold(checkable(sentence.text)).split()
    for i in range(len(words) - _RETOLD_WORDS + 1):
        if (run := tuple(words[i : i + _RETOLD_WORDS])) in told_runs:
            return " ".join(run)
    return ""


def _semicolons(draft: DraftContent) -> list[CheckFailure]:
    """A letter is plain sentences: a semicolon reads like a document, and the user marked it
    in every variant of the first letter experiment (2026-12-11). Form, never deleted; not
    checked when the user writes them themselves (`habits`)."""
    return [
        CheckFailure(
            "semicolon",
            place,
            "Uses a semicolon: write two sentences, or join the parts with a word "
            "(and, but, so / y, pero, así que).",
        )
        for place, sentence in sentences_of(draft)
        if ";" in checkable(sentence.text)
    ]


def _form(draft: DraftContent, context: DraftContext) -> list[CheckFailure]:
    failures: list[CheckFailure] = []
    letter = letter_text(draft)
    limit = context.letter_cap
    words = len(letter.split())
    if words > limit:
        failures.append(
            CheckFailure("letter_too_long", Place("letter"), f"{words} words; at most {limit}.")
        )
    answers = " ".join(s.text for a in draft.answers for s in a.sentences)
    for part, text, language in (
        ("letter", letter, context.posting_language),
        ("answer", answers, context.posting_language),
    ):
        found = language_of(text)
        if found and language in STOPWORDS and found != language:
            failures.append(
                CheckFailure(
                    "wrong_language",
                    Place(part),  # pyright: ignore[reportArgumentType]
                    f"Written in {found}; it should be in {language}.",
                )
            )
    return failures


def language_of(text: str) -> str:
    """ "en", "es" or "pt" when the text says so clearly (3+ telling words, most of one
    language); "" when it is too short to tell."""
    words = fold(checkable(text)).split()
    counts = {lang: sum(word in stop for word in words) for lang, stop in STOPWORDS.items()}
    best = max(counts, key=lambda lang: counts[lang])
    if counts[best] < 3 or list(counts.values()).count(counts[best]) > 1:
        return ""
    return best


# --- helpers ---------------------------------------------------------------------------------


def _cited(ids: Sequence[str], context: DraftContext) -> tuple[list[Evidence], list[str]]:
    items = [context.evidence[label] for label in ids if label in context.evidence]
    return items, [label for label in ids if label not in context.evidence]


def _skill_names(context: DraftContext) -> list[str]:
    return [
        item.name
        for item in context.evidence.values()
        if item.kind in ("skill", "certification") and item.name.strip()
    ]


def _known_names(context: DraftContext) -> list[str]:
    return list(dict.fromkeys([*context.atoms, *_skill_names(context)]))


def _names(text: str, name: str) -> bool:
    """Whether `text` names `name` as whole words. Short names compare case-sensitively."""
    if len(fold(name).replace(" ", "")) <= _SHORT_NAME:
        return re.search(rf"(?<!\w){re.escape(name.strip())}(?!\w)", text) is not None
    return _has_term(fold(text), fold(name))


def _mentions(text: str, names: Sequence[str]) -> list[str]:
    """The names the text names, where a name met only inside a longer one it names does not
    count: "React Native" names React Native, not the candidate's React."""
    found = [name for name in names if _names(text, name)]
    return [
        name
        for name in found
        if not any(
            len(other) > len(name)
            and _same_name(name, other)
            and _count(text, name) <= _count(text, other)
            for other in found
        )
    ]


def _count(text: str, name: str) -> int:
    """How many times `text` names `name`, compared as `_names` compares."""
    if len(fold(name).replace(" ", "")) <= _SHORT_NAME:
        return len(re.findall(rf"(?<!\w){re.escape(name.strip())}(?!\w)", text))
    return len(re.findall(rf"(?<![a-z0-9]){re.escape(fold(name))}(?![a-z0-9])", fold(text)))


def _same_name(a: str, b: str) -> bool:
    """Equal, or one contains the other as whole words ("Kubernetes" and "Kubernetes or ECS")."""
    left, right = f" {fold(a)} ", f" {fold(b)} "
    return left.strip() != "" and (left in right or right in left)


def _has_term(folded: str, term: str) -> bool:
    """A folded term as whole words; a stem ending in "*" matches any ending."""
    if term.endswith("*"):
        return re.search(rf"(?<![a-z0-9]){re.escape(term[:-1])}[a-z0-9]*", folded) is not None
    return bool(term) and f" {term} " in f" {folded} "


def _invented_links(text: str, place: Place, links: set[str]) -> list[CheckFailure]:
    """A link nobody gave: a recruiter who clicks it finds nothing, or someone else's page."""
    written = (
        match.group(0).rstrip(LINK_END) for match in LINK.finditer(PLACEHOLDER.sub(" ", text))
    )
    invented = list(dict.fromkeys(link for link in written if not links_in(link) <= links))
    if not invented:
        return []
    return [
        CheckFailure(
            "invented_link",
            place,
            f"Gives {', '.join(invented)}, a link found nowhere in the CV, the evidence, the "
            "posting or what the user said. Copy a link whole from there, or leave a "
            "placeholder such as [To fill in: link to the project] for the user.",
        )
    ]


def _has_any(folded: str, terms: Sequence[str]) -> bool:
    return any(_has_term(folded, term) for term in terms)


def _unknown_names(text: str, vocabulary: str) -> list[str]:
    """Capitalized words, other than the first of a clause, found nowhere in the CV, the
    evidence or the posting: an invented employer, product or technology."""
    unknown: list[str] = []
    starts_clause = True
    for raw in text.split():
        token = raw.strip(_TOKEN_EDGES)
        for suffix in ("'s", "’s"):
            token = token.removesuffix(suffix)
        if token and not starts_clause and token != "I" and not token.startswith(("I'", "I’")):
            for part in re.split(r"[-/]", token):
                key = _alnum(part)
                if part[:1].isupper() and key and key not in vocabulary:
                    unknown.append(part)
        starts_clause = raw.endswith(_END_OF_CLAUSE)
    return list(dict.fromkeys(unknown))


def _numbers_of(items: Sequence[Evidence]) -> set[str]:
    """Every number in the items' words, and the years their periods start and end in."""
    numbers = _numbers_in(" ".join(f"{item.name} {item.quote}" for item in items))
    for item in items:
        for period in item.periods or []:
            numbers |= {str(day)[:4] for day in period if day}
    return numbers


def _numbers_in(text: str) -> set[str]:
    return {_number_key(number) for number in _ANY_NUMBER.findall(_deaccent(text))}


def _number_key(number: str) -> str:
    """ "10.000", "10,000" and "10000" are one number."""
    return re.sub(r"[.,]", "", number)


def _deaccent(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def _alnum(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", fold(text))
