"""The general CV review and its per-job view: what the user told comes with their own words and
a count of the open jobs asking for it, grouped by the CV's place where they used it; a
listed-only skill only above the common gaps' threshold; told rows first, at most
MAX_CV_REVIEW_ITEMS. For one job, the posting's names for parts the CV shows but never writes,
never a variant of a name the profile holds."""

from typing import Any

from src.app.matching.split import atom_key
from src.app.profile.cv_review import (
    ShownPart,
    cv_review,
    cv_updates,
    told_additions,
    unwritten_terms,
)
from src.config.constants import MAX_CV_REVIEW_ITEMS
from src.db.models import Evidence
from src.models.matching import Gap
from tests.factories import make_diff

CV = "Senior Frontend Engineer at Nimbus\nSkills: React, Python, HTML"
NIMBUS = "Senior Frontend Engineer at Nimbus"


def _told(name: str, words: str, **columns: Any) -> Evidence:
    fields: dict[str, Any] = {"kind": "skill", "strength": "detailed", "source": "user"}
    return Evidence(name=name, quote=words, active=True, **(fields | columns))


JOB = _told(NIMBUS, NIMBUS, label="E1", kind="experience", source="cv")
SPRING = _told("Spring Boot", "I used it at Nimbus for the billing service", based_on=["E1"])
PYTHON = _told("Python", "Scripts for our data imports at Nimbus", based_on=["E1"])
CI = _told("CI/CD", "on my own, for a side project")
BASIC = _told("Go", "a little, in a course", strength="weak")
FROM_CV = _told("React", "React", source="cv")


def _keys(*atoms: str) -> set[str]:
    return {atom_key(atom) for atom in atoms}


def _listed(part: str, qualifier: str = "solid") -> Gap:
    return Gap(
        text=f"{qualifier} {part}",
        required="required",
        level="partial",
        reason="listed_without_level",
        qualifier=qualifier,
        listed_only=[part],
    )


def test_what_the_user_told_comes_by_place_with_their_words_and_how_many_jobs_ask_for_it():
    review = cv_review(
        [JOB, SPRING, PYTHON, CI, BASIC, FROM_CV],
        CV,
        [[], [], []],
        [_keys("Spring Boot", "Go", "CI/CD"), _keys("Spring Boot", "Python"), _keys("React")],
    )

    assert [(r.kind, r.item, r.asked_in, r.open_jobs) for r in review] == [
        ("told", NIMBUS, 2, 3),  # one edit of the Nimbus job
        ("told", "", 1, 3),  # nothing in the CV shows where
    ]  # a basic one and one from the CV are not suggestions
    nimbus = review[0].told
    assert [(t.name, t.asked_in, t.named_in_cv) for t in nimbus] == [
        ("Spring Boot", 2, False),
        ("Python", 1, True),  # the CV names it, not where it was used
    ]
    assert review[0].advice.startswith(f'In "{NIMBUS}", write what you told me you did there: ')
    assert '(2 of your 3 open jobs ask for it; you told me "I used it at Nimbus' in review[0].advice
    assert review[1].advice.startswith("Nothing in your CV shows where you used these")


def test_a_told_item_no_open_job_asks_for_is_not_suggested():
    assert cv_review([SPRING], CV, [[]], [_keys("React")]) == []


def test_a_listed_only_skill_appears_only_when_enough_jobs_ask_a_level_of_it():
    # 40 jobs: the threshold is max(2, 5 % of 40) = 2.
    gaps = [[_listed("HTML")], [_listed("HTML")], [_listed("CSS")]] + [[]] * 37
    keys = [set()] * 40

    review = cv_review([], CV, gaps, keys)

    assert [(r.kind, r.item, r.asked_in) for r in review] == [("listed_only", "HTML", 2)]
    assert 'ask for a "solid" level of it' in review[0].advice


def test_told_rows_come_first_and_the_list_is_capped():
    jobs = [
        _told(f"Job{n}", f"Job{n}", label=f"J{n}", kind="experience", source="cv") for n in range(4)
    ]
    told = [_told(f"Tool{n}", f"used Tool{n}", based_on=[f"J{n}"]) for n in range(4)]
    gaps = [[_listed("HTML"), _listed("CSS")], [_listed("HTML"), _listed("CSS")]]
    keys = [_keys(*(f"Tool{n}" for n in range(4)))] * 2

    review = cv_review([*jobs, *told], CV, gaps, keys)

    assert len(review) == MAX_CV_REVIEW_ITEMS
    assert [r.kind for r in review] == ["told"] * 4 + ["listed_only"]


