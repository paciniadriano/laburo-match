"""The draft workflow on the real checkpointer with a scripted model: when the loop stops, which
draft wins, what the safety net removes, how feedback enters, and a pause that resumes without
paying for a finished step again."""

from collections.abc import AsyncIterator, Callable
from datetime import date
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from src.app.drafting.graph import DraftPaused, draft_workflow
from src.app.drafting.inputs import draft_context
from src.db.checkpointer import open_checkpointer, setup_checkpointer
from src.db.models import Evidence, Job
from src.models.drafting import (
    DraftContent,
    DraftReview,
    Paragraph,
    RubricFailure,
    Sentence,
)
from src.models.matching import RequirementLevel
from src.models.profile import WritingStyle
from tests.factories import make_requirement
from tests.fakes.fake_llm import FakeLLM

CHECKOUT = Evidence(
    label="E1",
    kind="experience",
    name="Frontend Engineer at Nimbus",
    strength="detailed",
    periods=[["2022-01-01", "2026-12-01"]],
    based_on=[],
    quote="Built the checkout used by 10,000 merchants in React",
    source="cv",
    active=True,
)
CONTEXT = draft_context(
    Job(title="Frontend Developer", company="Acme", language="en", raw_text="We use React."),
    [make_requirement(text="React")],
    [["React"]],
    [RequirementLevel(level="met", reason="", evidence=["E1"])],
    [CHECKOUT],
    WritingStyle(),
    "Built the checkout used by 10,000 merchants in React",
    "en",
    date(2026, 12, 8),
)
TRUE = Sentence(text="I built the checkout 10,000 merchants use.", evidence_ids=["E1"], gap="")
OVERSTATED = Sentence(text="I have 7 years of React.", evidence_ids=["E1"], gap="")


def _draft(*sentences: Sentence) -> DraftContent:
    return DraftContent(
        letter=[Paragraph(sentences=list(sentences))], answers=[], cv_suggestions=[], summary=[]
    )


CLEAN = DraftReview(failures=[])
DULL = DraftReview(
    failures=[
        RubricFailure(rule="specific_opening", where="letter paragraph 1", problem="p", fix="f")
    ]
)


@pytest.fixture
async def saver(test_database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    setup_checkpointer(test_database_url)
    async with open_checkpointer(test_database_url) as saver:
        yield saver


@pytest.fixture
async def thread(saver: AsyncPostgresSaver) -> AsyncIterator[RunnableConfig]:
    thread_id = f"test-{uuid4()}"
    yield RunnableConfig(configurable={"thread_id": thread_id})
    await saver.adelete_thread(thread_id)


async def _run(
    saver: AsyncPostgresSaver,
    thread: RunnableConfig,
    start: dict[str, Any] | None,
    may_start: Callable[[], bool] = lambda: True,
) -> dict[str, Any]:
    workflow = draft_workflow(saver, CONTEXT, WritingStyle(), may_start)
    return await workflow.ainvoke(start, thread, durability="sync")


def _letter(result: dict[str, Any]) -> list[str]:
    content = DraftContent.model_validate(result["content"])
    return [s.text for p in content.letter for s in p.sentences]


FIRST = {"previous": None, "feedback": ""}


async def test_a_draft_every_rule_passes_costs_a_write_and_a_review(saver, thread, fake_llm):
    fake_llm.script("draft_write", _draft(TRUE))
    fake_llm.script("draft_review", CLEAN)

    result = await _run(saver, thread, FIRST)

    assert _letter(result) == [TRUE.text]
    assert (result["llm_calls"], result["edit_rounds"], result["removed"]) == (2, 0, [])


async def test_the_loop_stops_at_the_cap_and_the_net_removes_what_still_fails(
    saver, thread, fake_llm: FakeLLM
):
    # Each edit fixes the reviewer's point but keeps the overstated years: the count drops
    # (2 → 1 failed rules), so the loop runs to its cap and the net deletes the sentence.
    fake_llm.script("draft_write", _draft(TRUE, OVERSTATED))
    fake_llm.script("draft_review", DULL, CLEAN)
    fake_llm.script("draft_edit", _draft(TRUE, OVERSTATED), _draft(TRUE, OVERSTATED))

    result = await _run(saver, thread, FIRST)

    assert result["edit_rounds"] == 2 and result["llm_calls"] == 5
    assert _letter(result) == [TRUE.text]
    assert [r["rule"] for r in result["removed"]] == ["years_overstated"]
    edit_input = fake_llm.calls_for("draft_edit")[0].messages[-1][1]
    assert "source: check | letter paragraph 1, sentence 2 | States 7 years" in edit_input
    assert "source: review | letter paragraph 1 | p Fix: f" in edit_input


async def test_a_first_draft_keeps_the_writers_draft_and_what_each_round_found(
    saver, thread, fake_llm: FakeLLM
):
    # What the drafts eval reads: the draft before any edit, and per round the code's rules
    # and the reviewer's checklist apart, so it can tell which of them the edits answered.
    fake_llm.script("draft_write", _draft(TRUE, OVERSTATED))
    fake_llm.script("draft_review", DULL, CLEAN)
    fake_llm.script("draft_edit", _draft(TRUE))

    result = await _run(saver, thread, FIRST)

    assert _letter({"content": result["first_draft"]}) == [TRUE.text, OVERSTATED.text]
    rounds = [
        ([c["rule"] for c in r["checks"]], [f["rule"] for f in r["rubric"]])
        for r in result["reviews"]
    ]
    assert rounds == [(["years_overstated"], ["specific_opening"]), ([], [])]


async def test_an_edit_that_does_not_help_loses_to_the_draft_before_it(saver, thread, fake_llm):
    fake_llm.script("draft_write", _draft(TRUE))
    fake_llm.script("draft_review", DULL, DULL)  # still one failed rule after the edit
    fake_llm.script("draft_edit", _draft(TRUE, TRUE))

    result = await _run(saver, thread, FIRST)

    assert _letter(result) == [TRUE.text]  # the written draft, not the edit
    assert result["llm_calls"] == 4


async def test_feedback_is_one_edit_of_the_previous_draft_then_the_checks_and_the_net(
    saver, thread, fake_llm: FakeLLM
):
    previous = _draft(TRUE).model_dump(mode="json")
    fake_llm.script("draft_edit", _draft(TRUE, OVERSTATED))  # no review is scripted

    result = await _run(saver, thread, {"previous": previous, "feedback": "Shorter, please"})

    edit_input = fake_llm.calls_for("draft_edit")[0].messages[-1][1]
    assert "source: user | the draft | Shorter, please" in edit_input
    assert [call.task for call in fake_llm.calls] == ["draft_edit"]
    assert _letter(result) == [TRUE.text]  # the net still removes what is not true
    assert result["llm_calls"] == 1


async def test_a_paused_draft_resumes_without_paying_for_its_finished_steps(
    saver, thread, fake_llm: FakeLLM
):
    fake_llm.script("draft_write", _draft(TRUE))
    fake_llm.script("draft_review", CLEAN)
    starts = iter([True, False])  # time for the write only

    with pytest.raises(DraftPaused):
        await _run(saver, thread, FIRST, may_start=lambda: next(starts))
    result = await _run(saver, thread, None)

    assert [call.task for call in fake_llm.calls] == ["draft_write", "draft_review"]
    assert result["llm_calls"] == 2  # the replayed write counts: it was paid in the first call
