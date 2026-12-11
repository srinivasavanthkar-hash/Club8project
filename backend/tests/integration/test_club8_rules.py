"""Rules Club8 confirmed on 10-12-2026, end to end through the API: booking gates, cash limit (s.269ST), ASF part
payments and the credit kept on cancellation, Sales report access, and the night-rules Excel import."""

import io
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.core.timeutil import today_ist
from app.demo_scenario import master
from tests.integration.helpers import active_member, booking, ok
from tests.integration.test_finance_reservations import _emi_member
from tests.integration.test_reservation_cancellation import _asf, _reason

pytestmark = pytest.mark.integration


async def _pay(api, m_id, base, *, method="UPI", type_code="MEMBERSHIP_EMI", **extra):
    pm = await master(api, "payment-methods", method)
    body = {
        "payment_type_code": type_code,
        "base_amount": base,
        "payment_date": today_ist().isoformat(),
        "payment_method_id": pm["id"],
        **({"transaction_ref": "T-REF"} if method != "CASH" else {}),
        **extra,
    }
    return await api.post(f"/api/v1/members/{m_id}/payments", json=body)


async def _quote(api, m_id, ci, nights=2):
    return ok(await api.post(f"/api/v1/members/{m_id}/reservations/quote", json=await booking(api, ci, nights)))


# ------------------------------------------------------------------ booking gates
async def test_emi_member_books_only_from_half_paid_and_nothing_overdue(api, engine):
    # price 1,20,000; down payment 30,000 (25%); 9 EMIs of 10,000 starting next month
    m = await _emi_member(api, start_offset_months=1, count=9)
    async with engine.begin() as c:  # the helper's down payment is 60,000; make it 30,000 for this test
        await c.execute(
            text("UPDATE members SET down_payment_amount = 30000, balance = 90000 WHERE id = :m"), {"m": m["id"]}
        )
    await api.login("demo.finance")
    ok(await api.post(f"/api/v1/members/{m['id']}/schedule", json={"balance": "90000.00"}), 201)
    ci = today_ist() + timedelta(days=30)
    await api.login("demo.reservations")
    q = await _quote(api, m["id"], ci)
    assert q["blocking"] == [
        "Booking blocked: the member is on EMI and has paid 25% of the price (₹30,000.00 of ₹1,20,000.00); 50% is "
        "needed before booking (₹30,000.00 more)."
    ]
    r = await api.post(f"/api/v1/members/{m['id']}/reservations", json=await booking(api, ci, 2))
    assert (
        r.status_code == 422 and r.json()["code"] == "ReservationBlocked" and "25% of the price" in r.json()["detail"]
    )
    await api.login("demo.finance")
    ok(await _pay(api, m["id"], "30000.00"), 201)  # three EMIs paid ahead: 60,000 = 50%
    await api.login("demo.reservations")
    assert (await _quote(api, m["id"], ci))["blocking"] == []
    res = ok(await api.post(f"/api/v1/members/{m['id']}/reservations", json=await booking(api, ci, 2)), 201)

    # an EMI falls overdue (time travel on the schedule): approval is refused with a clear message
    async with engine.begin() as c:
        await c.execute(
            text("UPDATE schedule_instalments SET due_date = :d WHERE member_id = :m AND number = 4"),
            {"m": m["id"], "d": today_ist() - timedelta(days=10)},
        )
    x = await api.post(f"/api/v1/reservations/{res['id']}/status", json={"to_status": "APPROVED"})
    assert x.status_code == 422 and x.json()["code"] == "BookingBlocked"
    assert x.json()["detail"].startswith("Booking blocked: EMI 4 (₹10,000.00) was due on ")
    assert x.json()["detail"].endswith("and is overdue. Record the payment before booking.")
    assert any("EMI 4" in b for b in (await _quote(api, m["id"], ci + timedelta(days=10)))["blocking"])

    # both rules are settings: switched off, the booking goes ahead
    await api.login("demo.manager")
    settings = {s["key"]: s for s in ok(await api.get("/api/v1/admin/master/settings"))}
    s = settings["booking.block_if_overdue"]
    ok(
        await api.patch(
            f"/api/v1/admin/master/settings/{s['id']}", json={"value": False}, headers={"If-Match": str(s["version"])}
        )
    )
    try:
        await api.login("demo.reservations")
        ok(await api.post(f"/api/v1/reservations/{res['id']}/status", json={"to_status": "APPROVED"}))
    finally:  # put the setting back for the other tests
        await api.login("demo.manager")
        s = {x["key"]: x for x in ok(await api.get("/api/v1/admin/master/settings"))}["booking.block_if_overdue"]
        ok(
            await api.patch(
                f"/api/v1/admin/master/settings/{s['id']}",
                json={"value": True},
                headers={"If-Match": str(s["version"])},
            )
        )


