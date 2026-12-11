"""Rules Club8 confirmed on 10-12-2026: night rules v3, booking gates, cash limit (s.269ST), ASF part payments."""

import io
from datetime import date
from decimal import Decimal as D
from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.admin.night_rules import MasterNames, club8_v3_rate, club8_v3_table, combos, parse_workbook
from app.core.errors import RuleViolation
from app.entitlement.domain import MatrixRule, calculate_deduction, calculate_stay_deduction
from app.finance.domain import (
    OverdueInstalment,
    asf_part_payment,
    asf_status_after_payment,
    asf_status_label,
    booking_payment_blockers,
    cash_limit_problem,
)
from app.reservations.domain import SeasonPeriod, night_seasons

TABLE = club8_v3_table()
RULES = [MatrixRule(k[0], k[1], k[2], b[0], b[1], b[2], m) for (b, k), m in TABLE.items()]
CODE = {
    "Classic": "CLASSIC", "Premium": "PREMIUM", "Supreme": "SUPREME",
    "Blue": "BLUE", "White": "WHITE", "Red": "RED", "Studio": "T0", "One-bedroom": "T1",
}  # fmt: skip
NAMES = MasterNames(
    {"CLASSIC": "Classic", "PREMIUM": "Premium", "SUPREME": "Supreme"},
    {"BLUE": "Blue", "WHITE": "White", "RED": "Red"},
    {"T0": "Studio", "T1": "One-Bedroom"},
)


def combo(text: str) -> tuple[str, str, str]:
    cat, season, *unit = text.split()
    return CODE[cat], CODE[season], CODE[" ".join(unit) or "Studio"]


def used(bought: str, booked: str, n: int) -> D:
    b, k = combo(bought), combo(booked)
    return calculate_stay_deduction([k[1]] * n, k[0], k[2], b, RULES).nights_to_deduct


# ------------------------------------------------------------------ night rules v3
@pytest.mark.parametrize(
    ("bought", "booked", "n", "expected"),
    [
        # the five examples in Srinivas's brief (Studio where no room type is named)
        ("Classic Red", "Supreme Red", 2, "6"),
        ("Classic Blue", "Classic Red", 2, "4"),
        ("Classic White", "Classic Red", 3, "4.5"),
        ("Classic Red", "Classic Blue", 3, "3"),
        ("Classic Blue Studio", "Premium Red One-bedroom", 2, "10"),
        # the workbook's "Confirmed examples" sheet
        ("Classic Red Studio", "Classic Red Studio", 3, "3"),
        ("Classic Red Studio", "Premium Red Studio", 2, "4"),
        ("Premium Red Studio", "Classic Red Studio", 2, "1"),
        ("Classic Blue Studio", "Classic White Studio", 3, "4.5"),
        ("Classic Blue Studio", "Premium Red Studio", 1, "3"),
    ],
)
def test_confirmed_examples(bought: str, booked: str, n: int, expected: str) -> None:
    assert used(bought, booked, n) == D(expected)


def test_table_has_every_combination_and_matches_the_rates() -> None:
    every = combos(("CLASSIC", "PREMIUM", "SUPREME"), ("BLUE", "WHITE", "RED"), ("T0", "T1"))
    assert len(every) == 18 and len(TABLE) == 18 * 18
    # spot checks against Club8's 'Full table (per night)' sheet
    assert TABLE[(combo("Classic Blue Studio"), combo("Supreme Red One-bedroom"))] == D(7)
    assert TABLE[(combo("Premium Blue One-bedroom"), combo("Classic White Studio"))] == D("0.75")
    assert TABLE[(combo("Supreme Blue Studio"), combo("Classic White Studio"))] == D("0.83333333")
    assert TABLE[(combo("Supreme Red One-bedroom"), combo("Classic Blue Studio"))] == D("0.16666667")
    # downgrades: one step 1/2, two steps 1/3; a lower season gives nothing back
    assert club8_v3_rate(combo("Supreme Red"), combo("Classic Red")) == Fraction(1, 3)
    assert club8_v3_rate(combo("Premium Blue Studio"), combo("Classic Red One-bedroom")) == Fraction(2)
    assert used("Supreme Red", "Premium Red", 2) == D(1)
    assert used("Premium Red", "Premium Blue", 4) == D(4)


def test_thirds_add_up_exactly() -> None:
    # 3 x 2/3 is 2, not 2.5 (8-decimal multipliers, total taken to 4 places before rounding up)
    assert used("Supreme Blue Studio", "Classic Blue One-bedroom", 3) == D(2)
    assert used("Supreme Red Studio", "Classic Red Studio", 3) == D(1)
    assert used("Supreme Red Studio", "Classic Red Studio", 6) == D(2)
    # 1/3 of a night rounds up to the half night
    assert used("Supreme Red Studio", "Classic Red Studio", 1) == D("0.5")
    assert used("Supreme Blue Studio", "Classic White Studio", 1) == D(1)  # 5/6


