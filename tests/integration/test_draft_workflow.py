"""The draft workflow on the real checkpointer with a scripted model: a draft the checks pass
costs one call, the editor fixes what they find, an edit that does not help is dropped, the
loop stops at its cap, the safety net removes what still fails, feedback enters as one edit,
and a pause resumes without paying for a finished step again."""

from collections.abc import AsyncIterator, Callable
from datetime import date
from typing import Any
from uuid import uuid4

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from src.app.drafting.graph import DraftPaused, draft_workflow
from src.app.drafting.inputs import draft_context
from src.core.observability import observed_tool
from src.db.checkpointer import open_checkpointer, setup_checkpointer
from src.db.models import Evidence, Job
from src.models.drafting import DraftContent, Paragraph, Sentence
from src.models.matching import RequirementLevel
from src.models.profile import WritingStyle
from tests.factories import make_requirement
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.opik_recorder import recording_traces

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
        greeting="",
        sign_off="",
        signature="",
        letter=[Paragraph(sentences=list(sentences))],
        answers=[],
        summary=[],
    )


OVERSTATED_AGAIN = Sentence(text="I have 9 years of React.", evidence_ids=["E1"], gap="")
OVERSTATED_THRICE = Sentence(text="I have 8 years of React.", evidence_ids=["E1"], gap="")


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


async def test_a_draft_every_check_passes_costs_one_call(saver, thread, fake_llm):
    fake_llm.script("draft_write", _draft(TRUE))

    result = await _run(saver, thread, FIRST)

    assert _letter(result) == [TRUE.text]
    assert (result["llm_calls"], result["edit_rounds"], result["removed"]) == (1, 0, [])
    assert result["checked"] == [[]] and len(result["step_seconds"]) == 1


async def test_the_editor_gets_the_checks_messages_and_its_fix_is_kept(
    saver, thread, fake_llm: FakeLLM
):
    fake_llm.script("draft_write", _draft(TRUE, OVERSTATED))
    fake_llm.script("draft_edit", _draft(TRUE))

    result = await _run(saver, thread, FIRST)

    assert _letter(result) == [TRUE.text] and result["removed"] == []
    assert (result["llm_calls"], result["edit_rounds"]) == (2, 1)
    edit_input = fake_llm.calls_for("draft_edit")[0].messages[-1][1]
    assert "source: check | letter paragraph 1, sentence 2 | States 7 years" in edit_input
    # What the drafts eval reads: the writer's draft, and the rules each checked version failed.
    assert _letter({"content": result["first_draft"]}) == [TRUE.text, OVERSTATED.text]
    assert [[c["rule"] for c in version] for version in result["checked"]] == [
        ["years_overstated"],
        [],
    ]


async def test_an_edit_that_does_not_help_is_dropped_and_the_net_removes_what_fails(
    saver, thread, fake_llm: FakeLLM
):
    fake_llm.script("draft_write", _draft(TRUE, OVERSTATED))
    fake_llm.script("draft_edit", _draft(TRUE, OVERSTATED, OVERSTATED_AGAIN))  # worse

    result = await _run(saver, thread, FIRST)

    assert (result["llm_calls"], result["edit_rounds"]) == (2, 1)  # no second edit
    assert _letter(result) == [TRUE.text]  # the written draft, after the net
    assert [r["rule"] for r in result["removed"]] == ["years_overstated"]


async def test_the_edits_stop_at_the_cap(saver, thread, fake_llm: FakeLLM):
    # Each edit fixes one of three overstated sentences: the count drops every time, so only
    # the cap stops the loop, and the net deletes the one left.
    fake_llm.script("draft_write", _draft(TRUE, OVERSTATED, OVERSTATED_AGAIN, OVERSTATED_THRICE))
    fake_llm.script(
        "draft_edit",
        _draft(TRUE, OVERSTATED_AGAIN, OVERSTATED_THRICE),
        _draft(TRUE, OVERSTATED_THRICE),
    )

    result = await _run(saver, thread, FIRST)

    assert (result["llm_calls"], result["edit_rounds"]) == (3, 2)
    assert _letter(result) == [TRUE.text]
    assert [r["rule"] for r in result["removed"]] == ["years_overstated"]


async def test_feedback_is_one_editof_the_previous_draft_then_the_checks_and_the_net(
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


LINKED = Sentence(
    text="The code is public at github.com/ana/checkout-demo.", evidence_ids=[], gap=""
)


async def test_a_link_the_user_gives_in_feedback_stays(saver, thread, fake_llm: FakeLLM):
    previous = _draft(TRUE).model_dump(mode="json")
    fake_llm.script("draft_edit", _draft(TRUE, LINKED))
    feedback = "Add the link to my demo: https://github.com/ana/checkout-demo"

    result = await _run(saver, thread, {"previous": previous, "feedback": feedback})

    assert _letter(result) == [TRUE.text, LINKED.text]


async def test_a_link_from_an_earlier_round_stays_in_the_next_one(saver, thread, fake_llm: FakeLLM):
    previous = _draft(TRUE, LINKED).model_dump(mode="json")  # the link came in an earlier round
    fake_llm.script("draft_edit", _draft(LINKED, TRUE))

    result = await _run(saver, thread, {"previous": previous, "feedback": "Link first"})

    assert _letter(result) == [LINKED.text, TRUE.text]


async def test_a_link_nobody_gave_is_removed_by_the_net(saver, thread, fake_llm: FakeLLM):
    previous = _draft(TRUE).model_dump(mode="json")
    fake_llm.script("draft_edit", _draft(TRUE, LINKED))

    result = await _run(saver, thread, {"previous": previous, "feedback": "Show my work"})

    assert _letter(result) == [TRUE.text]
    assert [removed["rule"] for removed in result["removed"]] == ["invented_link"]


async def test_a_paused_draft_resumes_without_paying_for_its_finished_steps(
    saver, thread, fake_llm: FakeLLM
):
    fake_llm.script("draft_write", _draft(TRUE, OVERSTATED))
    fake_llm.script("draft_edit", _draft(TRUE))
    starts = iter([True, False])  # time for the write only

    with pytest.raises(DraftPaused):
        await _run(saver, thread, FIRST, may_start=lambda: next(starts))
    result = await _run(saver, thread, None)

    assert [call.task for call in fake_llm.calls] == ["draft_write", "draft_edit"]
    assert result["llm_calls"] == 2  # the replayed write counts: it was paid in the first call


async def test_the_drafts_model_calls_are_spans_of_the_tools_trace(saver, thread, fake_llm):
    """LangGraph runs each `@task` in its own task: the trace must still reach it."""
    fake_llm.script("draft_write", _draft(TRUE, OVERSTATED))
    fake_llm.script("draft_edit", _draft(TRUE))

    async def _tool(ctx: object, job_id: str) -> dict[str, Any]:
        return await _run(saver, thread, FIRST)

    with recording_traces() as recorded:
        await observed_tool("draft_application", _tool)(ctx=None, job_id="job-1")
        (trace,) = recorded.trace_trees

    assert [span.name for span in trace.spans] == ["draft_write", "draft_edit"]
