"""Aadhaar is stored masked only (docs/DECISIONS.md D-PRIV-1).

* No code path stores, logs or returns the full 12-digit number: a member is created and edited with an Aadhaar, wrong
  numbers are refused, the record is read back, searched, exported and its history opened; then every column of
  every table, every log record and every response is searched for the number (and for its old-style hash).
* The database refuses an Aadhaar row with a ciphertext or a hash, whatever code writes it.
* The setting kyc.aadhaar_full_storage no longer exists and cannot be created again in Admin.
* Migration 0010 removes stored full-number ciphertext and hashes on any database without touching the masked last 4
  digits, the masked document copy or other ID types (own throwaway database, fictitious rows).
"""

import hashlib
import hmac
import io
import logging
import os
import random
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest
from openpyxl import load_workbook
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.demo_scenario import fake_aadhaar
from tests.integration.helpers import member_payload, ok
from tests.integration.test_number_series_migration import _insert

pytestmark = pytest.mark.integration


def _old_style_hash(digits: str) -> str:
    """The hash earlier versions stored for every Aadhaar (core/crypto.lookup_hash at the time)."""
    from app.core.config import get_settings

    key = hashlib.sha256(b"lookup|" + get_settings().jwt_signing_key.get_secret_value().encode()).digest()
    return hmac.new(key, digits.encode(), hashlib.sha256).hexdigest()


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage()
        except Exception:  # a broken format string still shows its parts
            msg = f"{record.msg} {record.args}"
        self.lines.append(f"{record.name} {msg} {record.exc_text or ''} {vars(record)}")


@contextmanager
def _all_logs() -> Iterator[_Capture]:
    """Every logger, including ones that do not propagate to the root, at DEBUG."""
    cap = _Capture()
    loggers = [logging.getLogger()] + [
        lg for lg in logging.root.manager.loggerDict.values() if isinstance(lg, logging.Logger)
    ]
    levels = {lg: lg.level for lg in loggers}
    for lg in loggers:
        lg.addHandler(cap)
        lg.setLevel(logging.DEBUG)
    try:
        yield cap
    finally:
        for lg in loggers:
            lg.removeHandler(cap)
            lg.setLevel(levels[lg])


async def _tables_containing(engine: AsyncEngine, needle: str) -> list[str]:
    async with engine.connect() as c:
        tables = (await c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))).scalars().all()
        hits = []
        for t in tables:
            found = (
                await c.execute(text(f'SELECT 1 FROM "{t}" AS x WHERE x::text LIKE :p LIMIT 1'), {"p": f"%{needle}%"})
            ).first()
            if found:
                hits.append(t)
        return hits


