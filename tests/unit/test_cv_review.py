"""The general CV review and its per-job view: language levels the CV does not write first; what
the user told, by name with a count of the open jobs asking for it (at least two), grouped by
the CV's place where they used it, never what the CV already shows there; a listed-only skill
only above the common gaps' threshold; at most MAX_CV_REVIEW_ITEMS. For one job, the posting's
names for parts the CV shows but never writes, never a variant of a name the profile holds."""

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


def test_what_the_user_told_comes_by_place_by_name_with_how_many_jobs_ask_for_it():
    review = cv_review(
        [JOB, SPRING, PYTHON, CI, BASIC, FROM_CV],
        CV,
        [[], [], [], []],
        [
            _keys("Spring Boot", "Go", "CI/CD", "Python"),
            _keys("Spring Boot", "Python", "CI/CD"),
            _keys("Spring Boot", "React"),
            _keys("Go"),
        ],
    )

    assert [(r.kind, r.item, r.asked_in, r.open_jobs) for r in review] == [
        ("told", NIMBUS, 3, 4),  # one edit of the Nimbus job
        ("told", "", 2, 4),  # nothing in the CV shows where
    ]  # a basic one and one from the CV are not suggestions
    nimbus = review[0].told
    assert [(t.name, t.told, t.asked_in, t.named_in_cv) for t in nimbus] == [
        ("Spring Boot", "I used it at Nimbus for the billing service", 3, False),
        ("Python", "Scripts for our data imports at Nimbus", 2, True),  # named, not where used
    ]
    assert review[0].advice == (
        f'In "{NIMBUS}", write what you told me you did there. The most asked first, with how '
        "many of your 4 open jobs ask for each: Spring Boot (3), Python (2; your CV names it, "
        "not where you used it)."
    )  # their words stay in `told`, for writing the line
    assert review[1].advice.startswith("Nothing in your CV shows where you used these; ")


def test_a_told_item_fewer_than_two_open_jobs_ask_for_is_not_suggested():
    review = cv_review([JOB, SPRING, PYTHON], CV, [[], []], [_keys("Spring Boot"), _keys("Python")])

    assert review == []


def test_what_the_cv_already_shows_where_the_user_used_it_is_not_suggested():
    """React read from the CV under the Nimbus job, then told "at Nimbus": nothing to write.
    Told with no place, it is shown wherever the CV shows it. A CV skill only listed, or shown
    at another job, leaves the suggestion: so a new CV that writes it clears it."""
    shown = _told("React", "React at Nimbus", source="cv", based_on=["E1"])
    listed = _told("Python", "Python", source="cv", strength="mention")
    other_job = _told("Acme", "Acme", label="E2", kind="experience", source="cv")
    told = [
        _told("ReactJS", "I built the checkout in React at Nimbus", based_on=["E1"]),
        _told("Python", "Scripts at Nimbus", based_on=["E1"]),
        _told("Docker", "Docker at Acme", based_on=["E2"]),
    ]
    shown_docker = _told("Docker", "Docker at Nimbus", source="cv", based_on=["E1"])
    keys = [_keys("React", "Python", "Docker")] * 2

    review = cv_review([JOB, other_job, shown, listed, shown_docker, *told], CV, [[], []], keys)

    assert [[t.name for t in r.told] for r in review] == [["Python"], ["Docker"]]
    assert cv_review([JOB, shown, _told("React", "on my own")], CV, [[], []], keys) == []


def test_a_place_the_user_told_about_that_the_cv_lacks_is_named_as_one_to_add():
    project = _told("Checkout demo", "A checkout demo", label="E5", kind="project")
    other = _told("Job board", "A job board", label="E6", kind="project")
    told = [
        _told("Stripe", "Payments in the checkout demo", based_on=["E5"]),
        _told("Docker", "on my own"),
    ]

    review = cv_review([project, other, *told], CV, [[], []], [_keys("Stripe", "Docker")] * 2)

    advice = [r.advice for r in review]
    assert advice[0].startswith(
        'Your CV does not have "Checkout demo", which you told me about: add it, with what you '
        "used there. "
    )
    assert advice[1].startswith(
        "Nothing in your CV shows where you used these; a projects or courses section can hold "
        "them (you told me about Checkout demo and Job board, which your CV does not have). "
    )


