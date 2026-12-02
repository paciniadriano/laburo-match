"""A place from the GeoNames snapshot, as the rest of the system sees it.

A Pydantic model because it is stored inside profile blocks (the areas a person accepts) and
shown in tool results, not only read from `geo_places`.
"""

from pydantic import BaseModel

AREA_CODES = ("ADM1", "ADM2", "ADM3")  # administrative areas: provinces, partidos, comunas


class Place(BaseModel):
    geonameid: int
    name: str
    feature_code: str
    country_code: str
    admin1: str
    admin2: str
    admin3: str
    lat: float
    lon: float
    population: int

    @property
    def is_area(self) -> bool:
        return self.feature_code in AREA_CODES
