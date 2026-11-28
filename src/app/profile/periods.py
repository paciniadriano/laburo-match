"""Turn the model's normalized CV dates into intervals that `union_years` can add up.

The model writes "YYYY-MM", "YYYY" or "present"; code does the arithmetic. The end month counts
in full ("Jun 2019 - Feb 2022" is [2019-06-01, 2022-03-01]). A bare year is taken at its middle
(July 1), the unbiased guess when the month is unknown: "2014 - 2024" is ten years, and
back-to-back roles ("2012 - 2014", "2014 - 2024") meet without overlapping; when the middle
leaves no interval ("2018 - 2018") the whole year counts. "present" is `as_of`: today, or the
day an older CV was saved, since its "present" meant then. Anything that does not parse, or
makes no sense (a start after the end or after `as_of`), gives no period: the item is kept,
its years are unknown.
"""

import re
from datetime import date

_MONTH = re.compile(r"(\d{4})-(\d{2})")
_YEAR = re.compile(r"\d{4}")


def parse_period(start: str, end: str, as_of: date) -> tuple[date, date] | None:
    start, end = start.strip(), end.strip()
    begin = _first_day(start)
    finish = as_of if end.lower() == "present" else _day_after(end)
    if begin is None or finish is None:
        return None
    # A bare year at its middle, unless that leaves no interval: then the whole year.
    same_bare_year = start == end and _YEAR.fullmatch(start)
    if not same_bare_year:
        if _YEAR.fullmatch(start) and date(begin.year, 7, 1) < finish:
            begin = date(begin.year, 7, 1)
        if _YEAR.fullmatch(end) and date(finish.year - 1, 7, 1) > begin:
            finish = date(finish.year - 1, 7, 1)
    finish = min(finish, as_of)  # a planned end date had not happened yet
    if begin >= finish:
        return None
    return begin, finish


def _first_day(value: str) -> date | None:
    if month := _MONTH.fullmatch(value):
        return _safe_date(int(month[1]), int(month[2]))
    if _YEAR.fullmatch(value):
        return date(int(value), 1, 1)
    return None


def _day_after(value: str) -> date | None:
    """The first day after the period that `value` names: the end month or year counts."""
    if month := _MONTH.fullmatch(value):
        year, number = int(month[1]), int(month[2])
        if not 1 <= number <= 12:
            return None
        return _safe_date(year + number // 12, number % 12 + 1)
    if _YEAR.fullmatch(value):
        return date(int(value) + 1, 1, 1)
    return None


def _safe_date(year: int, month: int) -> date | None:
    try:
        return date(year, month, 1)
    except ValueError:  # "2022-13"
        return None


def present_date(today: date, document_date: date | None, stated: list[str]) -> date:
    """What "present" means in a CV: the day it was saved if that is earlier than today.

    A saved date earlier than a date the CV itself states is impossible, so it is a placeholder
    some PDF tools write ("2000-01-01" for reproducible builds) and is ignored. `stated` are
    the model's normalized start and end dates; "present" and unparseable values are skipped.
    """
    if document_date is None or document_date >= today:
        return today
    latest = max((d for value in stated if (d := _first_day(value.strip()))), default=None)
    if latest is not None and latest > document_date:
        return today
    return document_date
