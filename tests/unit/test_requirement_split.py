from src.app.matching.split import (
    atom_key,
    requirements_to_split,
    split_input,
    verify_split,
)
from src.models.requirement_split import AtomGroup, RequirementSplit
from tests.factories import make_facts, make_requirement

REACT_OR_VUE = make_requirement(text="React or Vue")
YEARS = make_requirement(text="frontend development", type="experience", min_years=3)
ENGLISH = make_requirement(text="English", type="language", cefr="B2", language="en")
TEAMWORK = make_requirement(text="Teamwork", type="soft")
AWS_CERT = make_requirement(text="AWS Solutions Architect certification", type="credential")


def test_only_skills_experience_and_credentials_are_split_keyed_by_position():
    facts = make_facts(requirements=[REACT_OR_VUE, ENGLISH, YEARS, TEAMWORK, AWS_CERT])

    to_split = requirements_to_split(facts.requirements)

    # Languages and education are compared in code; soft skills and conditions are not linked.
    assert list(to_split) == ["r0", "r2", "r4"]
    assert to_split["r2"] is YEARS


def test_the_model_reads_keys_and_english_texts_without_years():
    text = split_input({"r0": REACT_OR_VUE, "r2": YEARS})

    assert text == "key: r0\ntext: React or Vue\n---\nkey: r2\ntext: frontend development"


def test_a_good_answer_is_kept_as_given():
    asked = {"r0": REACT_OR_VUE}
    answer = RequirementSplit(
        groups=[AtomGroup(key="r0", combinator="any", atoms=["React", "Vue"])]
    )

    verified = verify_split(asked, answer)

    assert verified.groups == {"r0": AtomGroup(key="r0", combinator="any", atoms=["React", "Vue"])}
    assert (verified.unknown_keys, verified.filled_in) == (0, 0)


def test_a_group_for_a_key_never_asked_is_dropped():
    answer = RequirementSplit(
        groups=[
            AtomGroup(key="r0", combinator="any", atoms=["React", "Vue"]),
            AtomGroup(key="r9", combinator="all", atoms=["Kubernetes"]),
        ]
    )

    verified = verify_split({"r0": REACT_OR_VUE}, answer)

    assert list(verified.groups) == ["r0"]
    assert verified.unknown_keys == 1


def test_a_requirement_the_model_skipped_becomes_one_atom_of_its_own_text():
    # Dropping it would make the job look easier to meet than it is.
    answer = RequirementSplit(groups=[AtomGroup(key="r0", combinator="any", atoms=[" ", ""])])

    verified = verify_split({"r0": REACT_OR_VUE, "r2": YEARS}, answer)

    assert verified.groups["r0"].atoms == ["React or Vue"]
    assert verified.groups["r2"] == AtomGroup(
        key="r2", combinator="all", atoms=["frontend development"]
    )
    assert verified.filled_in == 2


def test_repeated_atoms_and_spacing_are_cleaned_and_a_repeated_key_keeps_its_first_answer():
    answer = RequirementSplit(
        groups=[
            AtomGroup(key="r0", combinator="any", atoms=["React ", "react", "Vue  3"]),
            AtomGroup(key="r0", combinator="all", atoms=["Angular"]),
        ]
    )

    verified = verify_split({"r0": REACT_OR_VUE}, answer)

    assert verified.groups["r0"] == AtomGroup(key="r0", combinator="any", atoms=["React", "Vue 3"])


def test_atoms_compare_ignoring_case_spacing_hyphens_and_dots():
    assert atom_key("TypeScript") == atom_key("typescript") == atom_key(" Type Script ")
    assert atom_key("Node.js") == atom_key("NodeJS") == atom_key("node-js")
    assert atom_key("CI/CD") != atom_key("CICD")  # a slash is not just spelling


def test_symbols_that_name_a_different_language_are_kept():
    assert len({atom_key("C#"), atom_key("C++"), atom_key("C")}) == 3
