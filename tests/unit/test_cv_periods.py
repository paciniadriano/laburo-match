"""CV dates become intervals; the end month counts in full; ongoing jobs stay open; nonsense
gives no period."""

from datetime import date

import pytest

from src.app.profile.periods import parse_period, present_date

TODAY = date(2026, 11, 28)


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("2019-06", "2022-02", (date(2019, 6, 1), date(2022, 3, 1))),
        ("2021-12", "2022-12", (date(2021, 12, 1), date(2023, 1, 1))),  # December rolls over
        # A bare year is taken at its middle: "2018 - 2020" is two years, not three.
        ("2018", "2020", (date(2018, 7, 1), date(2020, 7, 1))),
        ("2018", "2018", (date(2018, 1, 1), date(2019, 1, 1))),  # same year: the whole year
        ("2013-08", "2015", (date(2013, 8, 1), date(2015, 7, 1))),
        ("2018", "2018-05", (date(2018, 1, 1), date(2018, 6, 1))),
        # Ongoing: an open period. How long it counts is decided when years are computed.
        ("2023", "present", (date(2023, 7, 1), None)),
        ("2022-03", "present", (date(2022, 3, 1), None)),
        ("2022-03", "Present", (date(2022, 3, 1), None)),
        ("2024-01", "2027-06", (date(2024, 1, 1), None)),  # a planned end: still going on
    ],
)
def test_dates_become_intervals(start: str, end: str, expected: tuple[date, date | None]):
    assert parse_period(start, end, TODAY) == expected


@pytest.mark.parametrize(
    ("start", "end"),
    [
        ("", "2016-01"),  # one date only: an education end, no interval
        ("2022-13", "2023-01"),
        ("2022-01", "2022-13"),
        ("2023-01", "2021-01"),  # start after end
        ("2027-01", "present"),  # starts in the future
        ("Mar 2019", "Jul 2026"),  # the model did not normalize
    ],
)
def test_nonsense_gives_no_period(start: str, end: str):
    assert parse_period(start, end, TODAY) is None


def test_present_is_the_saved_date_of_an_older_cv():
    assert present_date(TODAY, date(2014, 2, 6), ["2011-05", "present"]) == date(2014, 2, 6)


def test_present_is_today_without_a_usable_saved_date():
    assert present_date(TODAY, None, ["2011-05"]) == TODAY
    assert present_date(TODAY, date(2027, 1, 1), ["2011-05"]) == TODAY  # saved "in the future"
    # Saved before a date the CV states: impossible, so a placeholder.
    assert present_date(TODAY, date(2000, 1, 1), ["2019-06", "2022-02"]) == TODAY


def test_back_to_back_roles_given_in_years_do_not_overlap():
    earlier = parse_period("2012", "2014", TODAY)
    later = parse_period("2014", "2024", TODAY)

    assert earlier is not None and later is not None and later[1] is not None
    assert earlier[1] == later[0]  # they meet at mid-2014
    assert (later[1] - later[0]).days // 365 == 10
