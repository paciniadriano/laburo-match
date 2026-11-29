from src.config.data.countries import ISO_COUNTRY_CODES
from src.config.data.locations import COUNTRIES, REGIONS


def test_the_list_has_every_iso_3166_1_country():
    assert len(ISO_COUNTRY_CODES) == 249
    assert {"AR", "BR", "GB", "US"} <= ISO_COUNTRY_CODES
    assert "UK" not in ISO_COUNTRY_CODES


def test_every_country_the_posting_tables_know_is_a_valid_code():
    known = set(COUNTRIES).union(*REGIONS.values())

    assert known <= ISO_COUNTRY_CODES
