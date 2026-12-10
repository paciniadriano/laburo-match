"""A job is left out for the user's avoided stack only when a requirement it does not call nice
to have asks for that technology with no alternative."""

from typing import Literal

from src.app.matching.avoided import avoided_parts
from src.models.job_facts import Requirement
from src.models.requirement_split import AtomGroup
from tests.factories import make_requirement

Necessity = Literal["required", "nice_to_have", "unspecified"]
Combinator = Literal["all", "any"]


def _job(
    *splits: tuple[Combinator, list[str], Necessity],
) -> tuple[list[Requirement], dict[str, AtomGroup]]:
    """(combinator, atoms, necessity) per requirement, in the posting's order."""
    requirements = [
        make_requirement(text=" ".join(atoms), required=need) for _, atoms, need in splits
    ]
    groups = {
        f"r{index}": AtomGroup(key=f"r{index}", combinator=combinator, atoms=atoms)
        for index, (combinator, atoms, _) in enumerate(splits)
    }
    return requirements, groups


def test_a_required_part_with_no_alternative_leaves_the_job_out():
    requirements, groups = _job(("all", ["Java", "Spring Boot"], "required"))

    assert avoided_parts(requirements, groups, ("Java",)) == ["Java"]


def test_a_requirement_the_posting_does_not_mark_counts_too():
    """Many postings mark nothing as required, so a clear Java job would otherwise get through."""
    requirements, groups = _job(("all", ["Java 21"], "unspecified"))

    assert avoided_parts(requirements, groups, ("Java",)) == ["Java"]


def test_a_nice_to_have_part_keeps_the_job():
    requirements, groups = _job(("all", ["Java"], "nice_to_have"))

    assert avoided_parts(requirements, groups, ("Java",)) == []


def test_an_alternative_the_user_does_not_avoid_keeps_the_job():
    requirements, groups = _job(("any", ["Java", "Kotlin", "TypeScript"], "required"))

    assert avoided_parts(requirements, groups, ("Java",)) == []


def test_alternatives_that_are_all_avoided_leave_the_job_out():
    requirements, groups = _job(("any", ["Java", "Kotlin"], "required"))

    assert avoided_parts(requirements, groups, ("Kotlin", "Java")) == ["Kotlin", "Java"]


def test_whole_words_only_so_javascript_is_not_java():
    requirements, groups = _job(("all", ["JavaScript", "TypeScript"], "required"))

    assert avoided_parts(requirements, groups, ("Java",)) == []


def test_requirements_never_split_and_an_empty_stack_leave_out_nothing():
    requirements, _ = _job(("all", ["Java"], "required"))

    assert avoided_parts(requirements, {}, ("Java",)) == []  # languages, studies, soft skills
    assert avoided_parts(*_job(("all", ["Java"], "required")), ()) == []


def test_a_requirement_that_mixes_all_and_any_keeps_the_job_when_the_part_is_a_choice():
    """The split has one combinator per requirement: this real one was read as all six."""
    text = (
        "Strong proficiency in Python and JavaScript/TypeScript; "
        "working knowledge of Java, C#, or Go"
    )
    atoms = ["Python", "JavaScript", "TypeScript", "Java", "C#", "Go"]
    requirements = [make_requirement(text=text)]
    groups = {"r0": AtomGroup(key="r0", combinator="all", atoms=atoms)}

    assert avoided_parts(requirements, groups, ("Java",)) == []
    assert avoided_parts(requirements, groups, ("Python",)) == ["Python"]  # asked with no choice


def test_a_choice_written_in_the_posting_language_counts_too():
    requirement = make_requirement(
        text="Java and Spring Boot", quote="Java o Kotlin con Spring Boot"
    )
    groups = {"r0": AtomGroup(key="r0", combinator="all", atoms=["Java", "Spring Boot"])}

    assert avoided_parts([requirement], groups, ("Java",)) == []


def test_a_choice_between_avoided_technologies_only_leaves_the_job_out():
    requirement = make_requirement(text="Java or Kotlin on the JVM")
    groups = {"r0": AtomGroup(key="r0", combinator="any", atoms=["Java", "Kotlin"])}

    assert avoided_parts([requirement], groups, ("Java", "Kotlin")) == ["Java", "Kotlin"]
    assert avoided_parts([requirement], groups, ("Java",)) == []


def test_a_technology_in_the_title_leaves_the_job_out_whatever_the_requirements_say():
    """The title says the job is about it, even when the text only says "Java preferred"."""
    requirements, groups = _job(("any", ["software development", "Java"], "required"))

    assert avoided_parts(requirements, groups, ("Java",), "Software Developer (Java) |") == ["Java"]
    assert avoided_parts([], {}, ("Java",), "Mid-Senior Full-Stack (Java /Python + React)") == [
        "Java"
    ]  # a slash is no choice: "Java/Spring" means both


def test_a_title_that_offers_a_choice_or_names_another_language_keeps_the_job():
    assert avoided_parts([], {}, ("Java",), "Java or Kotlin Developer") == []
    assert avoided_parts([], {}, ("Java",), "Senior JavaScript Full-Stack Developer") == []
