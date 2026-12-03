from typing import Literal

from src.app.matching.common_gaps import common_gaps
from src.models.matching import Gap


def _gap(
    *missing: str, required: Literal["required", "nice_to_have", "unspecified"] = "required"
) -> Gap:
    return Gap(text="t", required=required, level="missing", reason="no_evidence",
               missing=list(missing))  # fmt: skip


def test_a_part_missing_in_several_jobs_becomes_one_question_with_its_count():
    jobs = [[_gap("Kubernetes")], [_gap("kubernetes", "Terraform")], [_gap("Kubernetes")], []]

    [gap] = common_gaps(jobs)

    assert (gap.item, gap.missing_in) == ("Kubernetes", 3)  # the most common spelling
    assert gap.question.startswith("Kubernetes: 3 of the 4 jobs you may apply to ask for it")


def test_a_part_counts_once_per_job_and_a_single_job_asks_nothing():
    jobs = [[_gap("Docker"), _gap("Docker")], [_gap("Go")]]

    assert common_gaps(jobs) == []


def test_spellings_that_are_the_same_atom_are_one_question():
    [gap] = common_gaps([[_gap("Node.js")], [_gap("NodeJS")]])

    assert gap.missing_in == 2


def test_alternatives_add_to_the_questions_of_jobs_asking_for_one_of_them():
    """Two jobs accept React or Vue (stored as both parts), two ask for React alone."""
    jobs = [[_gap("React", "Vue")], [_gap("React", "Vue")], [_gap("React")], [_gap("React")]]

    assert [(gap.item, gap.missing_in) for gap in common_gaps(jobs)] == [("React", 4), ("Vue", 2)]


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
