"""Migration 0011 on an existing database (docs/DECISIONS.md D-ACC-1): every role keeps seeing all records, existing
leads keep no company (listed in Admin), and only ADMIN and MANAGEMENT get export.all and member.reassign. A second run
changes nothing. Own throwaway database, fictitious rows."""

import os
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine

from tests.integration.test_number_series_migration import _insert

pytestmark = pytest.mark.integration

NEW = ("export.all", "member.reassign")


async def test_migration_0011_keeps_everything_visible(admin_url: str) -> None:
    from alembic.config import Config

    from alembic import command

    dbname = f"crm_mig_{uuid.uuid4().hex[:8]}"
    admin = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
    async with admin.connect() as c:
        await c.execute(text(f'CREATE DATABASE "{dbname}"'))
    eng = create_async_engine(f"{admin_url.rpartition('/')[0]}/{dbname}")
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "..", "alembic"))

    def migrate(target: str, down: bool = False) -> Any:
        def run(sync_conn: Any) -> None:
            cfg.attributes["connection"] = sync_conn
            (command.downgrade if down else command.upgrade)(cfg, target)

        return run

    async def grants(c: Any) -> set[tuple[str, str]]:
        rows = await c.execute(
            text(
                "SELECT r.code, p.code FROM role_permissions rp JOIN roles r ON r.id = rp.role_id "
                "JOIN permissions p ON p.id = rp.permission_id WHERE p.code IN ('export.all', 'member.reassign')"
            )
        )
        return {(a, b) for a, b in rows}

    try:
        async with eng.begin() as c:
            await c.run_sync(migrate("head"))
            await c.run_sync(migrate("0010", down=True))  # the shape before record-level access
            for code in ("ADMIN", "MANAGEMENT", "SALES"):
                await _insert(c, "roles", {"code": code, "name": code.title(), "is_system": True, "version": 1})
            user = await _insert(c, "users", {"username": "mig.user", "full_name": "Mig User", "version": 1})
            lead = await _insert(c, "leads", {"lead_number": "L-MIG-1", "prospect_name": "Old Lead", "version": 1})

        async with eng.begin() as c:
            await c.run_sync(migrate("0011"))
            scopes = {r[0]: r[1] for r in await c.execute(text("SELECT code, record_scope FROM roles"))}
            assert scopes == {"ADMIN": "ALL", "MANAGEMENT": "ALL", "SALES": "ALL"}
            assert await grants(c) == {(r, p) for r in ("ADMIN", "MANAGEMENT") for p in NEW}
            row = (
                await c.execute(text("SELECT company_id, prospect_name FROM leads WHERE id = :i"), {"i": lead})
            ).one()
            assert row.company_id is None and row.prospect_name == "Old Lead"
            u = (await c.execute(text("SELECT reports_to_id FROM users WHERE id = :i"), {"i": user})).one()
            assert u.reports_to_id is None
            assert (await c.execute(text("SELECT count(*) FROM user_companies"))).scalar_one() == 0
            with pytest.raises(IntegrityError, match="record_scope"):
                async with c.begin_nested():
                    await c.execute(text("UPDATE roles SET record_scope = 'SOME' WHERE code = 'SALES'"))

        async with eng.begin() as c:  # a second run adds nothing twice
            await c.run_sync(migrate("0010", down=True))
            await c.run_sync(migrate("0011"))
            await c.run_sync(migrate("0011"))
            assert await grants(c) == {(r, p) for r in ("ADMIN", "MANAGEMENT") for p in NEW}
            n = (
                await c.execute(text("SELECT count(*) FROM permissions WHERE code = ANY(:c)"), {"c": list(NEW)})
            ).scalar()
            assert n == 2
    finally:
        await eng.dispose()
        async with admin.connect() as c:
            await c.execute(text(f'DROP DATABASE "{dbname}" WITH (FORCE)'))
        await admin.dispose()