def test_before_any_search_there_is_nothing_to_review():
    assert cv_review([SPRING], CV, [], []) == []


def test_one_jobs_additions_are_what_the_user_told_that_it_asks_for():
    additions = told_additions(_keys("Python", "Kubernetes"), [JOB, SPRING, PYTHON, BASIC], CV)

    assert [(a.name, a.named_in_cv, a.place) for a in additions] == [("Python", True, NIMBUS)]


def test_told_twice_the_one_tied_to_a_place_of_the_cv_wins():
    loose = _told("Python", "I learned it in courses")

    [addition] = told_additions(_keys("Python"), [JOB, loose, PYTHON], CV)

    assert (addition.words, addition.place) == ("Scripts for our data imports at Nimbus", NIMBUS)


POSTING = "We use TypeScript, JavaScript, Node.js and Java. Nice to have: GraphQL. Code reviews."
WRITES_TS = "Built a component library in TypeScript at Nimbus."


def _shown(term: str, required: str = "required") -> ShownPart:
    return ShownPart(term, ["Front-End Developer at Nimbus"], required)


def test_a_name_the_cv_shows_and_never_writes_is_a_word_to_add_the_most_needed_first():
    parts = [
        _shown("TypeScript"),  # the CV writes it
        _shown("GraphQL", "nice_to_have"),
        _shown("NodeJS"),  # the posting writes "Node.js": one term
        _shown("JavaScript"),
        _shown("JavaScript", "nice_to_have"),  # asked twice: its most needed form counts
    ]

    terms = unwritten_terms(parts, POSTING, WRITES_TS)

    assert [(t.term, t.required) for t in terms] == [
        ("NodeJS", "required"),
        ("JavaScript", "required"),
        ("GraphQL", "nice_to_have"),
    ]
    assert terms[0].shown_by == ["Front-End Developer at Nimbus"]


def test_an_activity_a_name_the_posting_never_writes_and_a_shorter_name_are_not_words_to_add():
    parts = [
        _shown("code reviews"),  # an activity: every job shows it
        _shown("Kubernetes"),  # the posting never writes it
        _shown("Jav"),  # "Jav" is not in "Java" nor in "JavaScript"
    ]

    assert unwritten_terms(parts, POSTING, WRITES_TS) == []


def test_a_variant_of_a_name_the_profile_holds_is_no_word_to_add():
    """Read on real data: the posting writes another spelling, a version or a wider phrase of
    what the profile already names; a version would even claim what nothing shows. A broader
    name the CV only implies ("SQL" next to MySQL, "JavaScript" next to Java) stays."""
    posting = (
        "React.js, ReactJS, CSS3, .NET 6+, ASP.NET Core, Python production experience, "
        "JavaScript programming, SQL, JavaScript, TypeScript"
    )
    variants = [
        "React.js",
        "ReactJS",
        "CSS3",
        ".NET 6+",
        "ASP.NET Core",
        "Python production experience",
    ]
    known = ["React", "CSS", ".NET", "ASP .NET", "Python", "Javascript", "MySQL", "Java", "Angular"]
    parts = [_shown(term) for term in [*variants, "JavaScript programming", "SQL", "TypeScript"]]

    terms = unwritten_terms(parts, posting, "React, CSS, MySQL, Java, Angular", known)

    assert [t.term for t in terms] == ["SQL", "TypeScript"]


def test_the_cv_should_say_what_the_user_corrected():
    study = _told("Systems Engineering", "Systems Engineering", label="E2", kind="education")
    diff = make_diff(
        jobs_ended=[{"label": "E1", "last_month": "2026-09"}],
        education_status=[{"label": "E2", "status": "completed"}],
        language_levels=[
            {"label": "E3", "language": "en", "name": "English", "cefr": "B2"},
            {"label": "E4", "language": "pt", "name": "Portuguese", "cefr": "A2"},
        ],
    )

    lines = cv_updates(diff, [JOB, study], "English (A2 certificate pending)\nPortuguese A2")

    assert lines == [
        f'"{NIMBUS}": you told me it ended in 2026-09. If your CV still says it is ongoing, '
        "write the end date.",
        '"Systems Engineering": you told me you completed it. If your CV does not say so, '
        "update it.",
        "English: you confirmed B2. If your CV does not say it, write the level next to it "
        "(B2, CEFR): recruiters filter by it.",
    ]  # the CV already writes Portuguese's level
