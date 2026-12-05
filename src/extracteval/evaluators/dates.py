"""Date parsing shared by the evaluators. Ambiguity is explicit, never guessed.

parse_date_candidates('03/04/2026') returns BOTH readings (3 Apr and 4 Mar), so
callers decide what ambiguity means for them instead of silently picking one.
"""
from __future__ import annotations

import re
from datetime import date

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MONTH_ALT = "|".join(m.capitalize() for m in MONTHS)

_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_NUMERIC = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$")
_TEXT = re.compile(rf"^(\d{{1,2}}) ({_MONTH_ALT})[a-z]* (\d{{4}})$")

_ISO_IN_TEXT = re.compile(r"(?<![\d-])(\d{4})-(\d{2})-(\d{2})(?![\d-])")
_NUMERIC_IN_TEXT = re.compile(r"(?<![\d/.-])(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})(?![\d/.-])")
_TEXT_IN_TEXT = re.compile(rf"(?<!\d)(\d{{1,2}}) ({_MONTH_ALT})[a-z]* (\d{{4}})(?!\d)")


def _make(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def is_iso_date(text) -> bool:
    return isinstance(text, str) and _ISO.match(text) is not None and parse_date_candidates(text) != []


def parse_date_candidates(text) -> list[date]:
    """All valid readings of a date string: ISO and '7 Jul 2026' give one, 'dd/mm' vs 'mm/dd' may give two."""
    if not isinstance(text, str):
        return []
    text = text.strip()
    m = _ISO.match(text)
    if m:
        d = _make(int(m[1]), int(m[2]), int(m[3]))
        return [d] if d else []
    m = _TEXT.match(text)
    if m:
        d = _make(int(m[3]), MONTHS.index(m[2].lower()) + 1, int(m[1]))
        return [d] if d else []
    m = _NUMERIC.match(text)
    if m:
        a, b, year = int(m[1]), int(m[2]), int(m[3])
        readings = [_make(year, b, a), _make(year, a, b)]  # day-first, then month-first
        out: list[date] = []
        for d in readings:
            if d and d not in out:
                out.append(d)
        return out
    return []


def find_dates_in_text(text: str) -> list[tuple[str, list[date]]]:
    """Every date-looking span in free text with its valid readings (ambiguous spans have two)."""
    found: list[tuple[str, list[date]]] = []
    for pattern in (_ISO_IN_TEXT, _TEXT_IN_TEXT, _NUMERIC_IN_TEXT):
        for m in pattern.finditer(text):
            candidates = parse_date_candidates(m.group(0))
            if candidates:
                found.append((m.group(0), candidates))
    return found
