"""Night rules: how many entitlement nights one night booked uses (table `deduction_matrix`).

Club8's rules (version 3, confirmed 10-12-2026): nights used per night booked =
category rate x room-type rate + season extra, where

* category: Classic -> Premium x2, Classic -> Supreme x3, Premium -> Supreme x2; downgrades 1/2 (one step) and 1/3
  (Supreme -> Classic; the Supreme rates are still to be reconfirmed, OPEN_QUESTIONS 8);
* room type: Studio -> One-bedroom x2, One-bedroom -> Studio 1/2;
* season extra: +0.5 per night for each step up (Blue -> White -> Red); a lower season gives nothing back.

Club8 loads the full table (every bought x booked combination of category, season and room type: 18 x 18 cells)
from Excel at go-live with `import_table`; the demo seed builds the same table from the formula with
`club8_v3_table`. Each night of a stay is priced in its own season and the total is rounded up to the half night
(entitlement/domain.calculate_stay_deduction).
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin import models as m
from app.audit import service as audit
from app.auth.models import User
from app.core.errors import RuleViolation
from app.entitlement.domain import MULTIPLIER_PLACES, MatrixRule, rule_multiplier

Combo = tuple[str, str, str]  # (category code, season code, unit type code)

CATEGORY_ORDER = ("CLASSIC", "PREMIUM", "SUPREME")
SEASON_ORDER = ("BLUE", "WHITE", "RED")  # lowest to highest
UNIT_ORDER = ("T0", "T1")  # Studio, One-bedroom
MAX_FILE_BYTES = 2 * 1024 * 1024


def _category_rate(bought: str, booked: str) -> Fraction:
    step = CATEGORY_ORDER.index(booked) - CATEGORY_ORDER.index(bought)
    return Fraction(1 + step) if step >= 0 else Fraction(1, 1 - step)


def _room_rate(bought: str, booked: str) -> Fraction:
    step = UNIT_ORDER.index(booked) - UNIT_ORDER.index(bought)
    return Fraction(2) ** step


def _season_extra(bought: str, booked: str) -> Fraction:
    return Fraction(1, 2) * max(0, SEASON_ORDER.index(booked) - SEASON_ORDER.index(bought))


def club8_v3_rate(bought: Combo, booked: Combo) -> Fraction:
    """Nights used per night booked under Club8's confirmed formula (exact)."""
    return _category_rate(bought[0], booked[0]) * _room_rate(bought[2], booked[2]) + _season_extra(bought[1], booked[1])


def to_multiplier(value: Fraction | Decimal) -> Decimal:
    if isinstance(value, Fraction):
        value = Decimal(value.numerator) / Decimal(value.denominator)
    return value.quantize(MULTIPLIER_PLACES)


def combos(categories: tuple[str, ...], seasons: tuple[str, ...], units: tuple[str, ...]) -> list[Combo]:
    return [(c, s, u) for c in categories for s in seasons for u in units]


def club8_v3_table() -> dict[tuple[Combo, Combo], Decimal]:
    """Every bought x booked cell of Club8's v3 rules (18 x 18 = 324), as stored multipliers."""
    every = combos(CATEGORY_ORDER, SEASON_ORDER, UNIT_ORDER)
    return {(b, k): to_multiplier(club8_v3_rate(b, k)) for b in every for k in every}


# ---------------------------------------------------------------- Excel parsing
def _norm(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


@dataclass(frozen=True)
class MasterNames:
    """Category, season and room-type names and codes from master data, to read the table's labels."""

    categories: dict[str, str]  # code -> name
    seasons: dict[str, str]
    units: dict[str, str]

    def lookup(self) -> dict[str, Combo]:
        out: dict[str, Combo] = {}
        for cc, cn in self.categories.items():
            for sc, sn in self.seasons.items():
                for uc, un in self.units.items():
                    combo = (cc, sc, uc)
                    for c in (cn, cc):
                        for s in (sn, sc):
                            for u in (un, uc):
                                out.setdefault(_norm(f"{c}{s}{u}"), combo)
        return out

    def label(self, combo: Combo) -> str:
        return f"{self.categories[combo[0]]} {self.seasons[combo[1]]} {self.units[combo[2]]}"


@dataclass
class ParsedTable:
    sheet: str = ""
    cells: dict[tuple[Combo, Combo], Decimal] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _number(v: Any) -> Decimal | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int | Decimal):
        return Decimal(v)
    if isinstance(v, float):
        return Decimal(repr(v))
    text = str(v).strip().replace(",", ".")
    frac = re.fullmatch(r"(\d+)\s*/\s*(\d+)", text)
    if frac:
        if int(frac.group(2)) == 0:
            return None
        return Decimal(int(frac.group(1))) / Decimal(int(frac.group(2)))
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _find_header(ws: Any, lookup: dict[str, Combo]) -> tuple[int, int] | None:
    """(row, column) of the table's corner: the cell with a full label (category, season and room type) to its right
    and another below it (Club8's corner reads 'Bought ↓ / Booking →')."""
    for r in range(1, min(ws.max_row, 30) + 1):
        for c in range(1, min(ws.max_column, 10) + 1):
            if _norm(ws.cell(r, c + 1).value) in lookup and _norm(ws.cell(r + 1, c).value) in lookup:
                return r, c
    return None