async def test_booking_settings_are_checked(api):
    await api.login("demo.manager")
    settings = {s["key"]: s for s in ok(await api.get("/api/v1/admin/master/settings"))}
    pct = settings["booking.emi_min_paid_percent"]
    assert pct["value"] == 50 and settings["booking.block_if_overdue"]["value"] is True
    r = await api.patch(
        f"/api/v1/admin/master/settings/{pct['id']}", json={"value": 120}, headers={"If-Match": str(pct["version"])}
    )
    assert r.status_code == 422 and r.json()["code"] == "SettingPercent"


# ------------------------------------------------------------------ cash (s.269ST)
async def test_cash_limit_and_admin_override(api):
    m = await active_member(api)
    await api.login("demo.finance")
    ok(await _pay(api, m["id"], "150000.00", method="CASH", type_code="EXTRA"), 201)  # cash accepted again
    over = await _pay(api, m["id"], "50000.00", method="CASH", type_code="EXTRA")  # day total 2,00,000
    assert over.status_code == 422 and over.json()["code"] == "CashLimit"
    assert "would total ₹2,00,000.00" in over.json()["detail"] and over.json()["can_override"] is False
    big = await _pay(api, m["id"], "200000.00", method="CASH", type_code="EXTRA", cash_override_reason="Finance asks")
    assert big.status_code == 422 and big.json()["code"] == "CashLimit"  # FINANCE cannot override, even with a reason
    ok(await _pay(api, m["id"], "200000.00", type_code="EXTRA"), 201)  # a bank method is never limited

    await api.login("demo.manager")
    mgr = await _pay(api, m["id"], "200000.00", method="CASH", type_code="EXTRA", cash_override_reason="Manager")
    assert mgr.status_code == 422  # MANAGEMENT does not hold payment.cash_override
    await api.login("demo.admin")
    no_reason = await _pay(api, m["id"], "200000.00", method="CASH", type_code="EXTRA")
    assert no_reason.status_code == 422 and no_reason.json()["can_override"] is True
    p = ok(
        await _pay(
            api,
            m["id"],
            "200000.00",
            method="CASH",
            type_code="EXTRA",
            cash_override_reason="Court-ordered settlement paid in cash; CA advised",
        ),
        201,
    )
    log = ok(
        await api.post("/api/v1/activity-log/search", json={"member_id": m["id"], "action": "CASH_LIMIT_OVERRIDE"})
    )
    rows = log["items"] if isinstance(log, dict) else log
    assert any(p["payment"]["receipt_number"] in r["summary"] and "CA advised" in r["summary"] for r in rows)


# ------------------------------------------------------------------ ASF part payments
async def test_asf_part_payments_gate_confirmation_and_add_up(api):
    m = await active_member(api)
    ci = today_ist() + timedelta(days=30)
    await api.login("demo.reservations")
    r = ok(await api.post(f"/api/v1/members/{m['id']}/reservations", json=await booking(api, ci, 2)), 201)
    ok(await api.post(f"/api/v1/reservations/{r['id']}/status", json={"to_status": "APPROVED"}))
    [charge] = await _asf(api, r["id"])
    base, gst = Decimal(charge["base"]), Decimal(charge["gst"])
    await api.login("demo.finance")
    first = ok(await _pay(api, m["id"], "5000.00", type_code="ASF", asf_charge_id=charge["id"]), 201)["payment"]
    assert first["gst_amount"] == "250.00" and first["total_amount"] == "5250.00"
    asf = {y["membership_year"]: y for y in ok(await api.get(f"/api/v1/members/{m['id']}/asf"))}[ci.year]
    assert asf["display_status"] == "PART_PAID" and asf["amount_paid"] == "5250.00"
    assert Decimal(asf["balance"]) == base + gst - Decimal("5250.00")
    assert Decimal(asf["balance_base"]) == base - Decimal("5000.00")
    too_much = await _pay(api, m["id"], str(base), type_code="ASF", asf_charge_id=charge["id"])
    assert too_much.status_code == 422 and too_much.json()["code"] == "AsfOverpayment"

    await api.login("demo.reservations")
    x = await api.post(
        f"/api/v1/reservations/{r['id']}/status", json={"to_status": "CONFIRMED", "confirmation_number": "C1"}
    )
    assert x.status_code == 422 and x.json()["code"] == "ConfirmationBlocked"
    assert f"ASF not fully paid for membership year(s) {ci.year} (balance ₹" in x.json()["detail"]

    await api.login("demo.finance")
    last = ok(await _pay(api, m["id"], asf["balance_base"], type_code="ASF", asf_charge_id=charge["id"]), 201)[
        "payment"
    ]
    assert Decimal(first["gst_amount"]) + Decimal(last["gst_amount"]) == gst  # the parts add up exactly
    asf = {y["membership_year"]: y for y in ok(await api.get(f"/api/v1/members/{m['id']}/asf"))}[ci.year]
    assert asf["display_status"] == "PAID" and asf["balance"] == "0.00"
    await api.login("demo.reservations")
    ok(
        await api.post(
            f"/api/v1/reservations/{r['id']}/status", json={"to_status": "CONFIRMED", "confirmation_number": "C1"}
        )
    )


