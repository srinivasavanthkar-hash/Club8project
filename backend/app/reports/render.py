"""A report as an Excel workbook or a branded PDF (the same sections, rows and per-currency totals as on screen)."""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal
from html import escape
from typing import Any

from app.core.money import format_money, nights
from app.core.timeutil import fmt_date, fmt_dt_ist, now_utc
from app.reports.model import Col, Report, Section

PDF_ROW_LIMIT = 2_000
# Excel number format with Indian digit grouping (12,34,56,789.00) for INR; other currencies use the usual grouping.
INR_FORMAT = "[>=10000000]##\\,##\\,##\\,##0.00;[>=100000]##\\,##\\,##0.00;##,##0.00"
INR_NEG_SAFE = f"{INR_FORMAT.split(';')[0]};{INR_FORMAT.split(';')[1]};#,##0.00"
OTHER_FORMAT = "#,##0.00"


def _has_money(s: Section) -> bool:
    return any(c.kind == "money" for c in s.columns)


def _columns(s: Section) -> list[Col]:
    """Money columns are in the row's currency: add a Currency column after the label when the section has money."""
    cols = list(s.columns)
    if _has_money(s):
        cols.insert(1, Col("currency", "Currency"))
    return cols


# ---------------------------------------------------------------- Excel
def to_xlsx(r: Report) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font

    wb = Workbook(write_only=True)
    ws = wb.create_sheet(r.title[:31])
    bold, big = Font(bold=True), Font(bold=True, size=14)

    def cell(v: Any, *, font: Any = None, fmt: str | None = None) -> Any:
        c = WriteOnlyCell(ws, value=v)
        if isinstance(v, str):
            c.data_type = "s"  # text stays text: a value starting with "=" is never a formula
        if font is not None:
            c.font = font
        if fmt:
            c.number_format = fmt
        return c

    ws.append([cell(r.title, font=big)])
    ws.append([cell(f"Period: {r.period_label} ({fmt_date(r.date_from)} to {fmt_date(r.date_to)})")])
    for line in r.filters:
        ws.append([cell(line)])
    ws.append([cell(f"Created {fmt_dt_ist(now_utc())} (India time)")])
    for n in r.notes:
        ws.append([cell(n)])
    for s in r.sections:
        cols = _columns(s)
        ws.append([])
        ws.append([cell(s.title, font=bold)])
        if s.note:
            ws.append([cell(s.note)])
        ws.append([cell(c.label, font=bold) for c in cols])
        for row in s.rows:
            ws.append([_xl(cell, c, row) for c in cols])
        for row in s.totals:
            ws.append([_xl(cell, c, row, font=bold) for c in cols])
        if s.total_rows is not None and s.total_rows > len(s.rows):
            ws.append([cell(f"Showing {len(s.rows):,} of {s.total_rows:,} rows.")])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _xl(cell: Any, c: Col, row: dict[str, Any], font: Any = None) -> Any:
    v = row.get(c.key)
    if v is None:
        return cell(None, font=font)
    if c.kind == "money":
        cur = row.get("currency") or "INR"
        return cell(Decimal(v), font=font, fmt=INR_NEG_SAFE if cur == "INR" else OTHER_FORMAT)
    if c.kind == "nights":
        return cell(Decimal(v), font=font, fmt="0.0")
    if c.kind == "pct":
        return cell(Decimal(v), font=font, fmt='0.0"%"')
    if c.kind == "int":
        return cell(int(v), font=font, fmt="#,##0")
    if c.kind == "date" and isinstance(v, date):
        return cell(v, font=font, fmt="DD-MM-YYYY")
    return cell(str(v), font=font)


# ---------------------------------------------------------------- PDF
def _fmt(c: Col, row: dict[str, Any]) -> str:
    v = row.get(c.key)
    if v is None or v == "":
        return ""
    if c.kind == "money":
        return format_money(Decimal(v), row.get("currency") or "INR")
    if c.kind == "nights":
        return str(nights(Decimal(v)))
    if c.kind == "pct":
        return f"{Decimal(v):.1f}%"
    if c.kind == "int":
        return f"{int(v):,}"
    if c.kind == "date" and isinstance(v, date):
        return fmt_date(v)
    return str(v)