async def test_no_code_path_stores_logs_or_returns_a_full_aadhaar(api: Any, engine: AsyncEngine) -> None:
    rng = random.Random(20261130)
    first, second = fake_aadhaar(rng), fake_aadhaar(rng)
    wrong = first[:-1] + str((int(first[-1]) + 1) % 10)  # fails the checksum
    bodies: list[str] = []

    def seen(r: Any) -> Any:
        if r.headers.get("content-type", "").startswith("application/vnd.openxml"):
            wb = load_workbook(io.BytesIO(r.content), read_only=True)
            bodies.append(
                " ".join(str(c) for ws in wb.worksheets for row in ws.iter_rows(values_only=True) for c in row)
            )
        else:
            bodies.append(r.text)
        return r

    with _all_logs() as logs:
        await api.login("demo.sales")
        p = await member_payload(api)
        p["applicant1"]["kyc"] = [{"id_type": "AADHAAR", "value": first}]
        m = ok(seen(await api.post("/api/v1/members", json=p)), 201)
        kyc = m["applicants"][0]["kyc"][0]
        assert kyc["masked"] == f"XXXX-XXXX-{first[-4:]}"

        # refused numbers: the error never echoes the number
        for bad in (wrong, first[:11], "0" + first[1:]):
            p2 = await member_payload(api)
            p2["applicant1"]["kyc"] = [{"id_type": "AADHAAR", "value": bad}]
            r = seen(await api.post("/api/v1/members", json=p2))
            assert r.status_code == 422 and bad not in r.text

        # the same Aadhaar again keeps the row; a different one replaces it
        cur = ok(seen(await api.get(f"/api/v1/members/{m['id']}")))
        a1 = {k: cur["applicants"][0][k] for k in ("full_name", "dob", "mobile")}
        same = {**a1, "kyc": [{"id_type": "AADHAAR", "value": first}]}
        cur = ok(
            seen(await api.patch(f"/api/v1/members/{m['id']}", json={"version": cur["version"], "applicant1": same}))
        )
        assert [k["id"] for k in cur["applicants"][0]["kyc"]] == [kyc["id"]]
        new = {**a1, "kyc": [{"id_type": "AADHAAR", "value": second}]}
        cur = ok(
            seen(
                await api.patch(
                    f"/api/v1/members/{m['id']}",
                    json={"version": cur["version"], "applicant1": new, "reason": "New Aadhaar card"},
                )
            )
        )
        replaced = cur["applicants"][0]["kyc"]
        assert len(replaced) == 1 and replaced[0]["masked"] == f"XXXX-XXXX-{second[-4:]}"

        # reveal is refused for Aadhaar, even with kyc.view_full
        await api.login("demo.manager")
        r = seen(await api.post(f"/api/v1/kyc/{replaced[0]['id']}/reveal"))
        assert r.status_code == 422 and r.json()["code"] == "MaskedOnly"

        # everything that shows the record
        await api.login("demo.manager")
        seen(await api.get(f"/api/v1/members/{m['id']}"))
        seen(await api.post("/api/v1/search", json={"q": first[-4:]}))
        seen(await api.post("/api/v1/members/search", json={"q": m["membership_number"]}))
        seen(await api.get(f"/api/v1/history/applicant_kyc/{kyc['id']}"))
        seen(await api.get(f"/api/v1/history/applicant_kyc/{replaced[0]['id']}"))
        seen(await api.post("/api/v1/activity-log/search", json={"member_id": m["id"], "page_size": 200}))
        seen(await api.post("/api/v1/exports/members", json={"fmt": "xlsx", "q": m["membership_number"]}))
        seen(await api.post("/api/v1/exports/members", json={"fmt": "csv", "q": m["membership_number"]}))

    for number in (first, second, wrong):
        assert not [b for b in bodies if number in b], "a response carried a full Aadhaar number"
        assert not [line for line in logs.lines if number in line], "a log record carried a full Aadhaar number"
        assert await _tables_containing(engine, number) == []
    for number in (first, second):
        assert await _tables_containing(engine, _old_style_hash(number)) == []
    async with engine.connect() as c:
        stored = (
            await c.execute(
                text(
                    "SELECT count(*) FROM applicant_kyc "
                    "WHERE id_type = 'AADHAAR' AND (value_encrypted IS NOT NULL OR lookup_hash IS NOT NULL)"
                )
            )
        ).scalar_one()
    assert stored == 0


async def test_database_refuses_an_aadhaar_ciphertext_or_hash(api: Any, engine: AsyncEngine) -> None:
    await api.login("demo.sales")
    p = await member_payload(api)
    p["applicant1"]["kyc"].append({"id_type": "AADHAAR", "value": fake_aadhaar(random.Random(5))})
    m = ok(await api.post("/api/v1/members", json=p), 201)
    aadhaar = next(k for k in m["applicants"][0]["kyc"] if k["id_type"] == "AADHAAR")
    pan = next(k for k in m["applicants"][0]["kyc"] if k["id_type"] == "PAN")
    for column in ("value_encrypted", "lookup_hash"):
        with pytest.raises(IntegrityError, match="aadhaar_masked_only"):
            async with engine.begin() as c:
                await c.execute(text(f"UPDATE applicant_kyc SET {column} = 'x' WHERE id = :i"), {"i": aadhaar["id"]})
    async with engine.connect() as c:  # other ID types keep theirs
        row = (
            await c.execute(
                text("SELECT value_encrypted, lookup_hash FROM applicant_kyc WHERE id = :i"), {"i": pan["id"]}
            )
        ).one()
    assert row.value_encrypted and row.lookup_hash


async def test_the_full_storage_setting_no_longer_exists(api: Any, engine: AsyncEngine) -> None:
    from app.core import config
    from app.core.settings_store import DEFAULTS

    assert "kyc.aadhaar_full_storage" not in DEFAULTS
    assert "aadhaar_full_storage_enabled" not in config.Settings.model_fields
    async with engine.connect() as c:
        n = (
            await c.execute(text("SELECT count(*) FROM system_settings WHERE key = 'kyc.aadhaar_full_storage'"))
        ).scalar_one()
    assert n == 0
    await api.login("demo.admin")
    rows = ok(await api.get("/api/v1/admin/master/settings"))
    assert "kyc.aadhaar_full_storage" not in [r["key"] for r in rows]
    r = await api.post("/api/v1/admin/master/settings", json={"key": "kyc.aadhaar_full_storage", "value": True})
    assert r.status_code == 422 and r.json()["code"] == "SettingRemoved"
    assert "masked only" in r.json()["detail"]


