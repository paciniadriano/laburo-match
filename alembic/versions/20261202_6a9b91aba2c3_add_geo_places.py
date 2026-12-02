"""add geo places

Revision ID: 6a9b91aba2c3
Revises: e5b9c3d7a1f6
Create Date: 2026-12-02 13:42:34

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "6a9b91aba2c3"
down_revision: str | Sequence[str] | None = "e5b9c3d7a1f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "geo_places",
        sa.Column("geonameid", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("names", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("feature_code", sa.String(), nullable=False),
        sa.Column("country_code", sa.String(), nullable=False),
        sa.Column("admin1", sa.String(), nullable=False),
        sa.Column("admin2", sa.String(), nullable=False),
        sa.Column("admin3", sa.String(), nullable=False),
        sa.Column("lat", sa.Double(), nullable=False),
        sa.Column("lon", sa.Double(), nullable=False),
        sa.Column("population", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("geonameid", name=op.f("pk_geo_places")),
    )
    op.create_index("ix_geo_places_country_code", "geo_places", ["country_code"], unique=False)
    op.create_index(
        "ix_geo_places_names", "geo_places", ["names"], unique=False, postgresql_using="gin"
    )
    op.create_table(
        "geo_snapshot",
        sa.Column("places_sha256", sa.String(), nullable=False),
        sa.Column("places", sa.Integer(), nullable=False),
        sa.Column("loaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("places_sha256", name=op.f("pk_geo_snapshot")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("geo_snapshot")
    op.drop_index("ix_geo_places_names", table_name="geo_places", postgresql_using="gin")
    op.drop_index("ix_geo_places_country_code", table_name="geo_places")
    op.drop_table("geo_places")