def test_each_night_is_priced_in_its_own_season() -> None:
    bought = combo("Classic Blue Studio")
    c = calculate_stay_deduction(["WHITE", "WHITE", "RED", "RED"], "CLASSIC", "T0", bought, RULES)
    assert c.nights_to_deduct == D(7)  # 2 x 1.5 + 2 x 2
    assert "2 x WHITE 1.5 + 2 x RED 2" in c.explanation
    # a lower season gives nothing back, night by night
    c = calculate_stay_deduction(["BLUE", "RED"], "CLASSIC", "T0", combo("Classic White Studio"), RULES)
    assert c.nights_to_deduct == D("2.5")


def test_rounding_happens_once_on_the_stay_total() -> None:
    bought = combo("Supreme Red Studio")
    # 3 nights at 1/3: 1 night in total, not 3 x 0.5
    c = calculate_stay_deduction(["RED"] * 3, "CLASSIC", "T0", bought, RULES)
    assert c.nights_to_deduct == D(1)
    assert "rounded" not in c.explanation


def test_no_rule_still_blocks_a_different_combination() -> None:
    with pytest.raises(RuleViolation) as e:
        calculate_deduction(2, ("SUPREME", "RED", "T0"), ("CLASSIC", "RED", "T0"), [])
    assert e.value.code == "NoDeductionRule"


def test_night_seasons_from_the_calendar() -> None:
    cal = [
        SeasonPeriod("RED", date(2026, 12, 20), date(2026, 12, 31)),
        SeasonPeriod("WHITE", date(2026, 10, 1), date(2026, 12, 19)),
    ]
    nights = night_seasons(date(2026, 12, 18), date(2026, 12, 22), cal)
    assert [s for _, s in nights] == ["WHITE", "WHITE", "RED", "RED"]
    assert night_seasons(date(2027, 1, 10), date(2027, 1, 11), cal) == [(date(2027, 1, 10), None)]


# ------------------------------------------------------------------ night-rules Excel
def workbook(rows: list[list[object]], title: str = "Full table (per night)") -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Rules"
    ws["B2"] = "Club8 night exchange"  # a first sheet without the table, as in Club8's file
    full = wb.create_sheet(title)
    full["B1"] = "Nights used per night booked: every combination"
    full["B2"] = "Row = what the member bought. Column = what they book."
    for r, row in enumerate(rows, start=3):
        for c, v in enumerate(row, start=2):
            full.cell(r, c, v)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def club8_layout(value=lambda b, k: float(TABLE[(b, k)])) -> list[list[object]]:
    every = combos(("CLASSIC", "PREMIUM", "SUPREME"), ("BLUE", "WHITE", "RED"), ("T0", "T1"))
    label = {"T0": "Studio", "T1": "One-bedroom"}

    def name(x: tuple[str, str, str], sep: str) -> str:
        return sep.join([x[0].title(), x[1].title(), label[x[2]]])

    head: list[object] = ["Bought ↓ / Booking →", *[name(k, "\n") for k in every]]
    return [head, *[[name(b, " "), *[value(b, k) for k in every]] for b in every]]


def test_parse_club8_full_table() -> None:
    p = parse_workbook(workbook(club8_layout()), NAMES)
    assert p.errors == [] and p.warnings == [] and p.sheet == "Full table (per night)"
    assert p.cells == TABLE


def test_parse_accepts_fractions_as_text() -> None:
    rows = club8_layout(
        lambda b, k: "1/3" if (b, k) == (combo("Supreme Red Studio"), combo("Classic Red Studio")) else 1
    )
    p = parse_workbook(workbook(rows), NAMES)
    assert p.errors == []
    assert p.cells[(combo("Supreme Red Studio"), combo("Classic Red Studio"))] == D("0.33333333")


def test_parse_reports_every_problem_with_its_cell() -> None:
    rows = club8_layout()
    rows[0][3] = "Classic\nTeal\nStudio"
    rows[2][4] = None
    rows[3][5] = "two"
    rows[4][6] = 0
    p = parse_workbook(workbook(rows), NAMES)
    assert any(e.startswith("Cell E3: 'Classic Teal Studio' is not") for e in p.errors)
    assert any(e.startswith("Cell F5 (") and e.endswith("empty.") for e in p.errors)
    assert any("'two' is not a number" in e for e in p.errors)
    assert any(e == "Cell H7: nights used must be more than 0." for e in p.errors)
    assert any("Not in the table across the top" in w and "Classic White Studio" in w for w in p.warnings)


def test_parse_rejects_files_without_a_table() -> None:
    assert parse_workbook(b"not a workbook", NAMES).errors == [
        "This is not an Excel workbook (.xlsx) that can be read."
    ]
    p = parse_workbook(workbook([["nothing", "here"]]), NAMES)
    assert p.errors and p.errors[0].startswith("No night-rules table found")


# ------------------------------------------------------------------ booking gates
def gates(**over: object) -> list[str]:
    args: dict[str, object] = {
        "overdue": [],
        "open_default_notice": False,
        "block_if_overdue": True,
        "on_emi": True,
        "total_price": D("300000"),
        "paid": D("150000"),
        "min_paid_percent": D(50),
    }
    args.update(over)
    return booking_payment_blockers(**args)  # type: ignore[arg-type]


