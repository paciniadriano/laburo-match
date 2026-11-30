"""Turn the model's normalized CV dates into intervals that `union_years` can add up.

The model writes "YYYY-MM", "YYYY" or "present"; code does the arithmetic. The end month counts
in full ("Jun 2019 - Feb 2022" is [2019-06-01, 2022-03-01]). A bare year is taken at its middle
(July 1), the unbiased guess when the month is unknown: "2014 - 2024" is ten years, and
back-to-back roles ("2012 - 2014", "2014 - 2024") meet without overlapping; when the middle
leaves no interval ("2018 - 2018") the whole year counts.

A job still going on is an *open* period (end None): "present", or an end the CV plans after
`as_of` ("until June 2027"). How long an open period counts is not decided here: the item
stores until when it was counted (`counted_until`) and years are computed when needed, so a
confirmed ongoing job keeps growing and a correction reaches every skill that rests on it.
`as_of` is what "present" meant: today, or the day an older CV was saved. Anything that does
not parse, or makes no sense (a start after the end or after `as_of`), gives no period: the
item is kept, its years are unknown.
"""

import re
from datetime import date

_MONTH = re.compile(r"(\d{4})-(\d{2})")
_YEAR = re.compile(r"\d{4}")

Period = tuple[date, date | None]  # [start, end): end None while the period is open


def parse_period(start: str, end: str, as_of: date) -> Period | None:
    start, end = start.strip(), end.strip()
    begin = _first_day(start)
    finish = None if end.lower() == "present" else _day_after(end)
    if begin is None or (finish is None and end.lower() != "present"):
        return None
    if finish is not None and finish > as_of:
        finish = None  # a planned end had not happened yet: the job was going on
    # A bare year at its middle, unless that leaves no interval: then the whole year.
    same_bare_year = start == end and _YEAR.fullmatch(start)
    if not same_bare_year:
        if _YEAR.fullmatch(start) and date(begin.year, 7, 1) < (finish or as_of):
            begin = date(begin.year, 7, 1)
        if finish is not None and _YEAR.fullmatch(end) and date(finish.year - 1, 7, 1) > begin:
            finish = date(finish.year - 1, 7, 1)
    if begin >= (finish or as_of):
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
