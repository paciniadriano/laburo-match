"""`profile://me`: the user's profile as they confirmed it, and what their CV shows.

The same summary `build_profile` shows, so a host attaching the resource and a host calling the
tool read the same thing. Reading changes nothing.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile import summary
from src.app.profile.changes import profile_blocks, read_profile
from src.app.profile.cv_review import skill_demand
from src.app.profile.store import active_evidence
from src.core import clock
from src.models.resources import ProfileResource


async def read_profile_resource(session: AsyncSession, user_id: UUID) -> ProfileResource:
    blocks = profile_blocks(await read_profile(session, user_id))  # PROFILE_REQUIRED without one
    rows = await active_evidence(session, user_id)
    today = clock.now().date()
    top_skills, skill_names = summary.skill_lines(rows, await skill_demand(session, user_id))
    return ProfileResource(
        saved=summary.saved_profile(blocks),
        experiences=summary.experience_lines(rows, today),
        top_skills=top_skills,
        skill_names=skill_names,
        skills_total=len(skill_names),
        projects=summary.project_lines(rows),
        about=summary.about_text(rows),
        education=summary.education_lines(rows),
        certifications=summary.certification_lines(rows),
        other=summary.other_lines(rows),
        languages=summary.language_lines(rows),
    )
