"""Reports: every total checked against hand-computed figures on a small fictitious dataset (docs/DECISIONS.md D-REP-1).

Business date 16-11-2026 (tests/conftest.py), so "this month" is November 2026, "last month" October 2026.

The dataset belongs to one fictitious relationship manager made for this module, and every report is filtered by
that RM, so records other tests create in the shared database never change the expected figures:

* M1 (INR): bought 20-08-2026, 3,00,000 with 1,00,000 down; EMIs of 50,000 due 05-09, 05-10, 05-11 and 05-12.
  Paid 50,000 on 06-09, 20,000 on 10-10 and 30,000 on 12-11 (oldest first: September, then October).
* M2 (INR): bought 02-11-2026 for 1,50,000 paid in full; converted from lead L1. ASF 2026 (10,500, raised 03-11,
  unpaid, holding up reservation R1), ASF 2027 (10,500, raised 01-08, unpaid), ASF 2028 (10,500, raised 01-10, paid
  10-11). Ledger in November: 3 used, 2 from a saved year, 1 borrowed, 1.5 credited back, 4 expired. R2 cancelled on
  10-11 with 3 deducted, 1.5 returned, 1.5 forfeited. Default notice issued 06-11 (30,000, open).
* M3 (USD): bought 05-11-2026 for 5,000 paid in full; terminated on 08-11 (history row).
* M1 also has a default notice issued 07-11 (50,000), cured on 12-11.
* Leads entered in November with the RM as salesperson: L1 (became M2) and L2.
"""

from __future__ import annotations

import io
import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.timeutil import IST
from tests.integration.conftest import Api
from tests.integration.helpers import active_member, ok

pytestmark = pytest.mark.integration
D = Decimal


def _at(d: date, h: int = 10) -> datetime:
    return datetime.combine(d, time(h), IST)


