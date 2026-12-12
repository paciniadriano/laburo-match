"""Read the user's active CV with the LLM once, and store what code verified as evidence.

A stored reading is kept, whatever prompt or model produced it: once the user has reviewed
and corrected it, it is their profile, not a cache that can be recomputed. A new CV is read
(it is a new row), and a reading that failed is retried. `profile_build_version` records which
prompt, schema and model produced the reading, for audit only.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src import llm
from src.app.profile.cv_verify import EvidenceDraft, verify_cv_draft
from src.app.profile.evidence import content_hash, rehash
from src.app.profile.store import bump_profile_version, next_label_number
from src.app.profile.told_support import repoint, successor
from src.config.constants import CV_TEXT_MAX_CHARS
from src.core import clock
from src.core.text import normalize_name
from src.db.models import CvFile, Evidence
from src.llm.backend import Usage
from src.llm.tasks import PROFILE_BUILD
from src.models.cv_profile import CvInferredFields, CvProfileDraft


@dataclass(frozen=True)
class CvBuild:
    cv_file_id: UUID
    inferred: CvInferredFields
    evidence_stored: int  # 0 when it came from the cache
    from_cache: bool
    usage: Usage  # zero when it came from the cache


async def build_from_cv(session: AsyncSession, user_id: UUID) -> CvBuild | None:
    """The verified reading of the active CV; None when the user has no CV. The caller commits.

    The CV row stays locked until the caller commits, so a second call for the same user
    waits, then finds the stored result instead of paying for the model again.
    """
    cv = await session.scalar(
        select(CvFile)
        .where(CvFile.user_id == user_id, CvFile.active)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if cv is None:
        return None

    if cv.profile_build is not None:  # read before: never again, so nothing confirmed is lost
        inferred = CvInferredFields.model_validate(cv.profile_build)
        return CvBuild(cv.id, inferred, evidence_stored=0, from_cache=True, usage=Usage())

    # The quotes are checked against exactly the text the model read.
    text = cv.extracted_text[:CV_TEXT_MAX_CHARS]
    result = await llm.run(PROFILE_BUILD.name, text)
    assert isinstance(result.output, CvProfileDraft)
    verified = verify_cv_draft(
        result.output, text, today=clock.now().date(), document_date=cv.document_date
    )

    await _replace_cv_evidence(session, user_id, cv.id, verified.evidence)
    await bump_profile_version(session, user_id)
    cv.profile_build_version = result.version_hash
    cv.profile_build = verified.inferred.model_dump(mode="json")
    await session.flush()
    return CvBuild(
        cv.id,
        verified.inferred,
        evidence_stored=len(verified.evidence),
        from_cache=False,
        usage=result.usage,
    )


async def _replace_cv_evidence(
    session: AsyncSession, user_id: UUID, cv_file_id: UUID, items: list[EvidenceDraft]
) -> None:
    """Deactivate what an earlier reading of this CV stored, then store the new reading.

    Old rows are kept inactive, not deleted: their labels stay taken, so a label never names
    two different items (a cached link to E7 can never point at something new).
    """
    await session.execute(
        update(Evidence)
        .where(Evidence.cv_file_id == cv_file_id, Evidence.active)
        .values(active=False)
    )
    next_number = await next_label_number(session, user_id)
    numbered = [(f"E{next_number + i}", item) for i, item in enumerate(items)]
    # A skill names the items it rests on by ref; stored, they are named by label.
    label_of = {item.ref: label for label, item in numbered if item.ref}
    fresh = [_evidence_row(user_id, cv_file_id, label, item, label_of) for label, item in numbered]
    session.add_all(fresh)
    await session.flush()
    await _repoint_told_items(session, user_id, fresh)


async def _repoint_told_items(session: AsyncSession, user_id: UUID, fresh: list[Evidence]) -> None:
    """What the user told keeps resting on their jobs: see `told_support`."""
    told = list(
        await session.scalars(
            select(Evidence).where(
                Evidence.user_id == user_id, Evidence.source == "user", Evidence.active
            )
        )
    )
    active_labels = set(
        await session.scalars(
            select(Evidence.label).where(Evidence.user_id == user_id, Evidence.active)
        )
    )
    dead = {label for item in told for label in item.based_on if label not in active_labels}
    if not dead:
        return
    old_rows = await session.scalars(
        select(Evidence).where(Evidence.user_id == user_id, Evidence.label.in_(dead))
    )
    moves = {row.label: successor(row, fresh) for row in old_rows}
    for item in told:
        if repoint(item, moves, active_labels):
            rehash(item)


def _evidence_row(
    user_id: UUID, cv_file_id: UUID, label: str, item: EvidenceDraft, label_of: dict[str, str]
) -> Evidence:
    periods = [[start.isoformat(), end.isoformat() if end else None] for start, end in item.periods]
    based_on = [label_of[ref] for ref in item.based_on if ref in label_of]
    return Evidence(
        user_id=user_id,
        label=label,
        kind=item.kind,
        name=item.name,
        normalized_name=normalize_name(item.name),
        periods=periods,
        based_on=based_on,
        counted_until=item.counted_until,
        quote=item.quote,
        strength=item.strength,
        source="cv",
        content_hash=content_hash(
            kind=item.kind,
            name=item.name,
            strength=item.strength,
            periods=periods,
            quote=item.quote,
            based_on=based_on,
            counted_until=item.counted_until,
            cefr=item.cefr,
            education_level=item.education_level,
            education_status=item.education_status,
        ),
        active=True,
        language=item.language,
        cefr=item.cefr,
        level_source=item.level_source,
        education_level=item.education_level,
        education_status=item.education_status,
        cv_file_id=cv_file_id,
    )
