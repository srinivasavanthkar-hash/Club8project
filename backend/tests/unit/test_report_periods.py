"""Report periods on the Indian financial year (April to March); fixed dates, never the real calendar."""

from datetime import date

import pytest

from app.reports import periods as p


@pytest.mark.parametrize(
    ("preset", "today", "start", "end"),
    [
        ("this_month", date(2026, 11, 16), date(2026, 11, 1), date(2026, 11, 30)),
        ("last_month", date(2026, 11, 16), date(2026, 10, 1), date(2026, 10, 31)),
        ("last_month", date(2027, 1, 5), date(2026, 12, 1), date(2026, 12, 31)),
        ("this_quarter", date(2026, 11, 16), date(2026, 10, 1), date(2026, 12, 31)),
        ("this_quarter", date(2027, 2, 28), date(2027, 1, 1), date(2027, 3, 31)),
        ("this_quarter", date(2026, 4, 1), date(2026, 4, 1), date(2026, 6, 30)),
        ("this_half", date(2026, 11, 16), date(2026, 10, 1), date(2027, 3, 31)),
        ("this_half", date(2027, 3, 31), date(2026, 10, 1), date(2027, 3, 31)),
        ("this_half", date(2026, 9, 30), date(2026, 4, 1), date(2026, 9, 30)),
        ("this_fy", date(2026, 11, 16), date(2026, 4, 1), date(2027, 3, 31)),
        ("this_fy", date(2027, 3, 31), date(2026, 4, 1), date(2027, 3, 31)),
        ("this_fy", date(2027, 4, 1), date(2027, 4, 1), date(2028, 3, 31)),
        ("last_fy", date(2026, 11, 16), date(2025, 4, 1), date(2026, 3, 31)),
        ("last_fy", date(2026, 2, 1), date(2024, 4, 1), date(2025, 3, 31)),
    ],
)
def test_presets(preset: str, today: date, start: date, end: date) -> None:
    got = p.resolve(preset, today)
    assert (got.start, got.end) == (start, end)


def test_labels() -> None:
    today = date(2026, 11, 16)
    assert p.resolve("this_fy", today).label == "FY 2026-27"
    assert p.resolve("this_half", today).label == "H2 FY 2026-27 (Oct–Mar)"  # noqa: RUF001 - en dash on screen
    assert p.resolve("this_quarter", today).label == "Q3 FY 2026-27 (Oct–Dec)"  # noqa: RUF001
    assert p.resolve("this_month", today).label == "Nov 2026"
    assert p.resolve("custom", today, date(2026, 1, 2), date(2026, 2, 3)).label == "02-01-2026 to 03-02-2026"


def test_custom_needs_both_ends_in_order() -> None:
    with pytest.raises(ValueError, match="both"):
        p.resolve("custom", date(2026, 11, 16), date(2026, 1, 1), None)
    with pytest.raises(ValueError, match="after"):
        p.resolve("custom", date(2026, 11, 16), date(2026, 2, 1), date(2026, 1, 1))


def test_performance_periods_and_chart_months() -> None:
    today = date(2026, 11, 16)
    cur, prev = p.performance_periods("MONTH", today)
    assert (cur.start, prev.start, prev.end) == (date(2026, 11, 1), date(2026, 10, 1), date(2026, 10, 31))
    cur, prev = p.performance_periods("HALF", today)
    assert (cur.start, cur.end, prev.start, prev.end) == (
        date(2026, 10, 1), date(2027, 3, 31), date(2026, 4, 1), date(2026, 9, 30)
    )  # fmt: skip
    cur, prev = p.performance_periods("YEAR", today)
    assert (prev.start, prev.end) == (date(2025, 4, 1), date(2026, 3, 31))
    assert p.chart_months("MONTH", today)[0] == (2025, 12) and len(p.chart_months("MONTH", today)) == 12
    assert p.chart_months("HALF", today) == [(2026, 10), (2026, 11), (2026, 12), (2027, 1), (2027, 2), (2027, 3)]
    assert len(p.chart_months("YEAR", today)) == 12 and p.chart_months("YEAR", today)[0] == (2026, 4)
