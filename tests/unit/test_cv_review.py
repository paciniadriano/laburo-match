"""The general CV review and its per-job view: what the user told comes with their own words and
a count of the open jobs asking for it; a term the postings write for something the user meets
and the CV never writes, and a listed-only skill, only above the common gaps' threshold; told
items first, at most MAX_CV_REVIEW_ITEMS."""

from typing import Any

from src.app.matching.split import atom_key
from src.app.profile.cv_review import AskedPart, cv_review, told_additions, unnamed_terms
from src.config.constants import MAX_CV_REVIEW_ITEMS
from src.db.models import Evidence
from src.models.matching import Gap

CV = "Senior Frontend Engineer at Nimbus\nSkills: React, Python, HTML"


def _told(name: str, words: str, **columns: Any) -> Evidence:
    fields: dict[str, Any] = {"kind": "skill", "strength": "detailed", "source": "user"}
    return Evidence(name=name, quote=words, active=True, **(fields | columns))


SPRING = _told("Spring Boot", "I used it at Nimbus for the billing service")
PYTHON = _told("Python", "Scripts for our data imports at Nimbus")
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


def test_what_the_user_told_comes_with_their_words_and_how_many_jobs_ask_for_it():
    review = cv_review(
        [SPRING, PYTHON, BASIC, FROM_CV],
        CV,
        [[], [], []],
        [_keys("Spring Boot", "Go"), _keys("Spring Boot", "Python"), _keys("React")],
    )

    assert [(r.kind, r.item, r.asked_in, r.open_jobs) for r in review] == [
        ("told_missing", "Spring Boot", 2, 3),  # the CV never names it
        ("told_listed", "Python", 1, 3),  # the CV names it, not where it was used
    ]  # a basic one and one from the CV are not suggestions
    assert review[0].told == "I used it at Nimbus for the billing service"
    assert review[0].advice.startswith('Spring Boot: your CV does not mention it; you told me "')
    assert "2 of your 3 open jobs ask for it" in review[0].advice


def test_a_told_item_no_open_job_asks_for_is_not_suggested():
    assert cv_review([SPRING], CV, [[]], [_keys("React")]) == []


def test_a_listed_only_skill_appears_only_when_enough_jobs_ask_a_level_of_it():
    # 40 jobs: the threshold is max(2, 5 % of 40) = 2.
    gaps = [[_listed("HTML")], [_listed("HTML")], [_listed("CSS")]] + [[]] * 37
    keys = [set()] * 40

    review = cv_review([], CV, gaps, keys)

    assert [(r.kind, r.item, r.asked_in) for r in review] == [("listed_only", "HTML", 2)]
    assert 'ask for a "solid" level of it' in review[0].advice


def test_told_items_come_first_and_the_list_is_capped():
    told = [_told(f"Tool{n}", f"used Tool{n} at Nimbus") for n in range(4)]
    gaps = [[_listed("HTML"), _listed("CSS")], [_listed("HTML"), _listed("CSS")]]
    keys = [_keys(*(f"Tool{n}" for n in range(4)))] * 2

    review = cv_review(told, CV, gaps, keys)

    assert len(review) == MAX_CV_REVIEW_ITEMS
    assert [r.kind for r in review] == ["told_missing"] * 4 + ["listed_only"]


def test_before_any_search_there_is_nothing_to_review():
    assert cv_review([SPRING], CV, [], []) == []


def test_one_jobs_additions_are_what_the_user_told_that_it_asks_for():
    additions = told_additions(_keys("Python", "Kubernetes"), [SPRING, PYTHON, BASIC], CV)

    assert [(a.name, a.named_in_cv) for a in additions] == [("Python", True)]


POSTING = "We use TypeScript, JavaScript and Node.js. Nice to have: GraphQL. React or Vue."
WRITES_TS = "Built a component library in TypeScript at Nimbus."


def _part(*atoms: str, all_needed: bool = True, unmet: tuple[str, ...] = (), required="required"):
    return AskedPart(atoms, all_needed, _keys(*unmet), required)


def test_a_term_the_posting_writes_for_what_the_user_meets_is_suggested_when_the_cv_lacks_it():
    parts = [
        _part("TypeScript"),  # the CV writes it
        _part("GraphQL", required="nice_to_have"),
        _part("NodeJS"),  # the posting writes "Node.js": one term
        _part("JavaScript"),
    ]

    assert unnamed_terms(parts, POSTING, WRITES_TS) == ["NodeJS", "JavaScript", "GraphQL"]


def test_no_term_is_suggested_for_what_the_user_lacks_or_may_not_have_used():
    parts = [
        _part("JavaScript", unmet=("JavaScript",)),  # missing, or only listed
        _part("React", "Vue", all_needed=False),  # met through one of them, unknown which
        _part("Kubernetes"),  # the posting never writes it
        _part("Java"),  # "Java" is not in "JavaScript"
    ]

    assert unnamed_terms(parts, POSTING, WRITES_TS) == []


def test_a_term_enough_open_jobs_write_comes_after_told_items():
    # 40 jobs: the threshold is max(2, 5 % of 40) = 2.
    unnamed = [["JavaScript"], ["javascript", "GraphQL"], ["GraphQL"], ["Spring Boot"]] + [[]] * 36
    gaps = [[_listed("HTML")], [_listed("HTML")]] + [[]] * 38
    keys = [_keys("Spring Boot")] * 2 + [set()] * 38

    review = cv_review([SPRING], CV, gaps, keys, unnamed)

    assert [(r.kind, r.item, r.asked_in) for r in review] == [
        ("told_missing", "Spring Boot", 2),  # told: never a term as well
        ("unnamed", "JavaScript", 2),
        ("unnamed", "GraphQL", 2),
        ("listed_only", "HTML", 2),
    ]
    assert 'your CV never writes "JavaScript"' in review[1].advice
