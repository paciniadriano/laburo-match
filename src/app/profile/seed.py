"""Seed the fictional sample profile (dev and demo only; never real data).

Everything is an upsert (`INSERT ... ON CONFLICT DO UPDATE`): the database decides whether a row
exists, atomically, so running the seed twice never duplicates anything and picks up edits made
to the sample file. The sample CV goes through the same intake as an upload, so `is_complete` is
computed, never set by hand. It seeds the `local` user, which is also the user of a local real
profile: seeding replaces that profile and its CV.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.profile.cv.intake import store_cv
from src.app.profile.evidence import content_hash
from src.config.data.levels import certificate_level
from src.core.text import normalize_name
from src.db.models import CvFile, Evidence, Profile, User
from src.models.cv_profile import CvInferredFields
from src.models.profile import Constraints, Exclusions, Preferences

LOCAL_USER = "local"
# The sample evidence is a hand-made reading of the sample CV: it is stored as the CV's reading
# (marked "seed"), so `build_profile` never sends the sample CV to the model and never replaces
# the hand-made items.
SEED_READING_VERSION = "seed"
# The sample file names its languages in English; the table stores ISO 639-1 codes.
_SAMPLE_LANGUAGES = {"Spanish": "es", "English": "en", "Portuguese": "pt"}


@dataclass(frozen=True)
class SeedResult:
    user_id: Any
    evidence_seeded: int


def sample_evidence_row(user_id: Any, cv_file_id: Any, item: dict[str, Any]) -> dict[str, Any]:
    """One sample item as an `evidence` row. Its ongoing job counts as confirmed
    (`counted_until` NULL): the sample is a profile that has been through its review stop. The
    matching eval builds its evidence with this same function."""
    periods = item.get("periods", [])
    based_on = item.get("based_on", [])
    quote = item.get("note", "")
    return {
        "user_id": user_id,
        "label": item["id"],
        "kind": item["kind"],
        "name": item["name"],
        "normalized_name": normalize_name(item["name"]),
        "periods": periods,
        "based_on": based_on,
        "counted_until": None,
        "quote": quote,
        "strength": item["strength"],
        "source": "cv",
        "content_hash": content_hash(
            kind=item["kind"],
            name=item["name"],
            strength=item["strength"],
            periods=periods,
            quote=quote,
            based_on=based_on,
            cefr=_language_fields(item).get("cefr"),
            education_level=item.get("education_level"),
            education_status=item.get("education_status"),
        ),
        "active": True,
        "cv_file_id": cv_file_id,
        "education_level": item.get("education_level"),
        "education_status": item.get("education_status"),
        **_language_fields(item),
    }


def _sample_reading(sample: dict[str, Any]) -> CvInferredFields:
    """What a reading of the sample CV suggests, as `profile_build` would store it."""
    return CvInferredFields(
        cv_language="en",
        suggested_target_roles=["Senior Frontend Engineer", "Frontend Engineer"],
        suggested_seniority="senior",
        stated_location="Rosario, Santa Fe, Argentina",
        stated_citizenships=["AR", "IT"],
        counted_until=date.fromisoformat(sample["as_of"]),
        dropped_unverified=0,
        dropped_personal=0,
    )


def _language_fields(item: dict[str, Any]) -> dict[str, Any]:
    """CEFR level and its source, the way a CV reading would store them.

    "native" is C2 as the person states it; a certificate goes through the same table as a
    real CV, so the seeded English level comes from "Cambridge C1 Advanced".
    """
    if item["kind"] != "language":
        return {"language": None, "cefr": None, "level_source": None}
    if item["level_source"] == "certificate":
        return {
            "language": _SAMPLE_LANGUAGES[item["name"]],
            "cefr": certificate_level(item.get("note", "")),
            "level_source": "certificate",
        }
    return {
        "language": _SAMPLE_LANGUAGES[item["name"]],
        "cefr": "C2" if item["cefr"] == "native" else item["cefr"],
        "level_source": "self_assessed",
    }


async def seed_sample_profile(
    session: AsyncSession, sample: dict[str, Any], cv_pdf: bytes, max_job_age_days: int
) -> SeedResult:
    """`sample` and `cv_pdf` come from the sample files: the caller reads the disk."""

    # The upsert returns the id whether the row was just created or already existed.
    users = insert(User).values(external_id=LOCAL_USER)
    user_id: UUID = (
        await session.execute(
            users.on_conflict_do_update(
                index_elements=["external_id"], set_={"external_id": users.excluded.external_id}
            ).returning(User.id)
        )
    ).scalar_one()

    profile = {
        "user_id": user_id,
        "constraints": Constraints(
            country="AR",
            citizenships=["AR"],
            work_authorizations=["AR"],
            accepted_modalities=["remote"],
        ).model_dump(mode="json"),
        "preferences": Preferences(
            target_roles=["Frontend Engineer", "Full-Stack Developer"]
        ).model_dump(mode="json"),
        "exclusions": Exclusions(max_job_age_days=max_job_age_days).model_dump(mode="json"),
    }
    profiles = insert(Profile).values(**profile)
    await session.execute(
        profiles.on_conflict_do_update(
            index_elements=["user_id"],
            set_={key: profiles.excluded[key] for key in profile if key != "user_id"},
        )
    )

    # The CV goes in after the profile, so the completeness it computes sees the constraints.
    cv = await store_cv(session, user_id, cv_pdf)
    await session.execute(
        update(CvFile)
        .where(CvFile.id == cv.cv_file_id)
        .values(
            profile_build_version=SEED_READING_VERSION,
            profile_build=_sample_reading(sample).model_dump(mode="json"),
        )
    )

    rows = [sample_evidence_row(user_id, cv.cv_file_id, item) for item in sample["evidence"]]
    evidence = insert(Evidence)
    await session.execute(
        evidence.on_conflict_do_update(
            index_elements=["user_id", "label"],
            set_={
                key: evidence.excluded[key] for key in rows[0] if key not in ("user_id", "label")
            },
        ),
        rows,
    )
    return SeedResult(user_id=user_id, evidence_seeded=len(rows))
