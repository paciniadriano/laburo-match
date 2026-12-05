"""The atom cache: an atom is linked once per user, and an evidence change re-asks only the atoms
it could change. Every unscripted LLM call fails, so "costs 0 calls" is checked by omission."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.matching import atom_links
from src.app.matching.atom_links import LINKING_CHUNK_SIZE, AtomNeed, link_atoms
from src.app.profile.evidence import content_hash
from src.config.settings import get_settings
from src.core import clock
from src.db.models import AtomLink, Evidence, User
from src.llm.tasks import REQUIREMENT_LINKING
from src.llm.versioning import version_hash
from src.models.atom_linking import AtomAnswer, AtomLinking, EvidenceLink
from tests.fakes.fake_llm import FakeLLM

TODAY = date(2026, 12, 3)
NOW = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _item(label: str, name: str, **columns: Any) -> Evidence:
    fields = {"kind": "skill", "strength": "detailed", "periods": [], "quote": "", "based_on": []}
    fields |= columns
    return Evidence(
        label=label,
        name=name,
        active=fields.pop("active", True),
        content_hash=content_hash(name=name, **fields),
        **fields,
    )


JOB = _item("E1", "Frontend Engineer at Nimbus", kind="experience", periods=[["2020-01-01", None]])
REACT = _item("E2", "React", based_on=["E1"], quote="Built the portal in React")
DOCKER = _item("E3", "Docker", strength="weak", quote="Docker (basic)")
EVIDENCE = [JOB, REACT, DOCKER]

NEEDS = {"react": AtomNeed("React", 3), "kubernetes": AtomNeed("Kubernetes", 0)}


def _answer(*per_atom: list[tuple[str, str]]):
    """A scripted answer: the n-th list holds the links of atom a{n}."""

    def build(messages) -> AtomLinking:
        return AtomLinking(
            results=[
                AtomAnswer(
                    atom_id=f"a{index}",
                    links=[EvidenceLink(evidence_id=e, relation=r) for e, r in links],  # type: ignore[arg-type]
                )
                for index, links in enumerate(per_atom, 1)
            ]
        )

    return build


async def _link(session, user_id, needs=NEEDS, evidence=EVIDENCE, at=NOW):
    with clock.freeze(at):
        return await link_atoms(session, user_id, needs, evidence, at.date())


async def test_the_first_time_atoms_are_asked_and_stored(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM
):
    fake_llm.script("requirement_linking", _answer([("E2", "direct")], [("E3", "related")]))

    linked = await _link(session, user_id)

    assert linked.llm_calls == 1
    assert linked.links["react"] == [EvidenceLink(evidence_id="E2", relation="direct")]
    assert linked.links["kubernetes"] == [EvidenceLink(evidence_id="E3", relation="related")]
    [call] = fake_llm.calls_for("requirement_linking")
    message = call.messages[-1][1]
    assert "E2 | skill | React | Built the portal in React" in message and "2020" not in message


async def test_an_atom_already_linked_costs_zero_calls_whatever_years_another_job_asks(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM
):
    fake_llm.script("requirement_linking", _answer([("E2", "direct")], []))
    await _link(session, user_id)

    again = await _link(session, user_id, needs={"react": AtomNeed("react", 10)})

    assert again.llm_calls == 0
    assert again.links["react"] == [EvidenceLink(evidence_id="E2", relation="direct")]


async def test_a_corrected_date_needs_no_call_since_the_model_never_sees_dates(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM
):
    fake_llm.script("requirement_linking", _answer([("E2", "direct")], []))
    await _link(session, user_id)
    left_earlier = _item("E1", JOB.name, kind="experience", periods=[["2020-01-01", "2021-01-01"]])

    again = await _link(session, user_id, evidence=[left_earlier, REACT, DOCKER])

    assert again.llm_calls == 0


async def test_a_new_item_re_asks_only_the_atoms_that_were_not_met(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM
):
    # React is met for the 3 years asked through the job linked with it (a skill adds no years).
    met = [("E1", "direct"), ("E2", "direct")]
    fake_llm.script("requirement_linking", _answer(met, [("E3", "related")]))
    await _link(session, user_id)
    kubernetes = _item("E4", "Kubernetes", quote="Kubernetes in production")
    fake_llm.script("requirement_linking", _answer([("E4", "direct")]))

    later = NOW + timedelta(minutes=1)
    again = await _link(session, user_id, evidence=[*EVIDENCE, kubernetes], at=later)

    [second] = fake_llm.calls_for("requirement_linking")[1:]
    assert (
        "a1: Kubernetes" in second.messages[-1][1]
        and "React" not in second.messages[-1][1].split("ATOMS:")[1]
    )
    assert again.links["kubernetes"] == [EvidenceLink(evidence_id="E4", relation="direct")]
    assert again.links["react"] == [
        EvidenceLink(evidence_id="E1", relation="direct"),
        EvidenceLink(evidence_id="E2", relation="direct"),
    ]


async def test_a_met_atom_is_asked_again_when_an_item_it_links_changed_or_was_removed(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM
):
    fake_llm.script("requirement_linking", _answer([("E1", "direct"), ("E2", "direct")], []))
    await _link(session, user_id, needs={"react": NEEDS["react"]})
    renamed = _item("E2", "React Native", based_on=["E1"], quote="Built the app in React Native")
    fake_llm.script("requirement_linking", _answer([("E2", "related")]))

    again = await _link(
        session,
        user_id,
        needs={"react": NEEDS["react"]},
        evidence=[JOB, renamed],
        at=NOW + timedelta(minutes=1),
    )

    assert again.llm_calls == 1
    assert again.links["react"] == [EvidenceLink(evidence_id="E2", relation="related")]


async def test_a_met_atom_is_asked_again_when_it_is_no_longer_met_for_the_years_asked(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM
):
    fake_llm.script("requirement_linking", _answer([("E1", "direct"), ("E2", "direct")]))
    await _link(session, user_id, needs={"react": AtomNeed("React", 3)})
    vue = _item("E4", "Vue")
    fake_llm.script("requirement_linking", _answer([("E1", "direct"), ("E2", "direct")]))

    again = await _link(
        session,
        user_id,
        needs={"react": AtomNeed("React", 12)},  # Nimbus gives about 7 years
        evidence=[*EVIDENCE, vue],
        at=NOW + timedelta(minutes=1),
    )

    assert again.llm_calls == 1


async def test_a_listed_skill_met_without_a_level_is_asked_again_when_a_job_asks_a_level(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM
):
    """ "SQL" was linked to a skill the CV only lists, met while no job asked a level; the user
    then said where they used it, and "advanced SQL" kept the old answer and asked them again."""
    listed_sql = _item("E5", "SQL", strength="mention")
    fake_llm.script("requirement_linking", _answer([("E5", "direct")]))
    await _link(session, user_id, needs={"sql": AtomNeed("SQL", 0)}, evidence=[JOB, listed_sql])
    used_sql = _item("E6", "SQL", based_on=["E1"], quote="SQL: at Nimbus, very good level")
    later = [JOB, listed_sql, used_sql]
    fake_llm.script("requirement_linking", _answer([("E5", "direct"), ("E6", "direct")]))

    plain = await _link(session, user_id, needs={"sql": AtomNeed("SQL", 0)}, evidence=later, at=NOW)
    advanced = await _link(
        session, user_id, needs={"sql": AtomNeed("SQL", 0, qualified=True)}, evidence=later, at=NOW
    )

    assert plain.llm_calls == 0  # met as asked: a new item cannot improve it
    assert advanced.llm_calls == 1
    assert EvidenceLink(evidence_id="E6", relation="direct") in advanced.links["sql"]


async def test_a_skipped_atom_is_not_stored_and_is_asked_again(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM
):
    fake_llm.script("requirement_linking", _answer([("E2", "direct")]))  # says nothing of a2

    linked = await _link(session, user_id)

    assert "kubernetes" not in linked.links
    assert await session.scalar(select(func.count()).select_from(AtomLink)) == 1


async def test_many_atoms_are_asked_in_chunks(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM
):
    needs = {f"tool{n}": AtomNeed(f"Tool {n}", 0) for n in range(LINKING_CHUNK_SIZE + 1)}
    fake_llm.script(
        "requirement_linking",
        _answer(*[[] for _ in range(LINKING_CHUNK_SIZE)]),
        _answer([]),
    )

    linked = await _link(session, user_id, needs=needs)

    assert linked.llm_calls == 2 and len(linked.links) == LINKING_CHUNK_SIZE + 1


async def test_a_user_without_linkable_evidence_costs_no_call(
    session: AsyncSession, user_id: uuid.UUID
):
    english = _item("E9", "English", kind="language", cefr="C1")

    linked = await _link(session, user_id, evidence=[english])

    assert linked.llm_calls == 0 and linked.links == {"react": [], "kubernetes": []}


async def test_links_are_private_to_each_user(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM
):
    fake_llm.script(
        "requirement_linking", _answer([("E2", "direct")], []), _answer([("E2", "direct")], [])
    )
    await _link(session, user_id)
    other = User(external_id="friend")
    session.add(other)
    await session.flush()

    theirs = await _link(session, other.id)

    assert theirs.llm_calls == 1


async def test_a_link_to_an_item_the_model_was_never_shown_is_dropped(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM
):
    # Languages and studies are compared in code and never reach the model.
    english = _item("E9", "English", kind="language", cefr="C1")
    fake_llm.script("requirement_linking", _answer([("E9", "direct"), ("E2", "direct")], []))

    linked = await _link(session, user_id, evidence=[*EVIDENCE, english])

    assert linked.links["react"] == [EvidenceLink(evidence_id="E2", relation="direct")]


async def test_when_another_worker_stored_its_answer_first_that_answer_is_the_one_used(
    session: AsyncSession, user_id: uuid.UUID, fake_llm: FakeLLM, monkeypatch
):
    """Two workers linked "fintech experience" at once and got different answers: the card used
    its own while the cache kept the other, so the explanation contradicted the card."""
    fake_llm.script("requirement_linking", _answer([("E2", "direct")]))
    ask = atom_links.ask_links

    async def asked_while_another_worker_stored_first(block, atoms, labels):
        answer = await ask(block, atoms, labels)
        await session.execute(
            insert(AtomLink).values(
                user_id=user_id,
                atom_key="react",
                version_hash=version_hash(REQUIREMENT_LINKING, get_settings()),
                evidence_hash=atom_links.evidence_hash(block),
                links=[],
            )
        )
        return answer

    monkeypatch.setattr(atom_links, "ask_links", asked_while_another_worker_stored_first)

    linked = await _link(session, user_id, needs={"react": AtomNeed("React", 0)})

    assert linked.links["react"] == []  # the stored answer, not this worker's
