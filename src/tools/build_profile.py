"""`build_profile`: the upload link, or what the user's CV says, ready for one review stop.

Read it as the steps of the tool. The CV is normally read when it is uploaded, so this call
only reads what is stored; it calls the model itself only when that reading failed or the
prompt changed since. It never writes the profile: the user confirms, `update_profile` saves.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile import summary
from src.app.profile.build import build_from_cv
from src.app.profile.store import (
    active_evidence,
    ensure_profile,
    has_active_cv,
    refresh_completeness,
)
from src.config.settings import Settings
from src.core import clock
from src.core.security import UPLOAD_LINK_TTL, sign_upload_token, upload_url
from src.models.build_profile import BuildProfileResult

UPLOAD_HINT = (
    "Give the user this link to upload their CV as a PDF; it works for {minutes} minutes and "
    "only for them. When they say it is uploaded, call build_profile again."
)
READY_HINT = (
    "Show this summary briefly, then ask all the questions in one message. Save nothing yet: "
    "when the user answers, call update_profile with their answers, show its preview, and "
    "apply it only after they confirm. Evidence labels (E1...) are how to refer to items."
)


async def build_profile_tool(
    session: AsyncSession, settings: Settings, user_id: UUID, new_upload_link: bool = False
) -> BuildProfileResult:
    # 1. A first-time user gets a profile row, so completeness can be tracked from the start.
    await ensure_profile(session, user_id)

    # 2. No CV yet, or the user wants to replace it: hand out a link only they can use.
    if new_upload_link or not await has_active_cv(session, user_id):
        return _upload_link(settings, user_id)

    # 3. The stored reading of the CV (read at upload; read now only if that failed).
    built = await build_from_cv(session, user_id)
    if built is None:  # the CV was replaced between step 2 and here
        return _upload_link(settings, user_id)

    # 4. Shape what the CV says into one review, with every question gathered.
    rows = await active_evidence(session, user_id)
    inferred = built.inferred
    missing = await refresh_completeness(session, user_id)
    experiences = summary.experience_lines(rows, inferred.counted_until)
    top_skills, skills_total = summary.skill_lines(rows)
    languages = summary.language_lines(rows)
    vague = summary.vague_mentions(rows)
    return BuildProfileResult(
        status="ready",
        experiences=experiences,
        top_skills=top_skills,
        skills_total=skills_total,
        education=summary.education_lines(rows),
        languages=languages,
        vague_mentions=vague,
        suggested=summary.suggested_fields(inferred),
        missing_required_fields=missing,
        questions=summary.review_questions(experiences, languages, vague, inferred, missing),
        items_dropped=inferred.dropped_unverified + inferred.dropped_personal,
        next_step_hint=READY_HINT,
    )


def _upload_link(settings: Settings, user_id: UUID) -> BuildProfileResult:
    token = sign_upload_token(
        user_id, settings.upload_signing_secret.get_secret_value(), clock.now()
    )
    minutes = int(UPLOAD_LINK_TTL.total_seconds() // 60)
    return BuildProfileResult(
        status="upload_needed",
        upload_url=upload_url(settings.public_base_url, token),
        upload_link_minutes=minutes,
        next_step_hint=UPLOAD_HINT.format(minutes=minutes),
    )