def test_language_levels_the_user_confirmed_and_the_cv_does_not_write_come_first():
    english = _told("English", "English", kind="language", cefr="B2", level_source="user_confirmed")
    spanish = _told("Spanish", "", kind="language", cefr="C2", level_source="user_confirmed")
    written = _told("Portuguese", "", kind="language", cefr="A2", level_source="user_confirmed")
    read = _told("Italian", "", kind="language", cefr="B1", level_source="self_assessed")
    cv = CV + "\nPortuguese A2"

    review = cv_review(
        [english, spanish, written, read, JOB, SPRING], cv, [[], []], [_keys("Spring Boot")] * 2
    )

    assert [(r.kind, r.item) for r in review] == [
        ("language", "English B2, Spanish C2"),
        ("told", NIMBUS),
    ]
    assert review[0].advice == (
        "Your CV does not write these language levels you confirmed: English B2 and Spanish C2. "
        "Write each next to its language (CEFR): recruiters filter by it."
    )


def test_a_told_item_no_open_job_asks_for_is_not_suggested():
    assert cv_review([SPRING], CV, [[]], [_keys("React")]) == []


def test_a_listed_only_skill_appears_only_when_enough_jobs_ask_a_level_of_it():
    # 10 jobs: the threshold is max(2, 20 % of 10) = 2.
    gaps = [[_listed("HTML")], [_listed("HTML")], [_listed("CSS")]] + [[]] * 7
    keys = [set()] * 10

    review = cv_review([], CV, gaps, keys)

    assert [(r.kind, r.item, r.asked_in) for r in review] == [("listed_only", "HTML", 2)]
    assert 'ask for a "solid" level of it' in review[0].advice


def test_told_rows_come_before_listed_ones_and_the_list_is_capped():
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
    """A draft's CV additions share the rule: what the CV already shows there is not one."""
    shown = _told("Kubernetes", "Kubernetes", source="cv", based_on=["E1"])
    kubernetes = _told("Kubernetes", "Deployed on it at Nimbus", based_on=["E1"])
    evidence = [JOB, SPRING, PYTHON, BASIC, shown, kubernetes]

    additions = told_additions(_keys("Python", "Kubernetes"), evidence, CV)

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


def test_a_native_language_line_is_never_advised_to_write_c2():
    """ "Español: Nativo" says more than "C2"; a level read from other words is still advised."""
    spanish = _told(
        "Spanish",
        "Español: Nativo",
        label="E3",
        kind="language",
        cefr="C2",
        level_source="user_confirmed",
        source="cv",
    )
    english = _told(
        "English",
        "Inglés: avanzado",
        label="E4",
        kind="language",
        cefr="C1",
        level_source="user_confirmed",
        source="cv",
    )
    diff = make_diff(
        language_levels=[
            {"label": "E3", "language": "es", "name": "Spanish", "cefr": "C2"},
            {"label": "E4", "language": "en", "name": "English", "cefr": "C1"},
        ]
    )

    updates = cv_updates(diff, [spanish, english], "Español: Nativo\nInglés: avanzado")
    review = cv_review([spanish, english, JOB, SPRING], CV, [[], []], [_keys("Spring Boot")] * 2)

    assert [line.split(":")[0] for line in updates] == ["English"]
    assert review[0].item == "English C1"


def test_a_level_confirmed_in_conversation_is_not_advised_once_a_new_cv_writes_it():
    """The native Spanish confirmed before the CV has no CV words of its own: the new CV's
    "Spanish: Native" line writes it, so writing "C2" is never advised."""
    confirmed = _told(
        "Spanish", "", kind="language", language="es", cefr="C2", level_source="user_confirmed"
    )
    cv_line = _told(
        "Spanish",
        "Spanish: Native",
        kind="language",
        language="es",
        cefr="C2",
        level_source="self_assessed",
        source="cv",
    )

    assert cv_review([confirmed, cv_line], CV, [[]], [set()]) == []
    assert [r.item for r in cv_review([confirmed], CV, [[]], [set()])] == ["Spanish C2"]
