from typing import Literal

from src.app.matching.common_gaps import common_gaps
from src.models.matching import Gap


def _gap(
    *missing: str, required: Literal["required", "nice_to_have", "unspecified"] = "required"
) -> Gap:
    return Gap(text="t", required=required, level="missing", reason="no_evidence",
               missing=list(missing))  # fmt: skip


def _listed(
    *parts: str,
    qualifier: str = "solid",
    required: Literal["required", "nice_to_have", "unspecified"] = "unspecified",
) -> Gap:
    return Gap(text="t", required=required, level="partial", reason="some_parts_short",
               qualifier=qualifier, listed_only=list(parts))  # fmt: skip


def test_a_part_asked_in_several_jobs_becomes_one_question_with_its_count():
    jobs = [[_gap("Kubernetes")], [_gap("kubernetes", "Terraform")], [_gap("Kubernetes")], []]

    [gap] = common_gaps(jobs)

    assert (gap.item, gap.asked_in) == ("Kubernetes", 3)  # the most common spelling
    assert gap.question.startswith("Kubernetes: 3 of the 4 jobs you may apply to ask for it")


def test_a_part_counts_once_per_job_and_a_single_job_asks_nothing():
    jobs = [[_gap("Docker"), _gap("Docker")], [_gap("Go")]]

    assert common_gaps(jobs) == []


def test_spellings_that_are_the_same_atom_are_one_question():
    [gap] = common_gaps([[_gap("Node.js")], [_gap("NodeJS")]])

    assert gap.asked_in == 2


def test_alternatives_add_to_the_questions_of_jobs_asking_for_one_of_them():
    """Two jobs accept React or Vue (stored as both parts), two ask for React alone."""
    jobs = [[_gap("React", "Vue")], [_gap("React", "Vue")], [_gap("React")], [_gap("React")]]

    assert [(gap.item, gap.asked_in) for gap in common_gaps(jobs)] == [("React", 4), ("Vue", 2)]


def test_nice_to_have_parts_ask_nothing_but_unspecified_ones_do():
    """Half the postings mark nothing as required (measured on 2026-12-03), so `unspecified`
    must count; a nice-to-have question would ask for more than the postings do."""
    jobs = [
        [_gap("GraphQL", required="nice_to_have"), _gap("AWS", required="unspecified")],
        [_gap("GraphQL", required="nice_to_have"), _gap("AWS")],
    ]

    assert [gap.item for gap in common_gaps(jobs)] == ["AWS"]


def test_at_most_five_questions_the_most_common_first():
    parts = ["A", "B", "C", "D", "E", "F"]
    jobs = [[_gap(*parts)], [_gap(*parts)], [_gap("F")]]

    gaps = common_gaps(jobs)

    assert [gap.item for gap in gaps] == ["F", "A", "B", "C", "D"]


def test_a_part_the_cv_only_lists_asks_where_it_was_used_with_the_level_most_jobs_ask():
    jobs = [
        [_listed("HTML", "CSS")],
        [_listed("HTML", qualifier="strong")],
        [_listed("html", "CSS")],
        [_listed("HTML", required="nice_to_have")],  # asks nothing, as for missing parts
    ]

    [html, css] = common_gaps(jobs)

    assert (html.item, html.kind, html.asked_in) == ("HTML", "listed_only", 3)
    assert html.question.startswith(
        'HTML: 3 of the 4 jobs you may apply to ask for a "solid" level of it, and your CV only '
        "lists it"
    )
    assert html.question.endswith(
        "Where did you use it (a job, a project, a course), and how much?"
    )
    assert (css.item, css.asked_in) == ("CSS", 2)


def test_missing_and_listed_parts_share_the_five_questions_the_most_common_first():
    jobs = [[_gap("A", "B", "C"), _listed("D", "E", "F")] for _ in range(2)]
    jobs.append([_listed("F")])

    gaps = common_gaps(jobs)

    assert [(gap.item, gap.kind) for gap in gaps] == [
        ("F", "listed_only"),
        ("A", "missing"),
        ("B", "missing"),
        ("C", "missing"),
        ("D", "listed_only"),
    ]


def test_with_many_open_jobs_a_part_must_be_asked_by_a_fifth_of_them():
    """117 open jobs: 24 is the least (20 % rounded up); 23 jobs wanting a part are not enough."""
    jobs = [[_gap("Python")] if n < 24 else [_gap("Node.js")] if n < 47 else [] for n in range(117)]

    assert [(gap.item, gap.asked_in) for gap in common_gaps(jobs)] == [("Python", 24)]


def test_a_part_an_earlier_search_asked_is_not_asked_again_and_frees_its_place():
    jobs = [[_gap("Spring Boot", "AWS"), _listed("Git")] for _ in range(3)]

    gaps = common_gaps(jobs, asked_before={"springboot", "git"})

    assert [gap.item for gap in gaps] == ["AWS"]
