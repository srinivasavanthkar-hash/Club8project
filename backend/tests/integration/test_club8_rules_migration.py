"""Migration 0014 (Club8 rules, 10-12-2026) on an existing database: night-rule multipliers widened to 8 decimals, Cash
active again, `payment.cash_override` for ADMIN only, `report.sales` for SALES (and ADMIN, MANAGEMENT), the three new
settings; the downgrade puts it all back. Own throwaway database, fictitious rows."""

import os
import uuid
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.integration.test_number_series_migration import _insert

pytestmark = pytest.mark.integration


async def test_migration_0014_club8_rules(admin_url: str) -> None:
    from alembic.config import Config

    from alembic import command

    dbname = f"crm_mig_{uuid.uuid4().hex[:8]}"
    admin = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    async with admin.connect() as c:
        await c.execute(text(f'CREATE DATABASE "{dbname}"'))
    eng = create_async_engine(f"{admin_url.rpartition('/')[0]}/{dbname}")
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "..", "alembic"))

    def run(fn: Any, target: str) -> Any:
        def go(sync_conn: Any) -> None:
            cfg.attributes["connection"] = sync_conn
            fn(cfg, target)

        return go

    async def grants(c: Any) -> dict[str, set[str]]:
        rows = await c.execute(
            text(
                "SELECT p.code, r.code FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                "JOIN permissions p ON p.id = rp.permission_id "
                "WHERE p.code IN ('payment.cash_override', 'report.sales')"
            )
        )
        out: dict[str, set[str]] = {}
        for perm, role in rows:
            out.setdefault(perm, set()).add(role)
        return out

    async def facts(c: Any) -> dict[str, Any]:
        col = (
            await c.execute(
                text(
                    "SELECT numeric_precision, numeric_scale FROM information_schema.columns "
                    "WHERE table_name = 'deduction_matrix' AND column_name = 'multiplier'"
                )
            )
        ).one()
        cash = (await c.execute(text("SELECT is_active, name FROM payment_methods WHERE code = 'CASH'"))).one()
        settings = dict(
            (
                await c.execute(
                    text(
                        "SELECT key, value FROM system_settings WHERE key LIKE 'booking.%' OR key LIKE 'finance.cash%'"
                    )
                )
            ).all()
        )
        mult = (await c.execute(text("SELECT multiplier FROM deduction_matrix"))).scalar_one()
        return {"col": tuple(col), "cash": tuple(cash), "settings": settings, "grants": await grants(c), "mult": mult}

    try:
        async with eng.begin() as c:
            await c.run_sync(run(command.upgrade, "0013"))
            # as on a database created before 0014 (the baseline builds today's metadata)
            await c.execute(text("ALTER TABLE deduction_matrix ALTER COLUMN multiplier TYPE numeric(6,3)"))
            for role in ("ADMIN", "MANAGEMENT", "SALES", "FINANCE"):
                await _insert(c, "roles", {"code": role, "name": role.title()})
            await _insert(c, "payment_methods", {"code": "CASH", "name": "Cash (disabled: agreement accepts no cash)",
                                                 "is_active": False})  # fmt: skip
            await _insert(c, "deduction_matrix", {"multiplier": Decimal("0.333"), "effective_from": date(2026, 1, 1)})
        async with eng.begin() as c:
            await c.run_sync(run(command.upgrade, "0014"))
        await eng.dispose()  # a column type changed: no cached statement plans
        async with eng.connect() as c:
            after = await facts(c)
        assert after["col"] == (12, 8)
        assert after["mult"] == Decimal("0.33300000")  # existing rules keep their value
        assert after["cash"] == (True, "Cash")
        assert after["grants"] == {"payment.cash_override": {"ADMIN"}, "report.sales": {"ADMIN", "MANAGEMENT", "SALES"}}
        assert after["settings"] == {
            "booking.block_if_overdue": True,
            "booking.emi_min_paid_percent": 50,
            "finance.cash_limit_inr": "200000",
        }

        async with eng.begin() as c:
            await c.run_sync(run(command.downgrade, "0013"))
        await eng.dispose()
        async with eng.connect() as c:
            before = await facts(c)
        assert before["col"] == (6, 3) and before["cash"] == (False, "Cash (disabled: agreement accepts no cash)")
        assert before["grants"] == {} and before["settings"] == {}
        async with eng.begin() as c:  # and up again
            await c.run_sync(run(command.upgrade, "0014"))
    finally:
        await eng.dispose()
        async with admin.connect() as c:
            await c.execute(text(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)'))
        await admin.dispose()
