"""Places from the pinned GeoNames snapshot: shared reference data, no personal data.

Loaded at container start (`app/geo/load.py`), never written by a request.
"""

from datetime import datetime

from sqlalchemy import BigInteger, Index, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from src.db.base import Base


class GeoPlace(Base):
    """One city, town, neighbourhood or administrative area.

    `names` holds every name folded (`core.text.fold`): the official one, the ASCII one and the
    Latin-script alternates, so "CABA", "Capital Federal" and "Buenos Aires" find the same row
    through one GIN index. The admin codes nest like a path (country / admin1 / admin2 /
    admin3) and decide containment: Bernal has the codes of Partido de Quilmes.
    """

    __tablename__ = "geo_places"
    __table_args__ = (
        Index("ix_geo_places_names", "names", postgresql_using="gin"),
        Index("ix_geo_places_country_code", "country_code"),
    )

    geonameid: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str]
    names: Mapped[list[str]] = mapped_column(ARRAY(Text))
    feature_code: Mapped[str]  # PPL, PPLX (neighbourhood), PPLC (capital), ADM1-3 (areas)...
    country_code: Mapped[str]  # ISO 3166-1 alpha-2
    admin1: Mapped[str]
    admin2: Mapped[str]
    admin3: Mapped[str]
    lat: Mapped[float]
    lon: Mapped[float]
    population: Mapped[int] = mapped_column(BigInteger)


class GeoSnapshot(Base):
    """Which snapshot `geo_places` holds: one row, the hash of the file it was loaded from and
    the version of the loader that read it."""

    __tablename__ = "geo_snapshot"

    places_sha256: Mapped[str] = mapped_column(primary_key=True)
    loader_version: Mapped[int] = mapped_column(default=1, server_default="1")
    places: Mapped[int]
    loaded_at: Mapped[datetime]
