"""The matching eval with a scripted model: no cost. It checks the suite wires the product's
own split, linking and levels together, and that the metrics count what the spike counted."""

import re

from evals.metrics.matching import Outcome, item_scores, score
from evals.suites import matching
from src.models.atom_linking import AtomAnswer, AtomLinking, EvidenceLink
from src.models.requirement_split import AtomGroup, RequirementSplit
from tests.fakes.fake_llm import FakeLLM

ITEMS = [
    {
        "key": "p1-r1",
        "job": "p1",
        "type": "skill",
        "required": "required",
        "text": "React or Vue",
        "label": {"level": "met", "direct": ["E5", "E15"]},
    },
    {
        "key": "p1-r2",
        "job": "p1",
        "type": "skill",
        "required": "required",
        "text": "Kubernetes",
        "label": {"level": "missing", "related": ["E22"]},
    },
    {
        "key": "p1-r3",
        "job": "p1",
        "type": "language",
        "required": "required",
        "text": "English B2",
        "language": "english",
        "cefr": "B2",
        "label": {"level": "met"},
    },
    {
        "key": "p1-r4",
        "job": "p1",
        "type": "soft",
        "required": "required",
        "text": "Teamwork",
        "label": {"level": None},
    },
]
DATASET = {"profile_evidence": "data/samples/sample_evidence.json", "items": ITEMS}

SPLIT = RequirementSplit(
    groups=[
        AtomGroup(key="r0", combinator="any", atoms=["React", "Vue"]),
        AtomGroup(key="r1", combinator="all", atoms=["Kubernetes"]),
    ]
)


def _links(messages) -> AtomLinking:
    """Answer by atom text, since the atoms' ids depend on their order in the call."""
    ids = dict(re.findall(r"^(a\d+): (.+)$", messages[-1][1], flags=re.MULTILINE))
    by_atom = {
        "React": [("E5", "direct")],
        "Vue": [("E15", "direct")],
        "Kubernetes": [("E22", "related"), ("E99", "direct")],  # E99 does not exist
    }
    return AtomLinking(
        results=[
            AtomAnswer(
                atom_id=atom_id,
                links=[EvidenceLink(evidence_id=e, relation=r) for e, r in by_atom[atom]],  # type: ignore[arg-type]
            )
            for atom_id, atom in ids.items()
        ]
    )


async def test_the_suite_scores_the_products_levels_against_the_labels(fake_llm: FakeLLM):
    for _ in range(matching.RUNS):
        fake_llm.script("requirement_split", SPLIT)
        fake_llm.script("requirement_linking", _links)

    result = await matching.run(DATASET, concurrency=2)

    assert result.passed
    assert result.payload["runs"][0] == {
        "p1-r1": "met",
        "p1-r2": "missing",  # related only, and the invented E99 was dropped
        "p1-r3": "met",  # C1 certificate in the sample
        "p1-r4": None,
    }
    assert result.payload["correct"] == [3, 3, 3]
    assert "gate:                           PASS" in result.report
    [split_call, *_] = fake_llm.calls_for("requirement_split")
    assert (
        "Teamwork" not in split_call.messages[-1][1] and "English" not in split_call.messages[-1][1]
    )


def test_the_sample_evidence_shows_the_model_no_dates():
    import json

    from evals.eligibility_run import REPO_ROOT
    from src.app.matching.linking import evidence_block, linkable_evidence

    sample = json.loads((REPO_ROOT / "data/samples/sample_evidence.json").read_text())
    block = evidence_block(linkable_evidence(matching.sample_evidence(sample)))

    assert not re.search(r"\b(19|20)\d\d\b", block)


def _outcome(level: str | None, combinator: str = "all", atoms=("react",)) -> Outcome:
    return Outcome(level, combinator=combinator, atoms=frozenset(atoms))


def test_a_met_the_label_does_not_accept_is_a_false_met_and_fails_the_gate():
    items = [{"key": "k", "type": "skill", "text": "React", "label": {"level": "partial"}}]

    scores = score(items, [{"k": _outcome("met")}], conflicts=[])

    assert scores.false_met == [["k"]] and not scores.passed


def _items(asked: int, rest: int) -> list[dict]:
    """`asked` required and `rest` nice-to-have requirements, every one labelled partial."""
    kinds = ["required"] * asked + ["nice_to_have"] * rest
    return [
        {"key": f"k{n}", "type": "skill", "required": kind, "label": {"level": "partial"}}
        for n, kind in enumerate(kinds)
    ]


def test_a_single_false_met_on_an_unspecified_requirement_fails_the_gate():
    items = [
        {"key": "u", "type": "skill", "required": "unspecified", "label": {"level": "missing"}},
        *_items(0, 60),
    ]
    runs = [{item["key"]: _outcome("partial") for item in items} for _ in range(3)]
    runs[2]["u"] = _outcome("met")

    scores = score(items, runs, conflicts=[])

    assert scores.asked_false_met == [[], [], ["u"]] and not scores.passed


