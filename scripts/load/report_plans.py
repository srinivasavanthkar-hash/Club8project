"""Query plans for the heaviest reports on 50,000 FICTITIOUS members (docs/DECISIONS.md D-REP-1).

Starts its own throwaway PostgreSQL 16 container (testcontainers; never crm_local or the demo database), builds the
schema with Alembic, seeds the demo master data, then generates fictitious volume with Core inserts:

* 50,000 members over 20 relationship managers (5 of them in one team), bought April 2024 - October 2026
* EMI schedules of 12 instalments for 70% of them (420,000 instalments), most past ones paid, some part-paid
* a down payment per member and one payment per paid instalment, each allocated (about 330,000 payments)
* ASF for 2025 (paid) and 2026 (30% still unpaid) per member (100,000 charges)

It then runs the Pending and overdue payments and the Collections reports for this financial year, as an "All
records" user and as a team manager ("Own team"), and prints EXPLAIN (ANALYZE, BUFFERS) for every query they send.

    cd backend && python ../scripts/load/report_plans.py [--members 50000] > plans.txt
"""

from __future__ import annotations

import argparse
import asyncio
import os
import random
import sys
import time
import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))
for k, v in {
    "CRM_ENV": "test",
    "CRM_BLOB_PROVIDER": "memory",
    "CRM_VIRUS_SCAN_PROVIDER": "none",
    "CRM_EMAIL_PROVIDER": "memory",
    "CRM_PDF_ENGINE": "test_stub",
    "CRM_FIXED_TODAY": "2026-11-16",
    "CRM_PASSWORD_BREACH_API_ENABLED": "false",
}.items():
    os.environ.setdefault(k, v)

TODAY = date(2026, 11, 16)
BATCH = 5000


def months_after(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 5)