async def test_part_paid_asf_on_cancellation_keeps_a_credit(api):
    m = await active_member(api)
    ci = today_ist() + timedelta(days=30)
    await api.login("demo.reservations")
    r1 = ok(await api.post(f"/api/v1/members/{m['id']}/reservations", json=await booking(api, ci, 2)), 201)
    [charge] = await _asf(api, r1["id"])
    await api.login("demo.finance")
    ok(await _pay(api, m["id"], "4000.00", type_code="ASF", asf_charge_id=charge["id"]), 201)  # 4,200 with GST
    await api.login("demo.reservations")
    cancel = await _reason(api)
    out = ok(
        await api.post(
            f"/api/v1/reservations/{r1['id']}/status",
            json={"to_status": "CANCELLED", "reason_id": cancel["id"], "reason_text": "Changed plans"},
        )
    )
    assert out["asf_withdrawn"] == [ci.year]
    await api.login("demo.finance")
    asf = {y["membership_year"]: y for y in ok(await api.get(f"/api/v1/members/{m['id']}/asf"))}[ci.year]
    assert asf["display_status"] == "WITHDRAWN_WITH_CREDIT" and asf["credit"] == "4200.00" and asf["balance"] == "0.00"
    summary = ok(await api.get(f"/api/v1/members/{m['id']}/finance-summary"))
    assert summary["totals"]["outstanding"]["ASF"] == {}  # the unpaid balance is no longer owed
    await api.login("demo.manager")
    log = ok(await api.post("/api/v1/activity-log/search", json={"member_id": m["id"], "action": "ASF_WITHDRAWN"}))
    rows = log["items"] if isinstance(log, dict) else log
    assert any("4200.00 INR already paid is kept as a credit" in x["summary"] for x in rows)

    # booking again in that year: the same charge is raised again and the credit counts towards it
    await api.login("demo.reservations")
    q = await _quote(api, m["id"], ci + timedelta(days=3))
    [preview] = q["asf"]
    assert preview["credit"] == "4200.00" and Decimal(preview["balance"]) == Decimal(preview["total"]) - Decimal("4200")
    r2 = ok(
        await api.post(f"/api/v1/members/{m['id']}/reservations", json=await booking(api, ci + timedelta(days=3), 2)),
        201,
    )
    [again] = await _asf(api, r2["id"])
    assert again["id"] == charge["id"] and again["status"] == "RAISED" and again["amount_paid"] == "4200.00"
    await api.login("demo.finance")
    asf = {y["membership_year"]: y for y in ok(await api.get(f"/api/v1/members/{m['id']}/asf"))}[ci.year]
    assert asf["display_status"] == "PART_PAID" and asf["credit"] == "0.00"
    ok(await _pay(api, m["id"], asf["balance_base"], type_code="ASF", asf_charge_id=charge["id"]), 201)
    asf = {y["membership_year"]: y for y in ok(await api.get(f"/api/v1/members/{m['id']}/asf"))}[ci.year]
    assert asf["display_status"] == "PAID"


# ------------------------------------------------------------------ Sales report access
async def test_sales_sees_the_sales_performance_report_only(api):
    await api.login("demo.sales")
    cat = ok(await api.get("/api/v1/reports"))
    assert [c["code"] for c in cat["reports"]] == ["sales"]
    ok(await api.post("/api/v1/reports/sales", json={"preset": "this_month"}))
    r = await api.post("/api/v1/reports/collections", json={"preset": "this_month"})
    assert r.status_code == 403
    assert (await api.post("/api/v1/reports/collections/export", json={"preset": "this_month"})).status_code == 403
    assert (await api.post("/api/v1/reports/performance", json={})).status_code == 403
    me = ok(await api.get("/api/v1/auth/me"))
    assert "report.sales" in me["permissions"] and "report.view" not in me["permissions"]


