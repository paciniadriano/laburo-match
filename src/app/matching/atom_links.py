"""The links of a job's atoms for one user: stored answers first, the model only for the rest.

An atom ("React") is linked once per user and reused by every job that asks for it, whatever
years each job asks: the model never sees years, so its answer does not depend on them.

A stored answer is valid as is while the linking setup and the evidence as the model sees it
are unchanged (`evidence_hash`). After an evidence change, the latest answer for an atom is
still reused when, computed with today's evidence, it is `met` for the years and the qualifier
asked and every item it links is unchanged and active: a new item cannot improve a `met`, while
a `partial` or `missing` atom is asked again, since the new item may be what it lacked. Without
the qualifier, a skill the CV only lists counted as met, so "advanced SQL" never saw the
user's own "SQL at Publicis" and asked them again (phase 5 demo).
"""

import asyncio
import hashlib
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.ext.asyncio import AsyncSession

from src import llm
from src.app.matching.levels import atom_level
from src.app.matching.linking import evidence_block, linkable_evidence, linking_input, verify_links
from src.config.settings import get_settings
from src.db.models import AtomLink, Evidence
from src.db.session import release_connection
from src.llm.backend import Usage
from src.llm.tasks import REQUIREMENT_LINKING
from src.llm.versioning import version_hash
from src.models.atom_linking import AtomLinking, EvidenceLink

# Atoms per call; spike 1.7 measured 15 only (the {1, 15, all} experiment is still open).
LINKING_CHUNK_SIZE = 15


@dataclass(frozen=True)
class AtomNeed:
    text: str  # the spelling sent to the model
    min_years: float  # the most years any requirement of the job asks with this atom
    qualified: bool = False  # some requirement of the job asks a level of it ("advanced")


@dataclass(frozen=True)
class LinkedAtoms:
    links: dict[str, list[EvidenceLink]]  # atom_key -> links; an atom the model skipped is absent
    llm_calls: int
    usage: Usage
    asked: int = 0  # atoms sent to the model; the rest came from the cache or needed no call


def evidence_hash(block: str) -> str:
    """Fingerprint of the evidence exactly as the model reads it."""
    return hashlib.sha256(block.encode()).hexdigest()


async def link_atoms(
    session: AsyncSession,
    user_id: uuid.UUID,
    needs: Mapping[str, AtomNeed],
    evidence: Sequence[Evidence],
    today: date,
) -> LinkedAtoms:
    """Links for every atom key in `needs`: stored, still met, or asked now."""
    items = linkable_evidence(evidence)
    if not items:  # nothing to link to: every atom is missing, no call needed
        return LinkedAtoms({key: [] for key in needs}, llm_calls=0, usage=Usage())
    block = evidence_block(items)
    current = _Key(user_id, version_hash(REQUIREMENT_LINKING, get_settings()), evidence_hash(block))
    by_label = {item.label: item for item in evidence}

    found = await _stored(session, current, list(needs))
    unanswered = {key: need for key, need in needs.items() if key not in found}
    found |= await _still_met(session, current, unanswered, by_label, today)

    to_ask = [key for key in needs if key not in found]
    shown = {item.label for item in items}  # a link to anything else is invented
    await release_connection(session)
    asked = await ask_links(block, [needs[key].text for key in to_ask], shown)
    new = {key: asked.links[index] for index, key in enumerate(to_ask) if index in asked.links}
    await _store(session, current, new, by_label)
    # Another worker may have stored its own answer for the same atom first, and the model does
    # not always answer alike: the stored answer is the one used, or this verdict could say what
    # an explanation read from the cache does not.
    kept = await _stored(session, current, list(new)) if new else {}
    return LinkedAtoms(
        found | kept, llm_calls=asked.llm_calls, usage=asked.usage, asked=len(to_ask)
    )


@dataclass(frozen=True)
class AskedLinks:
    links: dict[int, list[EvidenceLink]]  # by the atom's position; a skipped atom is absent
    llm_calls: int
    usage: Usage


