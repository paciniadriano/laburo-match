"""Read the user's active CV with the LLM once, and store what code verified as evidence.

The result is cached on the CV row: while `profile_build_version` equals the task's version
hash, the same CV is never sent to the model again. Changing the prompt, schema, model or its
parameters changes the hash, so the next call reads the CV again.
"""

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src import llm
from src.app.profile.cv_verify import EvidenceDraft, verify_cv_draft
from src.app.profile.evidence import content_hash, union_years
from src.config.constants import CV_TEXT_MAX_CHARS
from src.config.settings import get_settings
from src.core import clock
from src.core.text import normalize_name
from src.db.models import CvFile, Evidence
from src.llm.backend import Usage
from src.llm.tasks import PROFILE_BUILD
from src.llm.versioning import version_hash
from src.models.cv_profile import CvInferredFields, CvProfileDraft

_LABEL = re.compile(r"E(\d+)")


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

    current_version = version_hash(PROFILE_BUILD, get_settings())
    if cv.profile_build_version == current_version and cv.profile_build is not None:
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
    next_number = await _next_label_number(session, user_id)
    session.add_all(
        _evidence_row(user_id, cv_file_id, f"E{next_number + i}", item)
        for i, item in enumerate(items)
    )


async def _next_label_number(session: AsyncSession, user_id: UUID) -> int:
    labels = await session.scalars(select(Evidence.label).where(Evidence.user_id == user_id))
    numbers = [int(match[1]) for label in labels if (match := _LABEL.fullmatch(label))]
    return max(numbers, default=0) + 1


def _evidence_row(user_id: UUID, cv_file_id: UUID, label: str, item: EvidenceDraft) -> Evidence:
    periods = [[start.isoformat(), end.isoformat()] for start, end in item.periods]
    return Evidence(
        user_id=user_id,
        label=label,
        kind=item.kind,
        name=item.name,
        normalized_name=normalize_name(item.name),
        periods=periods,
        years=union_years(periods) if periods else None,
        quote=item.quote,
        strength=item.strength,
        source="cv",
        content_hash=content_hash(
            kind=item.kind,
            name=item.name,
            strength=item.strength,
            periods=periods,
            quote=item.quote,
        ),
        active=True,
        language=item.language,
        cefr=item.cefr,
        level_source=item.level_source,
        education_level=item.education_level,
        education_status=item.education_status,
        cv_file_id=cv_file_id,
    )
