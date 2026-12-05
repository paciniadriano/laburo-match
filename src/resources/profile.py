"""`profile://me`: the user's profile as they confirmed it, and what their CV shows.

The same summary `build_profile` shows, so a host attaching the resource and a host calling the
tool read the same thing. Reading changes nothing.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile import summary
from src.app.profile.changes import profile_blocks, read_profile
from src.app.profile.store import active_evidence
from src.core import clock
from src.models.build_profile import SavedConstraints, SavedProfile
from src.models.resources import ProfileResource


async def read_profile_resource(session: AsyncSession, user_id: UUID) -> ProfileResource:
    blocks = profile_blocks(await read_profile(session, user_id))  # PROFILE_REQUIRED without one
    rows = await active_evidence(session, user_id)
    today = clock.now().date()
    top_skills, skills_total = summary.skill_lines(rows, today)
    return ProfileResource(
        saved=SavedProfile(
            constraints=SavedConstraints.of(blocks.constraints),
            preferences=blocks.preferences,
            exclusions=blocks.exclusions,
        ),
        writing_style=blocks.writing_style,
        experiences=summary.experience_lines(rows, today),
        top_skills=top_skills,
        skills_total=skills_total,
        education=summary.education_lines(rows),
        languages=summary.language_lines(rows),
    )
