"""The whole flow a user goes through, called the way a host calls it: through an MCP client
against the real server, database and checkpointer, with only the model and the source faked.

search → screen → list → save one job, archive another → draft → feedback → applied, and a
second search that judges nothing again. Each tool has its own tests; this one proves they fit
together: the ids one tool returns are the ones the next accepts, and each decision moves the
job to the list the next step reads.
"""

import json
from typing import Any

from fastmcp import Client
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.app.profile.seed import seed_sample_profile
from src.config.settings import Settings
from src.db.checkpointer import setup_checkpointer
from src.models.atom_linking import AtomAnswer, AtomLinking, EvidenceLink
from src.models.drafting import DraftContent, Paragraph, Sentence
from src.models.requirement_split import AtomGroup, RequirementSplit
from src.server import create_mcp_server
from tests.conftest import SAMPLE_CV, SAMPLE_EVIDENCE
from tests.factories import make_facts, make_requirement, make_restriction, make_source_job
from tests.fakes.fake_llm import FakeLLM
from tests.fakes.fake_source import FakeSource
from tests.fakes.latam_llm import LATAM_BODY

Sessions = async_sessionmaker[AsyncSession]
# One worker: the two jobs are judged one after the other, so the second reuses the first's
# linking answer and the scripted calls below are always the same ones.
SETTINGS = Settings.from_env_file(None).model_copy(update={"llm_concurrency": 1})
FACTS = make_facts(restrictions=[make_restriction()], requirements=[make_requirement(text="React")])


def _letter(*texts: str) -> DraftContent:
    sentences = [Sentence(text=text, evidence_ids=[], gap="") for text in texts]
    return DraftContent(
        greeting="",
        sign_off="",
        signature="",
        letter=[Paragraph(sentences=sentences)],
        answers=[],
        summary=[],
    )


def _script_screening(fake: FakeLLM, jobs: int) -> None:
    """Both postings ask for React, which the sample profile shows at a job (E5): each job is
    extracted and split once, and the atom is linked once for both."""
    split = RequirementSplit(groups=[AtomGroup(key="r0", combinator="all", atoms=["React"])])
    fake.script("job_extraction", *[FACTS] * jobs)
    fake.script("requirement_split", *[split] * jobs)
    fake.script(
        "requirement_linking",
        AtomLinking(
            results=[
                AtomAnswer(atom_id="a1", links=[EvidenceLink(evidence_id="E5", relation="direct")])
            ]
        ),
    )


async def _seed_user(sessions: Sessions) -> None:
    async with sessions() as session:
        sample = json.loads(SAMPLE_EVIDENCE.read_text())
        await seed_sample_profile(session, sample, SAMPLE_CV.read_bytes(), max_job_age_days=30)
        await session.commit()


async def _call(client: Client, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = await client.call_tool(tool, arguments)
    assert result.structured_content is not None
    return result.structured_content


async def _search_and_screen(client: Client) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    search = await _call(client, "search_jobs", {})
    rounds = [await _call(client, "screen_batch", {"run_id": search["run_id"]})]
    while rounds[-1]["status"] != "done":
        rounds.append(await _call(client, "screen_batch", {"run_id": search["run_id"]}))
    return search, rounds


async def test_a_user_finds_a_job_drafts_the_application_and_applies(
    engine: AsyncEngine,
    committed_sessions: Sessions,
    test_database_url: str,
    fake_llm: FakeLLM,
):
    setup_checkpointer(test_database_url)
    await _seed_user(committed_sessions)
    source = FakeSource(
        [
            make_source_job("frontend", title="Frontend Engineer", **LATAM_BODY),
            make_source_job("react", title="React Developer", **LATAM_BODY),
        ]
    )
    _script_screening(fake_llm, jobs=2)
    fake_llm.script("draft_write", _letter("Hello,", "Thank you."))
    fake_llm.script("draft_edit", _letter("Hello."))

    async with Client(create_mcp_server(SETTINGS, engine=engine, sources=[source])) as client:
        # Search and judge: both jobs are open to someone in Latin America and fit well.
        search, rounds = await _search_and_screen(client)
        assert search["to_screen"] == 2
        assert rounds[-1]["processed"] == 2 and rounds[-1]["eligible_total"] == 2

        cards = (await _call(client, "list_jobs", {}))["items"]
        assert {card["eligibility"] for card in cards} == {"eligible"}
        assert {card["fit_band"] for card in cards} == {"high"}
        keep, drop = (card["job_id"] for card in cards)

        # Decide: one is saved, the other archived for its company.
        await _call(client, "record_decision", {"job_ids": [keep], "status": "saved"})
        archived = await _call(
            client,
            "record_decision",
            {"job_ids": [drop], "status": "archived", "reason": "not this company"},
        )
        assert archived["status"] == "archived"
        assert (await _call(client, "list_jobs", {}))["total"] == 0  # nothing left to review
        saved = (await _call(client, "list_jobs", {"status": "saved"}))["items"]
        assert [card["job_id"] for card in saved] == [keep]

        # Draft the saved job, then ask for a change: a new version, from the previous draft.
        draft = await _call(client, "draft_application", {"job_id": keep})
        assert (draft["status"], draft["letter"]) == ("done", "Hello, Thank you.")
        assert draft["checklist"][0].startswith("Apply at ")
        changed = await _call(
            client, "draft_application", {"job_id": keep, "feedback": "Shorter, please"}
        )
        assert changed["letter"] == "Hello."
        assert "Shorter, please" in fake_llm.calls_for("draft_edit")[0].messages[-1][1]

        # The user sends it and says so: the job moves to the applied list.
        await _call(client, "record_decision", {"job_ids": [keep], "status": "applied"})
        applied = (await _call(client, "list_jobs", {"status": "applied"}))["items"]
        assert [card["job_id"] for card in applied] == [keep]
        assert (await _call(client, "list_jobs", {"status": "saved"}))["total"] == 0

        # A second search brings the same jobs and judges neither again: no model call.
        calls_before = len(fake_llm.calls)
        again, _ = await _search_and_screen(client)
        assert again["to_screen"] == 0
        assert len(fake_llm.calls) == calls_before