async def test_migration_0010_removes_full_numbers_and_keeps_the_masked_data(admin_url: str) -> None:
    from alembic.config import Config

    from alembic import command
    from app.audit.hashchain import verify_chain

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

    async def log_rows(c: Any) -> list[dict[str, Any]]:
        res = await c.execute(text("SELECT * FROM activity_log ORDER BY seq"))
        return [dict(r._mapping) for r in res]

    try:
        async with eng.begin() as c:
            await c.run_sync(migrate("head"))
            # a fresh database has the CHECK from the start, and the migration found nothing to log
            assert await log_rows(c) == []
            await c.run_sync(migrate("0009", down=True))  # the pre-0010 shape: no CHECK
            company = await _insert(c, "companies", {"code": "MIG-AAD"})
            series = await _insert(c, "membership_number_series", {"company_id": company, "prefix": "MIGAAD"})
            refs = {
                t: await _insert(c, t, {"code": f"MIG-{t[:6]}"}) for t in ("resort_categories", "seasons", "unit_types")
            }
            member = await _insert(c, "members", {
                "company_id": company, "number_series_id": series, "balance_mode": "NONE", "status": "ACTIVE",
                "currency": "INR",
                "nights_per_year": 7, "membership_number": "MIG-1", "membership_seq": "1",
                "resort_category_id": refs["resort_categories"], "season_id": refs["seasons"],
                "unit_type_id": refs["unit_types"],
            })  # fmt: skip
            applicant = await _insert(c, "member_applicants", {"member_id": member, "position": 1})
            doc_type = await _insert(c, "document_types", {"code": "KYC_AADHAAR_MASKED"})
            doc = await _insert(
                c,
                "documents",
                {"document_type_id": doc_type, "member_id": member, "size_bytes": 10, "scan_status": "CLEAN"},
            )
            await c.execute(
                text("INSERT INTO system_settings (id, key, value, description, version) VALUES (gen_random_uuid(), "
                     "'kyc.aadhaar_full_storage', 'true'::jsonb, 'Store the full Aadhaar number', 1)")
            )  # fmt: skip
            rows = {
                "aadhaar_full": {"id_type": "AADHAAR", "masked": "XXXX-XXXX-4321", "value_encrypted": "v1.x.y.z.w",
                                 "lookup_hash": "a" * 64, "document_id": doc},
                "aadhaar_hash": {"id_type": "AADHAAR", "masked": "XXXX-XXXX-8765", "lookup_hash": "b" * 64},
                "aadhaar_clean": {"id_type": "AADHAAR", "masked": "XXXX-XXXX-1111", "document_id": doc},
                "pan": {"id_type": "PAN", "masked": "******234F", "value_encrypted": "v1.p.q.r.s",
                        "lookup_hash": "c" * 64},
            }  # fmt: skip
            ids = {
                name: await _insert(c, "applicant_kyc", {"applicant_id": applicant, "version": 1, **values})
                for name, values in rows.items()
            }

        async with eng.begin() as c:
            await c.run_sync(migrate("0010"))
            after = {
                r.id: r
                for r in await c.execute(
                    text("SELECT id, id_type, masked, value_encrypted, lookup_hash, document_id FROM applicant_kyc")
                )
            }
            for name, values in rows.items():
                r = after[ids[name]]
                assert r.masked == values["masked"] and r.document_id == values.get("document_id"), name
                if name == "pan":
                    assert (r.value_encrypted, r.lookup_hash) == (values["value_encrypted"], values["lookup_hash"])
                else:
                    assert r.value_encrypted is None and r.lookup_hash is None, name
            setting = await c.execute(text("SELECT 1 FROM system_settings WHERE key = 'kyc.aadhaar_full_storage'"))
            assert setting.first() is None
            log = await log_rows(c)
            assert [x["action"] for x in log] == ["AADHAAR_FULL_DATA_REMOVED"]
            assert (
                "from 2 ID record(s)" in log[0]["summary"]
                and "setting kyc.aadhaar_full_storage removed" in (log[0]["summary"])
            )
            assert verify_chain(log).ok
            with pytest.raises(IntegrityError, match="aadhaar_masked_only"):
                async with c.begin_nested():
                    await c.execute(
                        text("UPDATE applicant_kyc SET lookup_hash = 'd' WHERE id = :i"), {"i": ids["aadhaar_clean"]}
                    )

        # a second run (down and up again) finds nothing to remove and logs nothing more
        async with eng.begin() as c:
            await c.run_sync(migrate("0009", down=True))
            await c.run_sync(migrate("0010"))
            assert len(await log_rows(c)) == 1
    finally:
        await eng.dispose()
        async with admin.connect() as c:
            await c.execute(text(f'DROP DATABASE "{dbname}" WITH (FORCE)'))
        await admin.dispose()
