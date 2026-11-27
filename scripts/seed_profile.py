"""Seed the sample profile into the dev database: `make seed`."""

import asyncio
import json
from pathlib import Path

from src.app.profile.seed import seed_sample_profile
from src.config.settings import get_settings
from src.db.session import make_engine, make_session_factory

SAMPLES = Path(__file__).resolve().parents[1] / "data" / "samples"


async def main() -> None:
    # Read before any await: nothing else is running yet.
    sample = json.loads((SAMPLES / "sample_evidence.json").read_text())
    cv_pdf = (SAMPLES / "sample_cv.pdf").read_bytes()
    settings = get_settings()
    engine = make_engine(settings.database_url)
    try:
        async with make_session_factory(engine)() as session:
            result = await seed_sample_profile(session, sample, cv_pdf, settings.job_max_age_days)
            await session.commit()
    finally:
        await engine.dispose()
    print(
        f"Seeded user 'local': {result.evidence_seeded} evidence items "
        f"({result.languages_skipped} language items skipped until task 3.4)."
    )


if __name__ == "__main__":
    asyncio.run(main())