# ------------------------------------------------------------------ night rules
def _table_xlsx(overrides: dict[tuple[str, str], object] | None = None) -> bytes:
    from openpyxl import Workbook

    from app.admin.night_rules import club8_v3_table, combos

    every = combos(("CLASSIC", "PREMIUM", "SUPREME"), ("BLUE", "WHITE", "RED"), ("T0", "T1"))
    unit = {"T0": "Studio", "T1": "One-bedroom"}

    def name(x: tuple[str, str, str], sep: str) -> str:
        return sep.join([x[0].title(), x[1].title(), unit[x[2]]])

    table = club8_v3_table()
    wb = Workbook()
    ws = wb.active
    ws.title = "Full table (per night)"
    ws["A1"] = "Bought ↓ / Booking →"
    for j, k in enumerate(every, start=2):
        ws.cell(1, j, name(k, "\n"))
    for i, b in enumerate(every, start=2):
        ws.cell(i, 1, name(b, " "))
        for j, k in enumerate(every, start=2):
            ws.cell(i, j, (overrides or {}).get((name(b, " "), name(k, " ")), float(table[(b, k)])))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def _upload(api, start: str, *, dry_run: bool, overrides: dict[tuple[str, str], object] | None = None):
    xlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return await api.post(
        "/api/v1/admin/night-rules/import",
        data={"effective_from": start, "dry_run": str(dry_run).lower()},
        files={"file": ("table.xlsx", _table_xlsx(overrides), xlsx)},
    )


async def test_night_rules_import_checks_then_loads(api):
    start = (today_ist() + timedelta(days=400)).isoformat()
    cell = ("Classic Red Studio", "Premium Red Studio")
    await api.login("demo.reservations")
    assert (await _upload(api, start, dry_run=True)).status_code == 403  # admin.rates only

    await api.login("demo.manager")
    bad = ok(await _upload(api, start, dry_run=False, overrides={cell: "x"}))
    assert bad["error_count"] == 1 and "'x' is not a number" in bad["errors"][0] and not bad["loaded"]
    # the demo seed is Club8's v3 table, so the same table changes nothing; one changed cell is reported
    dry = ok(await _upload(api, start, dry_run=True, overrides={cell: "5/2"}))
    assert dry["cells"] == 324 and dry["changed"] == 1 and dry["unchanged"] == 323 and not dry["loaded"]
    assert dry["changes"] == [
        {"bought": "Classic Red Studio", "booked": "Premium Red Studio", "from": "2", "to": "2.5"}
    ]
    loaded = ok(await _upload(api, start, dry_run=False, overrides={cell: "5/2"}))
    assert loaded["loaded"] and loaded["closed"] >= 324
    rows = ok(await api.get("/api/v1/admin/master/deduction-matrix"))
    new = [x for x in rows if x["effective_from"] == start]
    assert len(new) == 324

    def key(x: dict) -> tuple[str, ...]:
        cols = ("purchased_category", "purchased_season", "purchased_unit_type")
        return tuple(x[c] for c in (*cols, "booked_category", "booked_season", "booked_unit_type"))

    [row] = [x for x in new if key(x) == ("CLASSIC", "RED", "T0", "PREMIUM", "RED", "T0")]
    assert Decimal(row["multiplier"]) == Decimal("2.5")
    again = ok(await _upload(api, start, dry_run=True))
    assert again["error_count"] == 1 and "already exist" in again["errors"][0]


async def test_quote_prices_each_night_in_its_own_season(api):
    # Premium Red Studio member (helpers.member_payload) at the Premium Goa property: Red nights cost 1,
    # lower seasons give nothing back, so a stay across White and Red uses 1 per night.
    m = await active_member(api)
    await api.login("demo.reservations")
    q = ok(  # the demo calendar has White to 19-12 and Red from 20-12 every year
        await api.post(
            f"/api/v1/members/{m['id']}/reservations/quote",
            json=await booking(api, today_ist().replace(month=12, day=18), 4),
        )
    )
    assert q["entitlement_nights_required"] == "4.0" and q["season_code"] == "RED"
    assert q["explanation"].startswith("4 night(s): 2 x WHITE 1 + 2 x RED 1 = 4.0 entitlement night(s)"), q[
        "explanation"
    ]
