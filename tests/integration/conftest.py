"""Fixtures shared by integration tests."""

from pathlib import Path

import pytest
from sqlalchemy import delete, insert
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.geo.load import names_of
from src.app.geo.snapshot import PLACES_FILE, read_places
from src.db.models import GeoPlace

# A small real subset of the GeoNames snapshot: tests never load the full one.
GEONAMES_SUBSET = Path(__file__).resolve().parents[2] / "fixtures" / "geonames"


@pytest.fixture
async def places(session: AsyncSession) -> AsyncSession:
    """The session holding exactly the subset's places (rolled back with the test). Startup
    tests commit places to the test database, so whatever is there is removed first."""
    await session.execute(delete(GeoPlace))
    rows = [
        {
            "geonameid": row.geonameid,
            "name": row.name,
            "names": names_of(row),
            "feature_code": row.feature_code,
            "country_code": row.country_code,
            "admin1": row.admin1,
            "admin2": row.admin2,
            "admin3": row.admin3,
            "lat": row.lat,
            "lon": row.lon,
            "population": row.population,
        }
        for row in read_places(GEONAMES_SUBSET / PLACES_FILE)
    ]
    await session.execute(insert(GeoPlace), rows)
    return session
