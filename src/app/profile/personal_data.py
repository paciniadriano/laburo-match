"""Recognize personal identifiers that must never be stored as evidence.

The prompt already forbids them; this is the guarantee, because a prompt is only a request.
CVs carry the birth date, national ID, phone, email and street address next to the evidence,
and a quote copied from the wrong line would store them. The patterns follow what real CVs
contain: "DNI 12.345.678", "(011) 5555 0100", "Fecha de nacimiento: 3 de mayo de 1990".
Ranges of years ("2019 - 2021") and month-year dates are CV periods, not identifiers.
"""

import re

_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
# Digits joined by the separators phones and IDs use. En dashes are left out on purpose:
# CVs write periods with them.
_DIGIT_RUN = re.compile(r"\+?\(?\d[\d\s().\-/]*\d")
_MIN_ID_DIGITS = 7
_YEAR = re.compile(r"(19|20)\d\d")
# Day, month and year with one separator: a lone full date is how a birth date is written.
_FULL_DATE = re.compile(r"\b(\d{1,2})([/.\-])(\d{1,2})\2(?:19|20)?\d\d\b")
# Two full dates joined by a dash are a period ("01/03/10-15/08/2012: Example S.A."), which
# some CVs write to the day; they are removed before looking for a lone date.
_ANY_FULL_DATE = r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}"
_FULL_DATE_RANGE = re.compile(rf"{_ANY_FULL_DATE}\s*[-–—]\s*{_ANY_FULL_DATE}")
_MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december|"
    "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|"
    "noviembre|diciembre|janeiro|fevereiro|março|maio|junho|julho|setembro|outubro|"
    "novembro|dezembro"
)
_DATE_IN_WORDS = re.compile(
    rf"\b\d{{1,2}}\s+(de\s+)?({_MONTHS})\s+(de\s+)?(19|20)\d\d\b"
    rf"|\b({_MONTHS})\s+\d{{1,2}},?\s+(19|20)\d\d\b",
    re.IGNORECASE,
)
# Labels that only ever introduce an identifier. "Phone" or "teléfono" are not here: they also
# appear in real experience ("phone support"); address and age words count only as a label
# ("Address:", "Edad:"), since "IP address" is experience too. Marital status and age are not
# identifiers but are never evidence either.
_LABELS = re.compile(
    r"\b(date of birth|birth ?date|born on|dob|nacimiento|nacido el|nascimento|dni|cuil|cuit|"
    r"passport|pasaporte|passaporte|cpf|ssn|social security|estado civil|marital status|"
    r"lugar de nacimiento|place of birth)\b"
    r"|\b(address|dirección|direccion|domicilio|endereço|edad|age)\s*:",
    re.IGNORECASE,
)


def looks_personal(text: str) -> bool:
    without_periods = _FULL_DATE_RANGE.sub(" ", text)
    return bool(
        _EMAIL.search(text)
        or any(_is_day_and_month(m) for m in _FULL_DATE.finditer(without_periods))
        or _DATE_IN_WORDS.search(text)
        or _LABELS.search(text)
        or any(_is_identifier(run) for run in _DIGIT_RUN.findall(without_periods))
    )


def _is_day_and_month(match: re.Match[str]) -> bool:
    """ "14/03/1993" or "03/14/1993" is a date; "2.0.14" is a version number."""
    first, second = int(match.group(1)), int(match.group(3))
    return 1 <= first <= 31 and 1 <= second <= 31 and min(first, second) <= 12


def _is_identifier(run: str) -> bool:
    """Seven digits or more that are not just years and months, like "03/2015 - 07/2025"."""
    groups = re.findall(r"\d+", run)
    if sum(len(group) for group in groups) < _MIN_ID_DIGITS:
        return False
    return not all(_YEAR.fullmatch(group) or len(group) <= 2 for group in groups)


def strip_street(location: str) -> str:
    """Keep the parts of a location without digits: "Buenos Aires, 1000 A" -> "Buenos Aires".

    Only the city, region and country are needed, and a street number or postal code would
    pin down where the person lives.
    """
    parts = [part.strip() for part in location.split(",")]
    return ", ".join(part for part in parts if part and not any(c.isdigit() for c in part))
