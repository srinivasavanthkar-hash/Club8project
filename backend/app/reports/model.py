"""The shape every report shares, so the screen, the Excel file and the PDF show the same thing.

A report is a list of sections; each section has columns, rows and totals. Money is always paired with its currency:
a row's money columns are in the row's `currency`, and totals are one row per currency, never summed across
currencies.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Literal

ColKind = Literal["text", "ref", "money", "int", "nights", "date", "pct"]


@dataclass(frozen=True)
class Col:
    key: str
    label: str
    kind: ColKind = "text"


@dataclass
class Section:
    key: str
    title: str
    columns: list[Col]
    rows: list[dict[str, Any]]
    totals: list[dict[str, Any]] = field(default_factory=list)
    total_rows: int | None = None  # rows in the full result when `rows` is cut to the screen limit
    note: str | None = None
    # A row links to a member (`member_id`) or a reservation (`reservation_id`) on screen.
    link: Literal["member", "reservation"] | None = None


@dataclass
class Report:
    code: str
    title: str
    period_label: str
    date_from: date
    date_to: date
    as_of: date
    filters: list[str]
    sections: list[Section]
    notes: list[str] = field(default_factory=list)


def _json(v: Any) -> Any:
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, date):
        return v.isoformat()
    if hasattr(v, "hex") and not isinstance(v, (str, bytes)):  # uuid
        return str(v)
    return v


def to_json(r: Report) -> dict[str, Any]:
    return {
        "code": r.code,
        "title": r.title,
        "period_label": r.period_label,
        "date_from": r.date_from.isoformat(),
        "date_to": r.date_to.isoformat(),
        "as_of": r.as_of.isoformat(),
        "filters": r.filters,
        "notes": r.notes,
        "sections": [
            {
                "key": s.key,
                "title": s.title,
                "columns": [{"key": c.key, "label": c.label, "kind": c.kind} for c in s.columns],
                "rows": [{k: _json(v) for k, v in row.items()} for row in s.rows],
                "totals": [{k: _json(v) for k, v in row.items()} for row in s.totals],
                "total_rows": s.total_rows if s.total_rows is not None else len(s.rows),
                "note": s.note,
                "link": s.link,
            }
            for s in r.sections
        ],
    }