def parse_workbook(data: bytes, names: MasterNames) -> ParsedTable:
    """Read the bought x booked table. Rows = what the member bought, columns = what they book; labels like
    'Classic Blue Studio' (spaces or line breaks); values are numbers or fractions such as 1/3."""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    out = ParsedTable()
    if len(data) > MAX_FILE_BYTES:
        out.errors.append("The file is larger than 2 MB; it should hold one table of night rules.")
        return out
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=False)
    except Exception:
        out.errors.append("This is not an Excel workbook (.xlsx) that can be read.")
        return out
    lookup = names.lookup()
    found = next(((ws, pos) for ws in wb.worksheets if (pos := _find_header(ws, lookup))), None)
    if found is None:
        out.errors.append(
            "No night-rules table found: the sheet needs a corner cell reading 'Bought ↓ / Booking →', what was booked "
            "across that row and what was bought down that column (as in Club8's 'Full table (per night)' sheet)."
        )
        return out
    ws, (hr, hc) = found
    out.sheet = ws.title
    cols: dict[int, Combo] = {}
    for c in range(hc + 1, ws.max_column + 1):
        v = ws.cell(hr, c).value
        if v is None or str(v).strip() == "":
            break
        combo = lookup.get(_norm(v))
        ref = f"{get_column_letter(c)}{hr}"
        if combo is None:
            out.errors.append(f"Cell {ref}: '{' '.join(str(v).split())}' is not a category, season and room type.")
        elif combo in cols.values():
            out.errors.append(f"Cell {ref}: '{names.label(combo)}' appears twice across the top.")
        else:
            cols[c] = combo
    rows: dict[int, Combo] = {}
    for r in range(hr + 1, ws.max_row + 1):
        v = ws.cell(r, hc).value
        if v is None or str(v).strip() == "":
            break
        combo = lookup.get(_norm(v))
        ref = f"{get_column_letter(hc)}{r}"
        if combo is None:
            out.errors.append(f"Cell {ref}: '{' '.join(str(v).split())}' is not a category, season and room type.")
        elif combo in rows.values():
            out.errors.append(f"Cell {ref}: '{names.label(combo)}' appears twice down the side.")
        else:
            rows[r] = combo
    for r, bought in rows.items():
        for c, booked in cols.items():
            raw = ws.cell(r, c).value
            n = _number(raw)
            ref = f"{get_column_letter(c)}{r}"
            if n is None:
                out.errors.append(
                    f"Cell {ref} ({names.label(bought)} booking {names.label(booked)}): "
                    + ("empty." if raw is None else f"'{raw}' is not a number.")
                )
            elif n <= 0:
                out.errors.append(f"Cell {ref}: nights used must be more than 0.")
            else:
                out.cells[(bought, booked)] = to_multiplier(n)
    every = combos(tuple(names.categories), tuple(names.seasons), tuple(names.units))
    missing_rows = [names.label(x) for x in every if x not in rows.values()]
    missing_cols = [names.label(x) for x in every if x not in cols.values()]
    for side, missing in (("down the side (bought)", missing_rows), ("across the top (booked)", missing_cols)):
        if missing:
            out.warnings.append(
                f"Not in the table {side}: {', '.join(missing[:6])}{' …' if len(missing) > 6 else ''}. Bookings for "
                "those combinations are blocked unless another rule covers them."
            )
    return out


