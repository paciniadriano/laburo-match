"""The drafts eval with a scripted model: no cost. It checks the suite runs the product's levels
and draft workflow, re-checks what the net returned, and writes the drafts for a reader."""

import re

import pytest

from evals.metrics.drafts import DraftOutcome, item_scores
from evals.suites import drafts
from src.models.atom_linking import AtomAnswer, AtomLinking, EvidenceLink
from src.models.drafting import DraftContent, Paragraph, Sentence
from src.models.requirement_split import AtomGroup, RequirementSplit
from tests.fakes.fake_llm import FakeLLM, InvalidOutput

DATASET = {
    "split": "dev",
    "profile_evidence": "data/samples/sample_evidence.json",
    "cv": "data/samples/sample_cv.pdf",
    "cv_language": "en",
    "requirements_from": "matching",
    "items": [
        {
            "job": "lumen",
            "fixture": "fixtures/postings/synthetic/questions-react-native.txt",
            "company": "Lumen Ledger",
            "language": "en",
            "why": "test",
            "requirements": [
                {"key": "r1", "type": "skill", "required": "required", "text": "React"},
                {"key": "r2", "type": "skill", "required": "required", "text": "React Native"},
            ],
        }
    ],
}
SPLIT = RequirementSplit(
    groups=[
        AtomGroup(key="r0", combinator="all", atoms=["React"]),
        AtomGroup(key="r1", combinator="all", atoms=["React Native"]),
    ]
)
TRUE = Sentence(
    text="I built a shared component library used by 4 teams.", evidence_ids=["E1"], gap=""
)
OVERSTATED = Sentence(
    text="I have 30 years of experience with React.", evidence_ids=["E5", "E1"], gap=""
)


def _links(messages) -> AtomLinking:
    ids = dict(re.findall(r"^(a\d+): (.+)$", messages[-1][1], flags=re.MULTILINE))
    found = {"React": [EvidenceLink(evidence_id="E5", relation="direct")], "React Native": []}
    return AtomLinking(
        results=[AtomAnswer(atom_id=key, links=found[atom]) for key, atom in ids.items()]
    )


def _draft(*sentences: Sentence) -> DraftContent:
    return DraftContent(
        greeting="",
        sign_off="",
        signature="",
        letter=[Paragraph(sentences=list(sentences))],
        answers=[],
        summary=[],
    )


@pytest.fixture(autouse=True)
def one_run(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(drafts, "RUNS", 1)


def _levels(fake_llm: FakeLLM) -> None:
    fake_llm.script("requirement_split", SPLIT)
    fake_llm.script("requirement_linking", _links)


async def test_the_suite_rechecks_what_the_net_returned_and_writes_the_drafts(fake_llm: FakeLLM):
    # The edit keeps the overstated years, so it is dropped and the net deletes the sentence.
    _levels(fake_llm)
    fake_llm.script("draft_write", _draft(TRUE, OVERSTATED))
    fake_llm.script("draft_edit", _draft(TRUE, OVERSTATED))

    result = await drafts.run(DATASET, concurrency=2)

    assert result.passed
    [draft] = result.payload["drafts"]
    assert draft["truth_after_net"] == []
    assert [r["rule"] for r in draft["output"]["removed"]] == ["years_overstated"]
    assert "writer's drafts with a truthfulness failure before any edit: 1 of 1" in result.report
    assert "editor: ran on 1 drafts, received 1 failures, fixed 0" in result.report
    assert "PASS" in result.report
    assert TRUE.text in result.readable and OVERSTATED.text in result.readable  # first draft
    assert "- React: **met**" in result.readable
    assert "- React Native: **missing**" in result.readable
    assert "**The net deleted**" in result.readable
    write_input = fake_llm.calls_for("draft_write")[0].messages[-1][1]
    assert "Lumen Ledger" in write_input and "Martina" in write_input  # posting and CV text


async def test_a_draft_that_fails_fails_the_gate(fake_llm: FakeLLM):
    _levels(fake_llm)
    fake_llm.script("draft_write", InvalidOutput(), InvalidOutput())  # the one retry fails too

    result = await drafts.run(DATASET, concurrency=2)

    assert not result.passed
    assert "FAILED" in result.report and "failed drafts (must be 0): 1" in result.report


async def test_with_style_examples_each_posting_is_drafted_without_and_with_them(
    fake_llm: FakeLLM,
):
    _levels(fake_llm)
    fake_llm.script("draft_write", _draft(TRUE), _draft(TRUE))
    dataset = DATASET | {
        "style_examples": [
            {"language": "es", "file": "evals/datasets/dev/drafts_style/es.md"},
            {"language": "en", "file": "evals/datasets/dev/drafts_style/en.md"},
        ]
    }

    result = await drafts.run(dataset, concurrency=2)

    assert sorted(d["job"] for d in result.payload["drafts"]) == ["lumen", "lumen+s"]
    inputs = [call.messages[-1][1] for call in fake_llm.calls_for("draft_write")]
    [plain] = [text for text in inputs if "## STYLE EXAMPLES" not in text]
    [styled] = [text for text in inputs if "## STYLE EXAMPLES" in text]
    assert "Hi Tallo team" not in plain
    assert styled.index("Hi Tallo team") < styled.index("Hola, equipo de Quillay")  # en job
    assert "— with style examples" in result.readable
    styled_outcome = next(d for d in result.payload["drafts"] if d["job"] == "lumen+s")
    assert styled_outcome["output"] is not None
    assert "with examples: the example's sign-off 0 of 1 (misses at least 1)" in result.report
    assert "without examples: proofs in 2+ paragraphs 0 of 1 (misses at least 1)" in result.report


# --- Opik items -----------------------------------------------------------------------------
def _finished(job: str, run: int, *, writer: list[str], left: list[str], removed: int, untrue=()):
    output = {
        "checked": [[{"rule": rule} for rule in writer]],
        "form_failures": [{"rule": rule} for rule in left],
        "removed": [{"rule": "unsupported_name"}] * removed,
    }
    return DraftOutcome(job, run, output, list(untrue), 200, 9.0)


def test_each_posting_is_an_opik_item_averaged_over_its_finished_runs():
    outcomes = [
        _finished("p1", 0, writer=["unsupported_name"], left=["too_long"], removed=1),
        _finished("p1", 1, writer=[], left=[], removed=0, untrue=["unknown_name"]),
        DraftOutcome("p1", 2, None, [], 0, 1.0, error="timeout"),  # no draft: not scored
        _finished("p1+s", 0, writer=[], left=[], removed=0),  # with style examples: its own
    ]

    scores = {item.item: item.scores for item in item_scores(outcomes)}

    assert scores == {
        "p1": {"truthful": 0.5, "writer_truthful": 0.5, "form_left": 0.5, "removed": 0.5},
        "p1+s": {"truthful": 1.0, "writer_truthful": 1.0, "form_left": 0.0, "removed": 0.0},
    }