async def ask_links(block: str, atoms: Sequence[str], labels: set[str]) -> AskedLinks:
    """Ask the model for every atom, in chunks, with no cache: the stored path above and the
    matching eval both go through here."""
    starts = range(0, len(atoms), LINKING_CHUNK_SIZE)
    # The calls touch no database session, so they can run at once.
    answers = await asyncio.gather(
        *(_ask(block, list(atoms[start : start + LINKING_CHUNK_SIZE]), labels) for start in starts)
    )
    links: dict[int, list[EvidenceLink]] = {}
    usage = Usage()
    for start, (chunk_links, call_usage) in zip(starts, answers, strict=True):
        usage += call_usage
        links |= {start + index: found for index, found in chunk_links.items()}
    return AskedLinks(links, llm_calls=len(answers), usage=usage)


@dataclass(frozen=True)
class _Key:
    user_id: uuid.UUID
    version_hash: str
    evidence_hash: str


async def _stored(
    session: AsyncSession, key: _Key, atom_keys: list[str]
) -> dict[str, list[EvidenceLink]]:
    rows = await session.execute(
        select(AtomLink.atom_key, AtomLink.links).where(
            AtomLink.user_id == key.user_id,
            AtomLink.version_hash == key.version_hash,
            AtomLink.evidence_hash == key.evidence_hash,
            AtomLink.atom_key.in_(atom_keys),
        )
    )
    return {atom_key: _parse(links) for atom_key, links in rows}


async def _still_met(
    session: AsyncSession,
    key: _Key,
    needs: Mapping[str, AtomNeed],
    by_label: Mapping[str, Evidence],
    today: date,
) -> dict[str, list[EvidenceLink]]:
    """Answers given before the evidence changed that still hold (see the module docstring)."""
    if not needs:
        return {}
    latest = await session.execute(
        select(AtomLink.atom_key, AtomLink.links)
        .where(
            AtomLink.user_id == key.user_id,
            AtomLink.version_hash == key.version_hash,
            AtomLink.atom_key.in_(list(needs)),
        )
        .order_by(AtomLink.atom_key, AtomLink.created_at.desc())
        .ext(distinct_on(AtomLink.atom_key))
    )
    reused: dict[str, list[EvidenceLink]] = {}
    for atom_key, stored in latest:
        unchanged = all(
            (item := by_label.get(link["evidence_id"])) is not None
            and item.active
            and item.content_hash == link["content_hash"]
            for link in stored
        )
        links = _parse(stored)
        if unchanged and _met_as_asked(links, by_label, needs[atom_key], today):
            reused[atom_key] = links
    return reused


def _met_as_asked(
    links: list[EvidenceLink], by_label: Mapping[str, Evidence], need: AtomNeed, today: date
) -> bool:
    """Met for the most demanding requirement of the job: its years and, if any asks one, a
    qualifier (any one: they all lower a mention alike)."""
    qualifier = "asked" if need.qualified else ""
    return atom_level(links, by_label, need.min_years, today, qualifier).level == "met"


async def _ask(
    block: str, atoms: list[str], labels: set[str]
) -> tuple[dict[int, list[EvidenceLink]], Usage]:
    """One call; the answer by the atom's position in `atoms`."""
    text, ids = linking_input(block, atoms)
    result = await llm.run(REQUIREMENT_LINKING.name, text)
    assert isinstance(result.output, AtomLinking)
    verified = verify_links(result.output, list(ids), labels)
    position = {atom_id: index for index, atom_id in enumerate(ids)}
    return {position[atom_id]: links for atom_id, links in verified.links.items()}, result.usage


async def _store(
    session: AsyncSession,
    key: _Key,
    answers: Mapping[str, list[EvidenceLink]],
    by_label: Mapping[str, Evidence],
) -> None:
    if not answers:
        return
    rows = [
        {
            "user_id": key.user_id,
            "atom_key": atom_key,
            "version_hash": key.version_hash,
            "evidence_hash": key.evidence_hash,
            "links": [
                link.model_dump() | {"content_hash": by_label[link.evidence_id].content_hash}
                for link in links
            ],
        }
        for atom_key, links in answers.items()
    ]
    # Two workers may link the same atom at once; the first stored answer stays.
    await session.execute(insert(AtomLink).values(rows).on_conflict_do_nothing())


def _parse(stored: list[dict]) -> list[EvidenceLink]:
    return [
        EvidenceLink(evidence_id=link["evidence_id"], relation=link["relation"]) for link in stored
    ]
