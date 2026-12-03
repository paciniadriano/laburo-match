from typing import Any

from src.app.matching.linking import (
    evidence_block,
    linkable_evidence,
    linking_input,
    verify_links,
)
from src.db.models import Evidence
from src.models.atom_linking import AtomAnswer, AtomLinking, EvidenceLink


def _evidence(label: str, kind: str, name: str, **columns: Any) -> Evidence:
    defaults = {"strength": "detailed", "active": True, "quote": "", "periods": [], "based_on": []}
    return Evidence(label=label, kind=kind, name=name, **(defaults | columns))


REACT = _evidence("E5", "skill", "React", quote="Built the customer portal in  React")
JOB = _evidence("E1", "experience", "Frontend Engineer at Nimbus")
DOCKER = _evidence("E10", "skill", "Docker", strength="weak", quote="Docker (basic)")
ENGLISH = _evidence("E30", "language", "English", language="en", cefr="C1")
DEGREE = _evidence("E28", "education", "Systems Engineering", education_level="bachelor")
OLD = _evidence("E7", "skill", "jQuery", active=False)


def test_the_model_sees_active_items_except_languages_and_studies_in_label_order():
    items = linkable_evidence([DOCKER, ENGLISH, REACT, DEGREE, OLD, JOB])

    assert [item.label for item in items] == ["E1", "E5", "E10"]


def test_an_item_shows_its_label_kind_name_and_cv_words_but_no_dates_or_strength():
    block = evidence_block([JOB, REACT, DOCKER])

    # "basic" is the CV's own word; the strength is not shown.
    assert block.splitlines() == [
        "E1 | job | Frontend Engineer at Nimbus",
        "E5 | skill | React | Built the customer portal in React",
        "E10 | skill | Docker | Docker (basic)",
    ]


def test_the_evidence_comes_first_and_the_atoms_last_with_ids_for_this_call():
    text, ids = linking_input("E5 | React", ["React", "Kubernetes"])

    assert ids == {"a1": "React", "a2": "Kubernetes"}
    assert text.index("E5 | React") < text.index("a1: React") < text.index("a2: Kubernetes")


def _answer(atom_id: str, *links: tuple[str, str]) -> AtomAnswer:
    return AtomAnswer(
        atom_id=atom_id,
        links=[EvidenceLink(evidence_id=label, relation=relation) for label, relation in links],  # type: ignore[arg-type]
    )


def test_links_to_labels_never_shown_are_dropped_and_counted():
    output = AtomLinking(results=[_answer("a1", ("E5", "direct"), ("E99", "direct"))])

    verified = verify_links(output, ["a1"], {"E1", "E5"})

    assert verified.links["a1"] == [EvidenceLink(evidence_id="E5", relation="direct")]
    assert verified.unknown_evidence == 1


def test_an_atom_never_asked_is_ignored_and_a_skipped_one_is_reported():
    output = AtomLinking(results=[_answer("a1"), _answer("a7", ("E5", "direct"))])

    verified = verify_links(output, ["a1", "a2"], {"E5"})

    assert verified.links == {"a1": []}  # an empty answer is an answer: nothing bears on it
    assert verified.unanswered == ["a2"]


def test_an_item_linked_twice_keeps_its_strongest_relation():
    output = AtomLinking(results=[_answer("a1", ("E5", "related"), ("E5", "direct"))])

    verified = verify_links(output, ["a1"], {"E5"})

    assert verified.links["a1"] == [EvidenceLink(evidence_id="E5", relation="direct")]
