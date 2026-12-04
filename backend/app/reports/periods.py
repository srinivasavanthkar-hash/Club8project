"""Report periods: quick choices on the Indian financial year (April to March), and the dashboard's period switch.

All pure functions of a business date, so tests pass the fixed date and never read the calendar.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

Preset = Literal["this_month", "last_month", "this_quarter", "this_half", "this_fy", "last_fy", "custom"]
PRESETS: dict[str, str] = {
    "this_month": "This month",
    "last_month": "Last month",
    "this_quarter": "This quarter",
    "this_half": "This half-year",
    "this_fy": "This financial year",
    "last_fy": "Last financial year",
    "custom": "Custom",
}
PerformancePeriod = Literal["MONTH", "HALF", "YEAR"]
DASH = "–"  # noqa: RUF001 - the en dash in labels such as "Apr to Sep" is intended


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    label: str


def _month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def add_months(y: int, m: int, n: int) -> tuple[int, int]:
    yy, mm = divmod(m - 1 + n, 12)
    return y + yy, mm + 1


def fy_start_year(d: date) -> int:
    """The calendar year in which d's financial year starts (FY 2026-27 starts on 01-04-2026)."""
    return d.year if d.month >= 4 else d.year - 1


def fy_label(start_year: int) -> str:
    return f"FY {start_year}-{(start_year + 1) % 100:02d}"


def month_label(y: int, m: int) -> str:
    return f"{calendar.month_abbr[m]} {y}"


def financial_year(d: date) -> Period:
    y = fy_start_year(d)
    return Period(date(y, 4, 1), date(y + 1, 3, 31), fy_label(y))


def half_year(d: date) -> Period:
    """April to September (H1) or October to March (H2) of the financial year."""
    y = fy_start_year(d)
    if 4 <= d.month <= 9:
        return Period(date(y, 4, 1), date(y, 9, 30), f"H1 {fy_label(y)} (Apr{DASH}Sep)")
    return Period(date(y, 10, 1), date(y + 1, 3, 31), f"H2 {fy_label(y)} (Oct{DASH}Mar)")


def quarter(d: date) -> Period:
    """Financial-year quarters: Q1 Apr-Jun, Q2 Jul-Sep, Q3 Oct-Dec, Q4 Jan-Mar."""
    first = ((d.month - 1) // 3) * 3 + 1
    q = {4: 1, 7: 2, 10: 3, 1: 4}[first]
    end_y, end_m = add_months(d.year, first, 2)
    return Period(
        date(d.year, first, 1),
        _month_end(end_y, end_m),
        f"Q{q} {fy_label(fy_start_year(d))} ({calendar.month_abbr[first]}{DASH}{calendar.month_abbr[end_m]})",
    )


def month(d: date) -> Period:
    return Period(date(d.year, d.month, 1), _month_end(d.year, d.month), month_label(d.year, d.month))


def resolve(preset: str, today: date, date_from: date | None = None, date_to: date | None = None) -> Period:
    """The date range of a quick choice, or the custom range (both ends required, start not after end)."""
    if preset == "this_month":
        return month(today)
    if preset == "last_month":
        return month(date(today.year, today.month, 1) - timedelta(days=1))
    if preset == "this_quarter":
        return quarter(today)
    if preset == "this_half":
        return half_year(today)
    if preset == "this_fy":
        return financial_year(today)
    if preset == "last_fy":
        return financial_year(financial_year(today).start - timedelta(days=1))
    if preset == "custom":
        if date_from is None or date_to is None:
            raise ValueError("Choose both a start date and an end date")
        if date_from > date_to:
            raise ValueError("The start date is after the end date")
        return Period(date_from, date_to, f"{date_from:%d-%m-%Y} to {date_to:%d-%m-%Y}")
    raise ValueError(f"Unknown period {preset!r}")


def performance_periods(kind: str, today: date) -> tuple[Period, Period]:
    """(current, previous) period for the dashboard's Monthly / Half-yearly / Yearly switch."""
    if kind == "MONTH":
        cur = month(today)
    elif kind == "HALF":
        cur = half_year(today)
    elif kind == "YEAR":
        cur = financial_year(today)
    else:
        raise ValueError(f"Unknown period {kind!r}")
    prev_end = cur.start - timedelta(days=1)
    prev = {"MONTH": month, "HALF": half_year, "YEAR": financial_year}[kind](prev_end)
    return cur, prev


def months_between(start: date, end: date) -> list[tuple[int, int]]:
    """(year, month) for every month from start's month to end's month, inclusive."""
    out = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        y, m = add_months(y, m, 1)
    return out


def chart_months(kind: str, today: date) -> list[tuple[int, int]]:
    """The months the dashboard charts show: the last 12 months for Monthly, the current half-year or financial
    year otherwise (later months stay empty)."""
    if kind == "MONTH":
        sy, sm = add_months(today.year, today.month, -11)
        return months_between(date(sy, sm, 1), today)
    cur, _ = performance_periods(kind, today)
    return months_between(cur.start, cur.end)


def month_end(y: int, m: int) -> date:
    return _month_end(y, m)
