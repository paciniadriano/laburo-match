"""`build_profile`: the upload link, or what the user's CV says, ready for one review stop.

Read it as the steps of the tool. The CV is normally read when it is uploaded, so this call
only reads what is stored; it calls the model itself only when that reading failed. It never
writes the profile: the user confirms, `update_profile` saves.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile import summary
from src.app.profile.build import build_from_cv
from src.app.profile.changes import profile_blocks, read_profile
from src.app.profile.cv_review import load_cv_review, skill_demand
from src.app.profile.store import (
    active_evidence,
    ensure_profile,
    has_active_cv,
    refresh_completeness,
)
from src.app.profile.suggestions import open_suggestions
from src.config.settings import Settings
from src.core import clock
from src.core.errors import UploadNotConfiguredError
from src.core.security import UPLOAD_LINK_TTL, sign_upload_token, upload_url
from src.models.build_profile import BuildProfileResult
from src.prompts import next_steps

# A file attached to the chat reaches the host as extracted text, never laburo-match: offering
# it sent the user's CV to the wrong place (Claude Desktop session, 2026-12-19).
UPLOAD_HINT = (
    "Give the user this link to upload their CV as a PDF; it works for {minutes} minutes and "
    "only for them. The CV reaches laburo-match only through this link: a file attached to the "
    "chat never does, so never offer that. When they say it is uploaded, call build_profile "
    "again."
)

# Said with the profile, where the host reads `about` and compares one CV's reading with the
# last: there it offered to pass the "about me" as feedback and advised adding to the CV what a
# new reading lacked (Claude Desktop, 2026-12-20).
_ABOUT_AND_FIT = (
    f"{next_steps.ABOUT_ME_FIELD}. {next_steps.ABOUT_ME_USE}. On what the CV shows or a new "
    f"reading lacks: {next_steps.FIT_FROM_CV}."
)

READY_HINT = (
    "Show this summary briefly, then ask all the questions in one message. Save nothing yet: "
    "when the user answers, call update_profile with their answers, show its preview, and "
    "apply it only after they confirm. Evidence labels (E1...) are for you to refer to items in "
    'update_profile; never show them to the user: name the item ("your job at Acme"). '
    f"{next_steps.ALL_SKILLS}; {next_steps.SKILLS_BY_ITEM}; {next_steps.WRITING_STYLE}. "
    f"{_ABOUT_AND_FIT}"
)


COMPLETE_HINT = (
    "The profile is complete. Show what is saved (`saved`) and the summary briefly, and ask "
    "whether they want to change anything. If they do, call update_profile with their words, "
    "show its preview, and apply it only after they confirm. Never present the CV as a source "
    "of pending suggestions: what is saved is what they decided. "
    f"{next_steps.ALL_SKILLS}; {next_steps.SKILLS_BY_ITEM}; {next_steps.WRITING_STYLE}. "
    f"{_ABOUT_AND_FIT}"
)


_CV_REVIEW_HINT = (
    " When the user asks how to improve their CV, or after the profile part, show cv_review: "
    "changes to their base CV, each with its advice, as a list; the words in `told` are "
    f"theirs, for writing a line when they ask; {next_steps.EMPTY_CV_REVIEW}."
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
    today = clock.now().date()
    experiences = summary.experience_lines(rows, today)
    top_skills, skill_names = summary.skill_lines(rows, await skill_demand(session, user_id))
    languages = summary.language_lines(rows)
    education = summary.education_lines(rows)
    projects = summary.project_lines(rows)
    vague = summary.vague_mentions(rows)
    blocks = profile_blocks(await read_profile(session, user_id))
    questions = summary.review_questions(
        experiences,
        languages,
        education,
        vague,
        inferred,
        missing,
        has_about=bool(summary.about_text(rows)),
        has_min_seniority=blocks.exclusions.min_seniority is not None,
    )

    # 5. What to change in the base CV, counted over the open jobs: nothing before a search,
    #    and nothing while the profile is incomplete, since no verdict is current then.
    review = [] if missing else await load_cv_review(session, user_id)
    hint = READY_HINT if missing or questions else COMPLETE_HINT
    return BuildProfileResult(
        status="ready",
        experiences=experiences,
        top_skills=top_skills,
        skill_names=skill_names,
        skills_total=len(skill_names),
        projects=projects,
        about=summary.about_text(rows),
        education=education,
        certifications=summary.certification_lines(rows),
        other=summary.other_lines(rows),
        languages=languages,
        vague_mentions=vague,
        saved=summary.saved_profile(blocks),
        suggested=open_suggestions(inferred, blocks.constraints, blocks.preferences),
        missing_required_fields=missing,
        questions=questions,
        items_dropped=inferred.dropped_unverified + inferred.dropped_personal,
        cv_review=review,
        next_step_hint=hint + (_CV_REVIEW_HINT if review else ""),
    )


def _upload_link(settings: Settings, user_id: UUID) -> BuildProfileResult:
    secret = settings.upload_signing_secret.get_secret_value()
    if (
        not secret
    ):  # production refuses to start like this; locally it is only a missing `.env` line
        raise UploadNotConfiguredError()
    token = sign_upload_token(user_id, secret, clock.now())
    minutes = int(UPLOAD_LINK_TTL.total_seconds() // 60)
    return BuildProfileResult(
        status="upload_needed",
        upload_url=upload_url(settings.public_base_url, token),
        upload_link_minutes=minutes,
        next_step_hint=UPLOAD_HINT.format(minutes=minutes),
    )