# ---------------------------------------------------------------- import
async def master_names(session: AsyncSession) -> MasterNames:
    def coded(model: Any) -> Any:
        return select(model.code, model.name).where(model.is_active.is_(True)).order_by(model.sort_order, model.code)

    return MasterNames(
        dict((await session.execute(coded(m.ResortCategory))).all()),
        dict((await session.execute(coded(m.Season))).all()),
        dict((await session.execute(coded(m.UnitType))).all()),
    )


async def _rules_on(session: AsyncSession, on: date) -> list[m.DeductionMatrix]:
    D = m.DeductionMatrix
    return list(
        (
            await session.execute(
                select(D).where(D.effective_from <= on, or_(D.effective_to.is_(None), D.effective_to >= on))
            )
        ).scalars()
    )


def _as_rule(r: m.DeductionMatrix) -> MatrixRule:
    return MatrixRule(
        r.booked_category,
        r.booked_season,
        r.booked_unit_type,
        r.purchased_category,
        r.purchased_season,
        r.purchased_unit_type,
        Decimal(r.multiplier),
    )


def _shown(d: Decimal | None) -> str:
    if d is None:
        return "none"
    return f"{d.quantize(Decimal('0.01')).normalize():f}" if d != d.quantize(Decimal("0.01")) else f"{d.normalize():f}"


async def import_table(
    session: AsyncSession, data: bytes, effective_from: date, *, dry_run: bool, user: User
) -> dict[str, Any]:
    """Check (dry run) or load a full night-rules table from Excel. Loading closes the rules in force the day before
    `effective_from` and adds one rule per cell from that date; nothing is loaded while any cell has an error."""
    names = await master_names(session)
    parsed = parse_workbook(data, names)
    D = m.DeductionMatrix
    later = (await session.execute(select(D.effective_from).where(D.effective_from >= effective_from).limit(1))).first()
    if later is not None:
        parsed.errors.append(
            f"Night rules starting on or after {effective_from.strftime('%d-%m-%Y')} already exist; choose a later "
            "'Applies from' date."
        )
    current = [_as_rule(r) for r in await _rules_on(session, effective_from)]
    changes: list[dict[str, str]] = []
    changed = same = new = 0
    for (bought, booked), mult in parsed.cells.items():
        old: Decimal | None
        try:
            old = rule_multiplier(booked, bought, current)[0]
        except RuleViolation:
            old = None
        if old is None:
            new += 1
        elif to_multiplier(old) == mult:
            same += 1
            continue
        else:
            changed += 1
        if len(changes) < 25:
            changes.append(
                {"bought": names.label(bought), "booked": names.label(booked), "from": _shown(old), "to": _shown(mult)}
            )
    result: dict[str, Any] = {
        "sheet": parsed.sheet,
        "cells": len(parsed.cells),
        "unchanged": same,
        "changed": changed,
        "new": new,
        "changes": changes,
        "errors": parsed.errors[:50],
        "error_count": len(parsed.errors),
        "warnings": parsed.warnings,
        "effective_from": effective_from.isoformat(),
        "loaded": False,
    }
    if dry_run or parsed.errors:
        return result
    if not parsed.cells:
        raise RuleViolation("The table has no cells to load.", code="NightRulesEmpty")
    day_before = effective_from - timedelta(days=1)
    closed = 0
    for r in await _rules_on(session, effective_from):
        r.effective_to = day_before
        r.updated_by = user.id
        closed += 1
    for (bought, booked), mult in parsed.cells.items():
        session.add(
            D(
                purchased_category=bought[0],
                purchased_season=bought[1],
                purchased_unit_type=bought[2],
                booked_category=booked[0],
                booked_season=booked[1],
                booked_unit_type=booked[2],
                multiplier=mult,
                effective_from=effective_from,
                created_by=user.id,
                updated_by=user.id,
            )
        )
    await session.flush()
    audit.record(
        session,
        "NIGHT_RULES_IMPORTED",
        f"Night rules loaded from Excel (sheet '{parsed.sheet}'): {len(parsed.cells)} cells from "
        f"{effective_from.strftime('%d-%m-%Y')} ({changed} changed, {new} new, {same} unchanged); {closed} earlier "
        f"rule(s) closed on {day_before.strftime('%d-%m-%Y')}",
        entity_type="deduction_matrix",
        changes={"cells": len(parsed.cells), "changed": changed, "new": new, "closed": closed},
    )
    result["loaded"] = True
    result["closed"] = closed
    return result