@pytest_asyncio.fixture(scope="module")
async def ds(engine: Any) -> dict[str, Any]:
    from app.admin.models import PaymentMethod, Property, UnitType
    from app.auth.models import User
    from app.core.db import sessionmaker
    from app.entitlement.models import EntitlementLedger
    from app.finance.models import AsfCharge, DefaultNotice, Payment, ReservationAsfLink
    from app.leads.models import Lead
    from app.main import app
    from app.members.models import Member, MemberStatusHistory
    from app.reservations.models import Reservation, ReservationStatusHistory

    tag = uuid.uuid4().hex[:6]
    async with sessionmaker()() as s:
        rm = User(username=f"rep.reports.{tag}", full_name=f"Rekha Reports {tag}", password_hash="!")
        tm = User(username=f"tm.reports.{tag}", full_name=f"Tarun Teamlead {tag}", password_hash="!")
        s.add_all([rm, tm])
        await s.commit()
        rm_id, tm_id = rm.id, tm.id

    transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        api = Api(client)
        await api.login("demo.manager")
        card = next(m for m in ok(await api.get("/api/v1/admin/master/payment-methods")) if m["code"] == "CARD")
        people = {"relationship_manager_id": str(rm_id), "team_manager_id": str(tm_id)}

        def down(d: str, ref: str) -> dict[str, Any]:
            return {"payment_date": d, "transaction_ref": ref, "card_last4": "4242"}

        m1 = await active_member(
            api,
            **people,
            purchase_date="2026-08-20",
            purchase_price="300000.00",
            down_payment_amount="100000.00",
            down_payment=down("2026-08-20", f"R1-{tag}"),
            balance_mode="EMI",
            emi_amount="50000.00",
            emi_count=4,
            emi_start_month=9,
            emi_start_year=2026,
        )
        ok(await api.post(f"/api/v1/members/{m1['id']}/schedule", json={"due_day": 5}), 201)
        for amount, day in (("50000.00", "2026-09-06"), ("20000.00", "2026-10-10"), ("30000.00", "2026-11-12")):
            ok(
                await api.post(
                    f"/api/v1/members/{m1['id']}/payments",
                    json={
                        "payment_type_code": "MEMBERSHIP_EMI",
                        "base_amount": amount,
                        "payment_date": day,
                        "payment_method_id": card["id"],
                        "transaction_ref": f"E-{tag}-{day}",
                        "card_last4": "4242",
                    },
                ),
                201,
            )
        m2 = await active_member(
            api,
            **people,
            purchase_date="2026-11-02",
            purchase_price="150000.00",
            down_payment_amount="150000.00",
            down_payment=down("2026-11-02", f"R2-{tag}"),
        )
        m3 = await active_member(
            api,
            **people,
            currency="USD",
            purchase_date="2026-11-05",
            purchase_price="5000.00",
            down_payment_amount="5000.00",
            down_payment=down("2026-11-05", f"R3-{tag}"),
        )

    async with sessionmaker()() as s:
        m1_id, m2_id, m3_id = (uuid.UUID(m["id"]) for m in (m1, m2, m3))
        member2 = await s.get(Member, m2_id)
        assert member2 is not None
        prop = (await s.execute(select(Property).where(Property.code == "GOA-DEMO-PREM"))).scalar_one()
        studio = (await s.execute(select(UnitType).where(UnitType.code == "T0"))).scalar_one()
        method = (await s.execute(select(PaymentMethod).where(PaymentMethod.code == "CARD"))).scalar_one()

        l1 = Lead(lead_number=f"L-R1-{tag}", entry_date=date(2026, 11, 1), prospect_name="Lead One (fictitious)",
                  name_norm="lead one", mobile="+919000000001", salesperson_id=rm_id,
                  company_id=member2.company_id, status="CONVERTED", member_id=m2_id)  # fmt: skip
        l2 = Lead(lead_number=f"L-R2-{tag}", entry_date=date(2026, 11, 3), prospect_name="Lead Two (fictitious)",
                  name_norm="lead two", mobile="+919000000002", salesperson_id=rm_id,
                  company_id=member2.company_id, status="NEW")  # fmt: skip
        s.add_all([l1, l2])
        await s.flush()
        member2.source_lead_id = l1.id

        def asf(year: int, raised: date, paid: str, status: str) -> AsfCharge:
            return AsfCharge(member_id=m2_id, membership_year=year, raised_on=raised, reason="CURRENT",
                             base_amount=D("10000.00"), gst_rate=D("0.05"), gst_amount=D("500.00"),
                             total_amount=D("10500.00"), amount_paid=D(paid), status=status)  # fmt: skip

        a26, a27, a28 = (
            asf(2026, date(2026, 11, 3), "0", "RAISED"),
            asf(2027, date(2026, 8, 1), "0", "RAISED"),
            asf(2028, date(2026, 10, 1), "10500.00", "PAID"),
        )
        s.add_all([a26, a27, a28])
        await s.flush()
        s.add(
            Payment(
                member_id=m2_id,
                company_id=member2.company_id,
                payment_type_code="ASF",
                base_amount=D("10000.00"),
                gst_rate=D("0.05"),
                gst_amount=D("500.00"),
                total_amount=D("10500.00"),
                currency="INR",
                payment_date=date(2026, 11, 10),
                payment_method_id=method.id,
                transaction_ref=f"A-{tag}",
                card_last4="4242",
                receipt_number=f"RPT-{tag}-ASF",
                asf_charge_id=a28.id,
                asf_year=2028,
            )
        )

        def res(n: str, check_in: date, nights: int, status: str, **kw: Any) -> Reservation:
            return Reservation(reservation_number=f"R{n}-{tag}", member_id=m2_id, request_date=date(2026, 11, 1),
                               destination_id=prop.destination_id, property_id=prop.id,
                               resort_category_code="PREMIUM", season_code="RED", unit_type_id=studio.id, adults=2,
                               check_in=check_in, check_out=date.fromordinal(check_in.toordinal() + nights),
                               nights=nights, entitlement_nights=D(nights), status=status, **kw)  # fmt: skip

        r1 = res("1", date(2026, 11, 25), 3, "REQUESTED")
        cancelled = {"notice_days": 18, "tier_percent": "50", "deducted": "3.0", "credited": "1.5", "forfeited": "1.5"}
        r2 = res("2", date(2026, 11, 28), 2, "CANCELLED", cancellation=cancelled)
        s.add_all([r1, r2])
        await s.flush()
        s.add(ReservationAsfLink(reservation_id=r1.id, asf_charge_id=a26.id))
        s.add(ReservationStatusHistory(reservation_id=r2.id, from_status="CONFIRMED", to_status="CANCELLED",
                                       changed_at=_at(date(2026, 11, 10))))  # fmt: skip
        for i, (etype, origin, use, delta) in enumerate(
            [
                ("DEDUCTION", 2026, 2026, "-3"),
                ("DEDUCTION", 2025, 2026, "-2"),
                ("DEDUCTION", 2027, 2026, "-1"),
                ("CREDIT_BACK", 2026, 2026, "1.5"),
                ("EXPIRED", 2024, None, "-4"),
            ]
        ):
            s.add(EntitlementLedger(member_id=m2_id, origin_year=origin, use_year=use, entry_type=etype,
                                    delta=D(delta), idempotency_key=f"rpt:{tag}:{i}",
                                    created_at=_at(date(2026, 11, 10))))  # fmt: skip
        s.add(DefaultNotice(member_id=m2_id, issued_on=date(2026, 11, 6), deadline=date(2026, 11, 20),
                            amount_overdue=D("30000.00"), currency="INR", status="OPEN"))  # fmt: skip
        s.add(DefaultNotice(member_id=m1_id, issued_on=date(2026, 11, 7), deadline=date(2026, 11, 21),
                            amount_overdue=D("50000.00"), currency="INR", status="CURED",
                            resolved_at=_at(date(2026, 11, 12))))  # fmt: skip
        s.add(MemberStatusHistory(member_id=m3_id, from_status="DEFAULT_NOTICE", to_status="TERMINATED",
                                  changed_at=_at(date(2026, 11, 8)), reason="Fictitious termination"))  # fmt: skip
        await s.commit()
        r1_number = r1.reservation_number
    return {"rm": str(rm_id), "tm": str(tm_id), "m1": str(m1_id), "m2": str(m2_id), "m3": str(m3_id),
            "r1": r1_number, "rm_name": f"Rekha Reports {tag}", "tag": tag}  # fmt: skip