REPORT_CSS = """
@page { size: A4 landscape; margin: 14mm 12mm 16mm; @bottom-left { content: "__FOOTER__"; font-size: 7.5pt;
  color: #555; } @bottom-right { content: "Page " counter(page) " of " counter(pages); font-size: 7.5pt;
  color: #555; } }
body { font-family: "Inter", "Helvetica Neue", Helvetica, Arial, sans-serif; font-size: 8.5pt; line-height: 1.35;
  color: #111; }
table.letterhead { width: 100%; margin: 0 0 10pt; padding-bottom: 6pt; border-bottom: 1.5pt solid __ACCENT__; }
table.letterhead td { border: 0; padding: 0; vertical-align: top; }
td.lh-logo { width: 50%; }
.logo-frame { overflow: hidden; }
.logo-frame img, img.logo { display: block; max-width: none; }
td.lh-entity { text-align: right; font-size: 8pt; line-height: 1.35; color: #333; }
td.lh-entity p { margin: 0 0 2pt; }
td.lh-entity .entity { font-weight: 600; color: #111; font-size: 9pt; }
.neutral-head { border-bottom: 1.5pt solid #111; padding-bottom: 6pt; margin-bottom: 10pt; font-size: 8pt;
  color: #333; }
h1 { font-size: 14pt; font-weight: 700; color: __PRIMARY__; margin: 2pt 0 4pt; }
h2 { font-size: 10.5pt; font-weight: 600; color: __PRIMARY__; margin: 12pt 0 4pt; }
p { margin: 0 0 4pt; }
p.meta { color: #333; }
p.note { color: #333; font-style: italic; }
table.data { width: 100%; border-collapse: collapse; margin: 2pt 0 8pt; font-variant-numeric: tabular-nums; }
table.data th, table.data td { padding: 2.5pt 4pt; border-bottom: 0.5pt solid #bbb; text-align: left;
  vertical-align: top; }
table.data th { font-weight: 600; background: #f3f1ed; }
table.data td.num, table.data th.num { text-align: right; white-space: nowrap; }
table.data tr.total td { font-weight: 700; border-top: 1pt solid #111; }
table.data thead { display: table-header-group; }
"""


def to_html(r: Report, company: Any | None) -> str:
    """The PDF's HTML. With one company (filter, or all records from one), its letterhead and colours; a report that
    covers both companies gets a plain header naming the CRM, so one brand never heads the other's figures."""
    from app.correspondence.letters import _colour, brand_header

    primary = _colour(getattr(company, "primary_colour", None), "#111111") if company else "#111111"
    accent = _colour(getattr(company, "accent_colour", None), "#999999") if company else "#111111"
    footer = f"{r.title}, {r.period_label}. Created {fmt_dt_ist(now_utc())} India time.".replace('"', "'")
    css = REPORT_CSS.replace("__PRIMARY__", primary).replace("__ACCENT__", accent).replace("__FOOTER__", footer)
    head = (
        brand_header(company)
        if company
        else (
            '<div class="neutral-head">Club8 CRM report (Club8 Holidays and K8). Contains personal data: keep it '
            "within the company.</div>"
        )
    )
    parts = [
        f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head><body class='report'>",
        head,
        f"<h1>{escape(r.title)}</h1>",
        f"<p class='meta'>Period: {escape(r.period_label)} ({fmt_date(r.date_from)} to {fmt_date(r.date_to)})</p>",
    ]
    if r.filters:
        parts.append(f"<p class='meta'>{escape(' · '.join(r.filters))}</p>")
    parts += [f"<p class='note'>{escape(n)}</p>" for n in r.notes]
    for s in r.sections:
        cols = _columns(s)
        parts.append(f"<h2>{escape(s.title)}</h2>")
        if s.note:
            parts.append(f"<p class='note'>{escape(s.note)}</p>")
        num = {c.key for c in cols if c.kind in ("money", "int", "nights", "pct")}
        th = "".join(f"<th class='{'num' if c.key in num else ''}'>{escape(c.label)}</th>" for c in cols)
        parts.append(f"<table class='data'><thead><tr>{th}</tr></thead><tbody>")
        shown = s.rows[:PDF_ROW_LIMIT]
        if not shown:
            parts.append(f"<tr><td colspan='{len(cols)}'>Nothing in this period.</td></tr>")
        for row in shown:
            tds = "".join(f"<td class='{'num' if c.key in num else ''}'>{escape(_fmt(c, row))}</td>" for c in cols)
            parts.append(f"<tr>{tds}</tr>")
        for row in s.totals:
            tds = "".join(f"<td class='{'num' if c.key in num else ''}'>{escape(_fmt(c, row))}</td>" for c in cols)
            parts.append(f"<tr class='total'>{tds}</tr>")
        parts.append("</tbody></table>")
        full = s.total_rows if s.total_rows is not None else len(s.rows)
        if full > len(shown):
            parts.append(f"<p class='note'>Showing {len(shown):,} of {full:,} rows; the Excel export has them all.</p>")
    parts.append("</body></html>")
    return "".join(parts)