async def generate(conn: Any, n: int) -> uuid.UUID:
    """Returns the team manager's id. Fictitious names, numbers and emails only."""
    from sqlalchemy import insert, select, text

    from app.admin.models import Company, MembershipNumberSeries, PaymentMethod, ResortCategory, Season, UnitType
    from app.auth.models import User
    from app.finance.models import AsfCharge, Payment, PaymentAllocation, PaymentSchedule, ScheduleInstalment
    from app.members.models import Member, MemberApplicant

    rng = random.Random(7)  # noqa: S311 - fictitious volume data, not security

    async def first(q: Any) -> Any:
        return (await conn.execute(q)).scalar_one()

    company = await first(select(Company.id).where(Company.code == "CLUB8"))
    series = await first(select(MembershipNumberSeries.id).where(MembershipNumberSeries.company_id == company).limit(1))
    cat = await first(select(ResortCategory.id).where(ResortCategory.code == "PREMIUM"))
    season = await first(select(Season.id).where(Season.code == "RED"))
    unit = await first(select(UnitType.id).where(UnitType.code == "T0"))
    upi = await first(select(PaymentMethod.id).where(PaymentMethod.code == "UPI"))

    tm = uuid.uuid4()
    users = [
        {"id": tm, "username": "load.tm", "full_name": "Load Team Manager", "password_hash": "!", "reports_to_id": None}
    ]
    # executemany needs the same keys in every row: payments that are not ASF say so explicitly
    not_asf = {"gst_rate": Decimal(0), "asf_charge_id": None, "asf_year": None}
    rms = [uuid.uuid4() for _ in range(20)]
    users += [
        {"id": u, "username": f"load.rm{i}", "full_name": f"Load RM {i}", "password_hash": "!",
         "reports_to_id": tm if i < 5 else None}
        for i, u in enumerate(rms)
    ]  # fmt: skip
    await conn.execute(insert(User), users)

    receipt = 0
    for start in range(0, n, BATCH):
        members, apps, scheds, insts, pays, allocs, asf = [], [], [], [], [], [], []
        for i in range(start, min(start + BATCH, n)):
            mid = uuid.uuid4()
            bought = date(2024, 4, 1) + timedelta(days=rng.randint(0, 940))
            emi = i % 10 < 7
            members.append({
                "id": mid, "company_id": company, "membership_number": f"LOAD-{i:06d}", "membership_seq": f"{i:06d}",
                "number_series_id": series, "status": "ACTIVE", "email": f"load{i}@example.com",
                "address_line1": "1 Load Street", "city": "Pune", "purchase_date": bought, "tenure_years": 10,
                "first_year_of_use": 2025, "last_year_of_use": 2034, "resort_category_id": cat, "season_id": season,
                "unit_type_id": unit, "nights_per_year": Decimal(7), "currency": "INR",
                "purchase_price": Decimal(300000), "admin_fees": Decimal(0), "total_price": Decimal(300000),
                "down_payment_amount": Decimal(60000) if emi else Decimal(300000),
                "balance": Decimal(240000) if emi else Decimal(0), "balance_mode": "EMI" if emi else "NONE",
                "relationship_manager_id": rms[i % 20], "team_manager_id": rms[(i // 7) % 20],
            })  # fmt: skip
            apps.append({"id": uuid.uuid4(), "member_id": mid, "position": 1, "full_name": f"Load Member {i}",
                         "name_norm": f"load member {i}", "dob": date(1980, 1, 1),
                         "mobile": f"+9190000{i % 100000:05d}"})  # fmt: skip
            receipt += 1
            pays.append({**not_asf, "id": uuid.uuid4(), "member_id": mid, "company_id": company,
                         "payment_type_code": "DOWN_PAYMENT",
                         "base_amount": members[-1]["down_payment_amount"], "gst_amount": Decimal(0),
                         "total_amount": members[-1]["down_payment_amount"], "currency": "INR",
                         "payment_date": bought, "payment_method_id": upi, "transaction_ref": f"L{receipt}",
                         "receipt_number": f"LOAD-{receipt:08d}"})  # fmt: skip
            if emi:
                sid = uuid.uuid4()
                first_due = months_after(bought, 1)
                scheds.append({"id": sid, "member_id": mid, "balance": Decimal(240000),
                               "emi_amount": Decimal(20000), "emi_count": 12, "start_year": first_due.year,
                               "start_month": first_due.month})  # fmt: skip
                for k in range(12):
                    due = months_after(bought, k + 1)
                    iid = uuid.uuid4()
                    paid = Decimal(0)
                    if due < TODAY and rng.random() < 0.9:
                        paid = Decimal(20000) if rng.random() < 0.9 else Decimal(8000)
                        receipt += 1
                        pid = uuid.uuid4()
                        pays.append({**not_asf, "id": pid, "member_id": mid, "company_id": company,
                                     "payment_type_code": "MEMBERSHIP_EMI", "base_amount": paid,
                                     "gst_amount": Decimal(0), "total_amount": paid, "currency": "INR",
                                     "payment_date": due + timedelta(days=rng.randint(0, 20)),
                                     "payment_method_id": upi, "transaction_ref": f"L{receipt}",
                                     "receipt_number": f"LOAD-{receipt:08d}"})  # fmt: skip
                        allocs.append({"id": uuid.uuid4(), "payment_id": pid, "instalment_id": iid, "amount": paid})
                    status = "PAID" if paid == 20000 else ("OVERDUE" if due < TODAY else "PENDING")
                    insts.append({"id": iid, "schedule_id": sid, "member_id": mid, "number": k + 1, "due_date": due,
                                  "amount_due": Decimal(20000), "amount_paid": paid, "status": status})  # fmt: skip
            for year, raised, unpaid in ((2025, date(2025, 2, 1), False), (2026, date(2026, 1, 15) + timedelta(
                    days=rng.randint(0, 300)), rng.random() < 0.3)):  # fmt: skip
                cid = uuid.uuid4()
                asf.append({"id": cid, "member_id": mid, "membership_year": year, "raised_on": raised,
                            "reason": "CURRENT", "base_amount": Decimal(15000), "gst_rate": Decimal("0.05"),
                            "gst_amount": Decimal(750), "total_amount": Decimal(15750),
                            "amount_paid": Decimal(0) if unpaid else Decimal(15750),
                            "status": "RAISED" if unpaid else "PAID"})  # fmt: skip
                if not unpaid:
                    receipt += 1
                    pays.append({"id": uuid.uuid4(), "member_id": mid, "company_id": company,
                                 "payment_type_code": "ASF", "base_amount": Decimal(15000),
                                 "gst_rate": Decimal("0.05"), "gst_amount": Decimal(750),
                                 "total_amount": Decimal(15750), "currency": "INR",
                                 "payment_date": raised + timedelta(days=5), "payment_method_id": upi,
                                 "transaction_ref": f"L{receipt}", "receipt_number": f"LOAD-{receipt:08d}",
                                 "asf_charge_id": cid, "asf_year": year})  # fmt: skip
        for model, rows in ((Member, members), (MemberApplicant, apps), (PaymentSchedule, scheds),
                            (ScheduleInstalment, insts), (AsfCharge, asf), (Payment, pays),
                            (PaymentAllocation, allocs)):  # fmt: skip
            for j in range(0, len(rows), BATCH):
                await conn.execute(insert(model), rows[j : j + BATCH])
        print(f"-- generated {min(start + BATCH, n):,} members", file=sys.stderr)
    await conn.execute(text("ANALYZE"))
    return tm


async def main(n: int) -> None:
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:16-alpine", driver="asyncpg") as pg:
        url = pg.get_connection_url()
        os.environ["CRM_DATABASE_URL"] = url
        from alembic.config import Config
        from sqlalchemy import event, text
        from sqlalchemy.ext.asyncio import create_async_engine

        from alembic import command
        from app.core.db import sessionmaker, set_engine
        from app.core.scope import Scope, reports_below
        from app.reports import periods, queries
        from app.seed_demo import seed_demo

        eng = create_async_engine(url, pool_size=2)
        root = os.path.join(os.path.dirname(__file__), "..", "..", "backend")
        cfg = Config(os.path.join(root, "alembic.ini"))
        cfg.set_main_option("script_location", os.path.join(root, "alembic"))

        def _upgrade(sync_conn: Any) -> None:
            cfg.attributes["connection"] = sync_conn
            command.upgrade(cfg, "head")

        async with eng.begin() as c:
            await c.run_sync(_upgrade)
        set_engine(eng)
        async with sessionmaker()() as s:
            await seed_demo(s)
            await s.commit()
        t0 = time.monotonic()
        async with eng.begin() as c:
            tm = await generate(c, n)
        print(f"-- data generated in {time.monotonic() - t0:.0f} s", file=sys.stderr)
        async with eng.connect() as c:
            tables = ("members", "schedule_instalments", "payments", "payment_allocations", "asf_charges")
            counts = {t: (await c.execute(text(f"SELECT count(*) FROM {t}"))).scalar_one() for t in tables}  # noqa: S608 - fixed names
        print("# Report query plans on fictitious volume")
        print("Rows: " + ", ".join(f"{t} {v:,}" for t, v in counts.items()))
        print(f"Business date {TODAY:%d-%m-%Y}; period: this financial year ({periods.financial_year(TODAY).label}).")

        captured: list[tuple[str, Any]] = []

        def capture(_conn: Any, _cur: Any, statement: str, params: Any, _ctx: Any, _many: bool) -> None:
            if statement.lstrip().upper().startswith("SELECT"):
                captured.append((statement, params))

        event.listen(eng.sync_engine, "before_cursor_execute", capture)
        async with sessionmaker()() as s:
            team = frozenset({tm} | await reports_below(s, tm))
        runs = [
            ("All records", Scope("ALL", uuid.uuid4())),
            ("Own team (a team manager with 5 relationship managers)", Scope("TEAM", tm, chain=team)),
        ]
        for report in ("pending-payments", "collections"):
            title, fn = queries.REPORTS[report]
            for who, scope in runs:
                captured.clear()
                f = queries.Filters(periods.financial_year(TODAY), TODAY, scope)
                async with sessionmaker()() as s:
                    t = time.monotonic()
                    await fn(s, f)
                    took = time.monotonic() - t
                print(f"\n## {title}, {who}: {len(captured)} queries, {took * 1000:.0f} ms in total\n")
                event.remove(eng.sync_engine, "before_cursor_execute", capture)
                async with eng.connect() as c:
                    for i, (stmt, params) in enumerate(captured, 1):
                        plan = (await c.exec_driver_sql("EXPLAIN (ANALYZE, BUFFERS) " + stmt, params)).all()
                        lines = [r[0] for r in plan]
                        print(f"### Query {i}: {stmt.split('FROM')[0][:110].strip()} ...")
                        print("```")
                        print("\n".join(lines))
                        print("```")
                event.listen(eng.sync_engine, "before_cursor_execute", capture)
        await eng.dispose()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--members", type=int, default=50_000)
    asyncio.run(main(p.parse_args().members))