async def _run(api: Api, ds: dict[str, Any], code: str, **body: Any) -> dict[str, Any]:
    await api.login("demo.manager")
    body.setdefault("relationship_manager_id", ds["rm"])
    return ok(await api.post(f"/api/v1/reports/{code}", json=body))


def _section(rep: dict[str, Any], key: str) -> dict[str, Any]:
    return next(s for s in rep["sections"] if s["key"] == key)


def _totals(sec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {t.get("currency", "-"): t for t in sec["totals"]}


# ---------------------------------------------------------------- 1. Outstanding ASF
async def test_outstanding_asf(api: Api, ds: dict[str, Any]) -> None:
    rep = await _run(api, ds, "outstanding-asf", preset="custom", date_from="2026-01-01", date_to="2026-11-30")
    charges = _section(rep, "charges")
    assert {(r["membership_year"], r["outstanding"], r["ageing"]) for r in charges["rows"]} == {
        (2026, "10500.00", "0–30 days"),  # noqa: RUF001 - en dash as shown on screen
        (2027, "10500.00", "90+ days"),
    }
    assert next(r for r in charges["rows"] if r["membership_year"] == 2026)["blocking"] == ds["r1"]
    t = _totals(charges)["INR"]
    assert (t["amount"], t["paid"], t["outstanding"]) == ("21000.00", "0.00", "21000.00")
    ageing = {r["ageing"]: (r["count"], r["outstanding"]) for r in _section(rep, "ageing")["rows"]}
    assert ageing == {"0–30 days": (1, "10500.00"), "90+ days": (1, "10500.00")}  # noqa: RUF001
    # The member's ASF tab shows the same unpaid amount
    tab = ok(await api.get(f"/api/v1/members/{ds['m2']}/asf"))
    unpaid = sum(
        (D(y["charge"]["total_amount"]) - D(y["charge"]["amount_paid"]) for y in tab if y["status"] == "RAISED"), D(0)
    )
    assert unpaid == D(t["outstanding"])
    # This month: only the charge raised in November
    month = await _run(api, ds, "outstanding-asf", preset="this_month")
    assert _totals(_section(month, "charges"))["INR"]["outstanding"] == "10500.00"


# ---------------------------------------------------------------- 2. Pending and overdue payments
async def test_pending_and_overdue_payments(api: Api, ds: dict[str, Any]) -> None:
    rep = await _run(api, ds, "pending-payments", preset="this_month")
    rows = _section(rep, "instalments")["rows"]
    assert [(r["due_date"], r["due"], r["paid"], r["balance"], r["state"], r["days_overdue"]) for r in rows] == [
        ("2026-11-05", "50000.00", "0.00", "50000.00", "Overdue", 11)
    ]
    by_rm = _section(rep, "by_rm")["rows"]
    assert [(r["rm"], r["count"], r["balance"], r["overdue"]) for r in by_rm] == [
        (ds["rm_name"], 1, "50000.00", "50000.00")
    ]
    # The member's Finance tab: the same overdue amount
    summary = ok(await api.get(f"/api/v1/members/{ds['m1']}/finance-summary"))
    assert summary["totals"]["overdue"]["MEMBERSHIP_EMI"]["INR"] == "50000.00"

    # Last month: what was owed on 31-10 (October's EMI was part-paid then; the rest came on 12-11)
    oct_ = await _run(api, ds, "pending-payments", preset="last_month")
    rows = _section(oct_, "instalments")["rows"]
    assert [(r["due_date"], r["paid"], r["balance"], r["days_overdue"]) for r in rows] == [
        ("2026-10-05", "20000.00", "30000.00", 26)
    ]
    # A range running into December: December's EMI is "Due", November's is overdue
    ahead = await _run(api, ds, "pending-payments", preset="custom", date_from="2026-11-01", date_to="2026-12-31")
    t = _totals(_section(ahead, "instalments"))["INR"]
    assert (t["due"], t["balance"]) == ("100000.00", "100000.00")
    assert _totals(_section(ahead, "by_tm"))["INR"]["overdue"] == "50000.00"


# ---------------------------------------------------------------- 3. Collections
async def test_collections(api: Api, ds: dict[str, Any]) -> None:
    rep = await _run(api, ds, "collections", preset="this_month")
    by_type = {(r["payment_type"], r["currency"]): (r["count"], r["base"], r["gst"], r["total"])
               for r in _section(rep, "by_type")["rows"]}  # fmt: skip
    assert by_type == {
        ("Annual Subscription Fee", "INR"): (1, "10000.00", "500.00", "10500.00"),
        ("Down payment", "INR"): (1, "150000.00", "0.00", "150000.00"),
        ("Down payment", "USD"): (1, "5000.00", "0.00", "5000.00"),
        ("Membership EMI", "INR"): (1, "30000.00", "0.00", "30000.00"),
    }
    totals = _totals(_section(rep, "by_type"))
    assert set(totals) == {"INR", "USD"}  # one total per currency, never added together
    assert (totals["INR"]["count"], totals["INR"]["base"], totals["INR"]["gst"], totals["INR"]["total"]) == (
        3, "190000.00", "500.00", "190500.00"
    )  # fmt: skip
    assert totals["USD"]["total"] == "5000.00"
    for key in ("by_method", "by_company", "payments"):
        assert _totals(_section(rep, key))["INR"]["total"] == "190500.00"
    assert _section(rep, "payments")["total_rows"] == 4
    oct_ = await _run(api, ds, "collections", preset="last_month")
    assert _totals(_section(oct_, "by_type"))["INR"]["total"] == "20000.00"


# ---------------------------------------------------------------- 4. Sales performance
async def test_sales_performance(api: Api, ds: dict[str, Any]) -> None:
    rep = await _run(api, ds, "sales", preset="this_month")
    by_rm = {(r["rm"], r["currency"]): (r["count"], r["value"]) for r in _section(rep, "by_rm")["rows"]}
    assert by_rm == {(ds["rm_name"], "INR"): (1, "150000.00"), (ds["rm_name"], "USD"): (1, "5000.00")}
    by_consultant = {(r["consultant"], r["currency"]) for r in _section(rep, "by_consultant")["rows"]}
    assert by_consultant == {(ds["rm_name"], "INR"), ("(no lead)", "USD")}
    conv = _section(rep, "conversion")
    assert [(r["salesperson"], r["leads"], r["converted"], r["rate"]) for r in conv["rows"]] == [
        (ds["rm_name"], 2, 1, "50.0")
    ]
    assert _section(rep, "memberships")["total_rows"] == 2
    t = _totals(_section(rep, "by_unit_type"))
    assert (t["INR"]["value"], t["USD"]["value"]) == ("150000.00", "5000.00")
    assert _section(await _run(api, ds, "sales", preset="last_month"), "memberships")["total_rows"] == 0


# ---------------------------------------------------------------- 5. Nights and reservations
async def test_nights_and_reservations(api: Api, ds: dict[str, Any]) -> None:
    rep = await _run(api, ds, "nights", preset="this_month")
    mv = _section(rep, "movements")["totals"][0]
    assert {k: mv[k] for k in ("used", "saved", "borrowed", "credited", "expired", "forfeited")} == {
        "used": "3.0", "saved": "2.0", "borrowed": "1.0", "credited": "1.5", "expired": "4.0", "forfeited": "1.5"
    }  # fmt: skip
    st = {r["status"]: (r["count"], r["stay_nights"]) for r in _section(rep, "by_status")["rows"]}
    assert st == {"Cancelled": (1, 2), "Requested": (1, 3)}
    canc = _section(rep, "cancellations")
    assert [(r["cancelled_on"], r["notice_days"], r["tier"], r["deducted"], r["credited"], r["forfeited"])
            for r in canc["rows"]] == [("2026-11-10", 18, "50%", "3.0", "1.5", "1.5")]  # fmt: skip
    up = _section(rep, "upcoming")
    assert [(r["count"], r["stay_nights"], r["first_check_in"]) for r in up["rows"]] == [(1, 3, "2026-11-25")]


# ---------------------------------------------------------------- 6. Default notices and terminations
async def test_notices_and_terminations(api: Api, ds: dict[str, Any]) -> None:
    rep = await _run(api, ds, "notices", preset="this_month")
    out = {r["outcome"]: (r["count"], r["amount"]) for r in _section(rep, "by_outcome")["rows"]}
    assert out == {"Open (deadline running)": (1, "30000.00"), "Paid within the deadline": (1, "50000.00")}
    t = _totals(_section(rep, "notices"))["INR"]
    assert t["amount"] == "80000.00"
    cured = next(r for r in _section(rep, "notices")["rows"] if r["outcome"].startswith("Paid"))
    assert cured["resolved_on"] == "2026-11-12"
    terms = _section(rep, "terminations")
    assert terms["total_rows"] == 1 and terms["rows"][0]["terminated_on"] == "2026-11-08"


# ---------------------------------------------------------------- Dashboard: Performance
async def test_performance_headline_and_trend(engine: Any, ds: dict[str, Any]) -> None:
    from app.core.db import sessionmaker
    from app.core.scope import Scope
    from app.reports import periods, queries

    today = date(2026, 11, 16)
    f = queries.Filters(periods.month(today), today, Scope("ALL", uuid.uuid4()), rm_id=uuid.UUID(ds["rm"]))
    async with sessionmaker()() as s:
        p = await queries.performance(s, f, "MONTH")
    h = p["headline"]
    coll = {c["currency"]: c for c in h["collections"]}
    assert (coll["INR"]["current"], coll["INR"]["previous"], coll["INR"]["change_pct"]) == (
        "190500.00", "20000.00", "852.5"
    )  # fmt: skip
    assert (coll["USD"]["current"], coll["USD"]["change_pct"]) == ("5000.00", None)
    assert (h["new_memberships"]["current"], h["new_memberships"]["previous"]) == (2, 0)
    # ASF owed today 21,000; on 31-10 also 21,000 (2027 unpaid, and 2028 paid only on 10-11)
    assert [(a["current"], a["previous"]) for a in h["outstanding_asf"]] == [("21000.00", "21000.00")]
    od = h["overdue_emis"]
    assert (od["current"], od["previous"], od["amount"][0]["current"], od["amount"][0]["previous"]) == (
        1, 1, "50000.00", "30000.00"
    )  # fmt: skip
    trend = {t["month"]: t for t in p["charts"]["overdue_trend"]}
    assert trend["2026-09"]["count"] == 0  # September's EMI was paid the day after it fell due
    assert trend["2026-10"]["amount"] == {"INR": "30000.00"}
    assert trend["2026-11"]["amount"] == {"INR": "50000.00"}
    assert p["months"][0] == "2025-12" and p["months"][-1] == "2026-11"
    assert p["charts"]["collections"]["INR"]["2026-11"] == {
        "ASF": "10500.00", "Down payment": "150000.00", "EMI": "30000.00"
    }  # fmt: skip
    assert p["charts"]["payment_groups"] == ["Down payment", "EMI", "ASF", "Booking charges", "Other"]
    assert p["charts"]["new_memberships"]["2026-11"]["count"] == 2


# ---------------------------------------------------------------- record access, permissions, exports
async def test_reports_follow_the_record_scope(engine: Any, ds: dict[str, Any]) -> None:
    """Own records only: the RM sees their members' figures; another user with that scope sees none of them."""
    from app.core.db import sessionmaker
    from app.core.scope import Scope
    from app.reports import periods, queries

    today = date(2026, 11, 16)
    period = periods.month(today)
    async with sessionmaker()() as s:
        own = await queries.collections(s, queries.Filters(period, today, Scope("OWN", uuid.UUID(ds["rm"]))))
        other = await queries.collections(s, queries.Filters(period, today, Scope("OWN", uuid.uuid4())))
        team = await queries.sales(s, queries.Filters(
            period, today, Scope("TEAM", uuid.uuid4(), chain=frozenset({uuid.UUID(ds["tm"])}))))  # fmt: skip
    assert {t["currency"]: t["total"] for t in own.sections[0].totals} == {
        "INR": D("190500.00"), "USD": D("5000.00")
    }  # fmt: skip
    assert other.sections[0].rows == [] and other.sections[0].totals == []
    assert other.filters[-1] == "Records: own records only"
    assert {(r["tm"], r["currency"]) for r in team.sections[1].rows} >= {(f"Tarun Teamlead {ds['tag']}", "INR")}


async def test_report_permission(api: Api, ds: dict[str, Any]) -> None:
    await api.login("demo.sales")  # Sales has no report.view (OPEN_QUESTIONS 43)
    r = await api.post("/api/v1/reports/collections", json={"preset": "this_month"})
    assert r.status_code == 403
    await api.login("demo.finance")
    ok(await api.post("/api/v1/reports/collections", json={"preset": "this_month"}))
    cat = ok(await api.get("/api/v1/reports"))
    assert [c["code"] for c in cat["reports"]] == [
        "outstanding-asf", "pending-payments", "collections", "sales", "nights", "notices"
    ]  # fmt: skip
    bad = await api.post("/api/v1/reports/collections", json={"preset": "custom", "date_from": "2026-11-30"})
    assert bad.status_code == 422
    assert (await api.post("/api/v1/reports/nope", json={})).status_code == 404


async def test_exports_are_logged_and_match_the_screen(api: Api, ds: dict[str, Any]) -> None:
    from openpyxl import load_workbook

    await api.login("demo.manager")
    body = {"preset": "this_month", "relationship_manager_id": ds["rm"]}
    x = await api.post("/api/v1/reports/collections/export", json={**body, "fmt": "xlsx"})
    assert x.status_code == 200, x.text
    assert 'filename="collections-2026-11-01-to-2026-11-30.xlsx"' in x.headers["content-disposition"]
    ws = load_workbook(io.BytesIO(x.content)).active
    cells = [[c.value for c in row] for row in ws.iter_rows()]
    assert cells[0][0] == "Collections"
    header = next(r for r in cells if r[0] == "Payment type")
    total_inr = next(r for r in cells if r[0] == "Total (INR)")  # the first section: by payment type
    assert header[:6] == ["Payment type", "Currency", "Payments", "Base", "GST", "Total"]
    assert total_inr[5] == 190500  # same total as on screen, stored as a number (not text)
    assert any(r[0] == "Total (USD)" for r in cells)

    p = await api.post("/api/v1/reports/outstanding-asf/export", json={**body, "fmt": "pdf"})
    assert p.status_code == 200 and p.content.startswith(b"%PDF")
    log = ok(await api.post("/api/v1/activity-log/search", json={"action": "EXPORT", "entity_type": "reports"}))
    summaries = [i["summary"] for i in log["items"]]
    assert any("Collections report" in s and "XLSX" in s for s in summaries)
    assert any("Outstanding ASF report" in s and "PDF" in s for s in summaries)


async def test_report_pdf_html_uses_one_letterhead(engine: Any, ds: dict[str, Any]) -> None:
    """One company: its letterhead; both companies: a plain header, so one brand never heads the other's figures."""
    from app.admin.models import Company
    from app.core.db import sessionmaker
    from app.core.scope import Scope
    from app.reports import periods, queries, render

    today = date(2026, 11, 16)
    async with sessionmaker()() as s:
        rep = await queries.collections(s, queries.Filters(periods.month(today), today, Scope("ALL", uuid.uuid4()),
                                                           rm_id=uuid.UUID(ds["rm"])))  # fmt: skip
        club8 = (await s.execute(select(Company).where(Company.code == "CLUB8"))).scalar_one()
        branded, plain = render.to_html(rep, club8), render.to_html(rep, None)
    assert '<table class="letterhead">' in branded and club8.legal_name in branded
    assert '<table class="letterhead">' not in plain and "Club8 CRM report" in plain
    assert "₹1,90,500.00" in branded and "USD 5,000.00" in branded