def test_the_rest_allows_two_percent_of_every_judgement_of_every_run_pooled():
    # 17 nice-to-have requirements in 3 runs: 51 judgements, so one false met (1.96 %) passes,
    # though it is 5.9 % of its own run, and a second one fails.
    items = _items(1, 17)
    runs = [{item["key"]: _outcome("partial") for item in items} for _ in range(3)]
    runs[0]["k1"] = _outcome("met")

    one = score(items, runs, conflicts=[])
    runs[1]["k2"] = _outcome("met")
    two = score(items, runs, conflicts=[])

    assert (one.rest_false_met, one.rest_judgements, one.rest_allowed) == (1, 51, 1)
    assert one.passed and one.asked_passed
    assert two.rest_false_met == 2 and not two.passed and two.asked_passed


def test_the_rest_allows_none_when_two_percent_is_under_one_judgement():
    items = _items(0, 13)  # the test split: 39 judgements in 3 runs
    runs = [{item["key"]: _outcome("partial") for item in items} for _ in range(3)]
    runs[0]["k0"] = _outcome("met")

    scores = score(items, runs, conflicts=[])

    assert scores.rest_allowed == 0 and not scores.passed


def test_a_second_level_the_labeller_accepted_counts_as_right():
    items = [
        {
            "key": "k",
            "type": "skill",
            "text": "SQL",
            "label": {"level": "partial", "also_ok": ["met"]},
        }
    ]

    scores = score(items, [{"k": _outcome("met")}], conflicts=[])

    assert scores.passed and scores.correct == [1]


def test_each_measured_requirement_is_an_opik_item_scored_over_its_runs():
    items = [
        {"key": "skill", "type": "skill", "text": "React", "label": {"level": "partial"}},
        {"key": "language", "type": "language", "text": "English B2", "label": {"level": "met"}},
        {"key": "conflict", "type": "skill", "text": "Advanced Go", "label": {"level": "partial"}},
        {"key": "soft", "type": "soft", "text": "Teamwork", "label": {"level": None}},
    ]
    runs = [
        {"skill": _outcome("partial"), "language": _outcome("met"), "conflict": _outcome("met")},
        {"skill": _outcome("met"), "language": _outcome("met"), "conflict": _outcome("met")},
    ]

    scores = {i.item: i.scores for i in item_scores(items, runs, conflicts=["conflict"])}

    # One run of two said `met` for a `partial`; the language, resolved in code, has no
    # stability to measure; the conflict and the unscored soft requirement are left out.
    assert scores == {
        "skill": {"correct": 0.5, "false_met": 0.5, "stable": 0.0},
        "language": {"correct": 1.0, "false_met": 0.0},
    }


def test_a_rule_conflict_is_left_out_of_the_thresholds():
    items = [{"key": "k", "type": "skill", "text": "Advanced Node", "label": {"level": "partial"}}]

    scores = score(items, [{"k": _outcome("met")}], conflicts=["k"])

    assert scores.passed and scores.measured == [] and scores.conflicts == ["k"]


def test_related_recall_counts_the_labelled_related_links_each_run_found():
    items = [
        {
            "key": "a",
            "type": "skill",
            "text": "Angular",
            "label": {"level": "missing", "related": ["E5", "E15"]},
        },
        {
            "key": "b",
            "type": "skill",
            "text": "Kubernetes",
            "label": {"level": "missing", "related": ["E22"]},
        },
    ]
    runs = [
        {
            "a": Outcome("missing", related=frozenset({"E5"})),
            "b": Outcome("missing", related=frozenset({"E22", "E9"})),  # E9 is not labelled
        },
        {"a": Outcome("missing"), "b": Outcome("missing", direct=frozenset({"E22"}))},
    ]

    scores = score(items, runs, conflicts=[])

    assert scores.related_expected == 3
    assert scores.related_found == [2, 0]  # a direct link is not a related one
    assert scores.related_extra == [1, 0]
    assert scores.worst_related_recall == 0.0


def test_stability_counts_levels_and_splits_identical_in_every_run():
    items = [{"key": "k", "type": "skill", "text": "React or Vue", "label": {"level": "met"}}]
    runs = [
        {"k": _outcome("met", "any", ("react", "vue"))},
        {"k": _outcome("met", "all", ("reactorvue",))},
        {"k": _outcome("partial", "any", ("react", "vue"))},
    ]

    scores = score(items, runs, conflicts=[])

    assert (scores.same_level, scores.same_split, scores.unstable) == (0, 0, ["k"])
