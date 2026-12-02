"""Migration 0012: stored ID lookup hashes are recomputed with their own key (docs/DECISIONS.md D-PRIV-3).

Own throwaway database, fictitious IDs. A PAN saved under the old key (derived from the signing key) gets the new
hash; ciphertext, masked values and Aadhaar rows are untouched; the count is logged and the chain stays valid; a
second run changes and logs nothing; the downgrade restores the old hashes.
"""

import hashlib
import hmac
import os
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.integration.test_number_series_migration import _insert

pytestmark = pytest.mark.integration


def _old(value: str) -> str:
    from app.core.config import get_settings

    key = hashlib.sha256(b"lookup|" + get_settings().jwt_signing_key.get_secret_value().encode()).digest()
    return hmac.new(key, value.strip().upper().encode(), hashlib.sha256).hexdigest()


async def test_migration_0012_recomputes_lookup_hashes(admin_url: str) -> None:
    from alembic.config import Config

    from alembic import command
    from app.audit.hashchain import verify_chain
    from app.core.crypto import encrypt_field, lookup_hash

    assert _old("ABCDE1234F") != lookup_hash("ABCDE1234F")  # the keys really differ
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

    async def state(c: Any) -> dict[str, tuple[Any, ...]]:
        rows = await c.execute(text("SELECT masked, id_type, value_encrypted, lookup_hash FROM applicant_kyc"))
        return {r.masked: (r.id_type, r.value_encrypted, r.lookup_hash) for r in rows}

    async def log(c: Any) -> list[dict[str, Any]]:
        return [dict(r._mapping) for r in await c.execute(text("SELECT * FROM activity_log ORDER BY seq"))]

    try:
        async with eng.begin() as c:
            await c.run_sync(run(command.upgrade, "0011"))
            company = await _insert(c, "companies", {"code": "MIG-PAN"})
            series = await _insert(c, "membership_number_series", {"company_id": company, "prefix": "MIGPAN"})
            refs = {
                t: await _insert(c, t, {"code": f"MP-{t[:6]}"}) for t in ("resort_categories", "seasons", "unit_types")
            }
            member = await _insert(c, "members", {
                "company_id": company, "number_series_id": series, "balance_mode": "NONE", "status": "ACTIVE",
                "currency": "INR", "nights_per_year": 7, "membership_number": "MIGPAN-1", "membership_seq": "1",
                "resort_category_id": refs["resort_categories"], "season_id": refs["seasons"],
                "unit_type_id": refs["unit_types"],
            })  # fmt: skip
            applicant = await _insert(c, "member_applicants", {"member_id": member, "position": 1})
            pan, dl = "ABCDE1234F", "KA0120110012345"
            for masked, id_type, value in (("******234F", "PAN", pan), ("DL-2345", "DL", dl)):
                await _insert(c, "applicant_kyc", {"applicant_id": applicant, "version": 1, "id_type": id_type,
                                                   "masked": masked, "value_encrypted": encrypt_field(value),
                                                   "lookup_hash": _old(value)})  # fmt: skip
            await _insert(c, "applicant_kyc", {"applicant_id": applicant, "version": 1, "id_type": "AADHAAR",
                                               "masked": "XXXX-XXXX-1234"})  # fmt: skip
            before = await state(c)

        async with eng.begin() as c:
            await c.run_sync(run(command.upgrade, "0012"))
            after = await state(c)
            assert after["******234F"][2] == lookup_hash(pan) and after["DL-2345"][2] == lookup_hash(dl)
            for k in before:  # ciphertext, type and Aadhaar untouched
                assert after[k][:2] == before[k][:2]
            assert after["XXXX-XXXX-1234"] == before["XXXX-XXXX-1234"]
            entries = await log(c)
            assert [e["action"] for e in entries] == ["ID_LOOKUP_KEY_CHANGED"] and "for 2 ID record(s)" in entries[0][
                "summary"
            ]
            assert verify_chain(entries).ok

        async with eng.begin() as c:  # a second run: nothing to change, nothing logged
            await c.run_sync(run(command.stamp, "0011"))
            await c.run_sync(run(command.upgrade, "0012"))
            assert len(await log(c)) == 1 and await state(c) == after

        async with eng.begin() as c:  # the downgrade restores the old hashes
            await c.run_sync(run(command.downgrade, "0011"))
            assert {k: v[2] for k, v in (await state(c)).items()} == {k: v[2] for k, v in before.items()}
            assert verify_chain(await log(c)).ok
    finally:
        await eng.dispose()
        async with admin.connect() as c:
            await c.execute(text(f'DROP DATABASE "{dbname}" WITH (FORCE)'))
        await admin.dispose()