def test_booking_allowed_at_exactly_half_paid_with_nothing_overdue() -> None:
    assert gates() == []


def test_booking_blocked_below_half_paid_on_emi() -> None:
    (msg,) = gates(paid=D("126000"))
    assert msg == (
        "Booking blocked: the member is on EMI and has paid 42% of the price (₹1,26,000.00 of ₹3,00,000.00); "
        "50% is needed before booking (₹24,000.00 more)."
    )
    assert gates(paid=D("126000"), on_emi=False) == []  # paid in full or other arrangement: rule does not apply
    assert gates(paid=D("126000"), min_paid_percent=D(0)) == []  # setting 0 turns it off


def test_booking_blocked_while_an_emi_is_overdue() -> None:
    one = [OverdueInstalment(3, date(2026, 10, 1), D("10000"))]
    assert gates(overdue=one) == [
        "Booking blocked: EMI 3 (₹10,000.00) was due on 01-10-2026 and is overdue. Record the payment before booking."
    ]
    two = [*one, OverdueInstalment(2, date(2026, 9, 1), D("4000"))]
    assert gates(overdue=two) == [
        "Booking blocked: 2 EMIs are overdue (₹14,000.00; the oldest was due on 01-09-2026). Record the payments "
        "before booking."
    ]
    assert gates(overdue=two, block_if_overdue=False) == []
    assert gates(open_default_notice=True) == ["Booking blocked: the member has an open default notice."]


# ------------------------------------------------------------------ cash limit
def test_cash_limit_single_payment_and_day_total() -> None:
    limit = D("200000")
    assert cash_limit_problem(D("199999.99"), D(0), limit) is None
    single = cash_limit_problem(D("200000"), D(0), limit)
    assert single and "₹2,00,000.00 refused" in single and "section 269ST" in single
    day = cash_limit_problem(D("50000"), D("150000"), limit)
    assert day and "would total ₹2,00,000.00 (₹1,50,000.00 already received)" in day
    assert cash_limit_problem(D("49999.99"), D("150000"), limit) is None


# ------------------------------------------------------------------ ASF part payments
def test_asf_parts_add_up_to_the_charge() -> None:
    # ASF 12,000 + GST 5% = 12,600, paid as 3,333.33 + 3,333.33 + the rest
    a = asf_part_payment(D("12000"), D("600"), D(5), D(0), D(0), D("3333.33"))
    assert (a.base, a.gst, a.total, a.is_final) == (D("3333.33"), D("166.67"), D("3500.00"), False)
    b = asf_part_payment(D("12000"), D("600"), D(5), a.base, a.gst, D("3333.33"))
    c = asf_part_payment(D("12000"), D("600"), D(5), a.base + b.base, a.gst + b.gst, D("5333.34"))
    assert c.is_final and a.gst + b.gst + c.gst == D("600") and a.total + b.total + c.total == D("12600")


def test_asf_overpayment_and_paid_charge_are_refused() -> None:
    with pytest.raises(RuleViolation) as e:
        asf_part_payment(D("12000"), D("600"), D(5), D("10000"), D("500"), D("2000.01"))
    assert e.value.code == "AsfOverpayment" and "₹2,000.00 + GST ₹100.00 = ₹2,100.00" in e.value.detail
    with pytest.raises(RuleViolation) as e:
        asf_part_payment(D("12000"), D("600"), D(5), D("12000"), D("600"), D("1"))
    assert e.value.code == "AsfAlreadyPaid"


@given(st.lists(st.integers(min_value=1, max_value=1_200_000), min_size=1, max_size=8))
def test_asf_parts_property(parts_paise: list[int]) -> None:
    base_total, gst_total, rate = D("12000.00"), D("600.00"), D(5)
    paid_base = paid_gst = D(0)
    for p in parts_paise:
        left = base_total - paid_base
        if left <= 0:
            break
        part = min(D(p) / 100, left)
        r = asf_part_payment(base_total, gst_total, rate, paid_base, paid_gst, part)
        assert r.gst >= 0 and r.total == r.base + r.gst
        paid_base += r.base
        paid_gst += r.gst
    if paid_base == base_total:
        assert paid_gst == gst_total
    assert paid_gst <= gst_total


def test_asf_status_labels() -> None:
    assert asf_status_label("RAISED", D("12600"), D(0)) == "UNPAID"
    assert asf_status_label("RAISED", D("12600"), D("3500")) == "PART_PAID"
    assert asf_status_label("PAID", D("12600"), D("12600")) == "PAID"
    assert asf_status_label("WITHDRAWN", D("12600"), D("3500")) == "WITHDRAWN_WITH_CREDIT"
    assert asf_status_label("WITHDRAWN", D("12600"), D(0)) == "WITHDRAWN"
    assert asf_status_after_payment("RAISED", D("12600"), D("12600")) == "PAID"
    assert asf_status_after_payment("PAID", D("12600"), D("9100")) == "RAISED"  # a reversal reopens it
    assert asf_status_after_payment("WITHDRAWN", D("12600"), D("3500")) == "WITHDRAWN"
