"""Aadhaar is stored masked only (docs/DECISIONS.md D-PRIV-1).

* Clears any encrypted copy of the full number (`value_encrypted`) and any hash of it (`lookup_hash`) on Aadhaar rows.
  The masked last 4 digits (`masked`) and the masked document copy (`document_id`) are not touched, nor are other ID
  types (PAN keeps its ciphertext and hash).
* Removes the setting `kyc.aadhaar_full_storage`.
* Adds the CHECK `ck_applicant_kyc_aadhaar_masked_only`, so no code path can store either again.
* Records what it removed (counts only) in the activity log, chained like every other entry.

Safe on any database: a fresh one (the baseline already has the CHECK), one that never stored a full number, and a
second run (nothing left to clear, nothing logged). The downgrade only drops the CHECK; the cleared data is gone.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-30
"""

from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op
from app.audit.hashchain import GENESIS, compute_hash

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

CHECK_NAME = "ck_applicant_kyc_aadhaar_masked_only"
CHECK_SQL = "id_type <> 'AADHAAR' OR (value_encrypted IS NULL AND lookup_hash IS NULL)"
AUDIT_LOCK_KEY = 815_001  # app/audit/service.py: the same lock keeps the hash chain linear


def _log(conn: sa.Connection, cleared: int, setting_removed: int) -> None:
    conn.execute(sa.text("SELECT pg_advisory_xact_lock(:k)"), {"k": AUDIT_LOCK_KEY})
    last = conn.execute(sa.text("SELECT seq, hash FROM activity_log ORDER BY seq DESC LIMIT 1")).first()
    seq, prev = (last[0] + 1, last[1]) if last else (1, GENESIS)
    row = {
        "seq": seq,
        "occurred_at": datetime.now(UTC),
        "user_id": None,
        "action": "AADHAAR_FULL_DATA_REMOVED",
        "entity_type": "applicant_kyc",
        "entity_id": None,
        "entity_ref": None,
        "member_id": None,
        "summary": (
            f"Aadhaar stored masked only: encrypted copy and hash of the full number removed from {cleared} ID "
            f"record(s); setting kyc.aadhaar_full_storage {'removed' if setting_removed else 'was not present'} "
            "(migration 0010)"
        ),
        "changes": None,
        "ip": None,
        "user_agent": None,
    }
    row["prev_hash"], row["hash"] = prev, compute_hash(prev, row)
    conn.execute(
        sa.text(
            "INSERT INTO activity_log (seq, occurred_at, user_id, username, action, entity_type, entity_id, "
            "entity_ref, member_id, summary, changes, ip, user_agent, request_id, prev_hash, hash) VALUES (:seq, "
            ":occurred_at, NULL, 'system', :action, :entity_type, NULL, NULL, NULL, :summary, NULL, NULL, NULL, "
            "NULL, :prev_hash, :hash)"
        ),
        row,
    )


def upgrade() -> None:
    conn = op.get_bind()
    cleared = conn.execute(
        sa.text(
            "UPDATE applicant_kyc SET value_encrypted = NULL, lookup_hash = NULL "
            "WHERE id_type = 'AADHAAR' AND (value_encrypted IS NOT NULL OR lookup_hash IS NOT NULL)"
        )
    ).rowcount
    removed = conn.execute(sa.text("DELETE FROM system_settings WHERE key = 'kyc.aadhaar_full_storage'")).rowcount
    exists = conn.execute(sa.text("SELECT 1 FROM pg_constraint WHERE conname = :n"), {"n": CHECK_NAME}).first()
    if not exists:
        op.execute(f"ALTER TABLE applicant_kyc ADD CONSTRAINT {CHECK_NAME} CHECK ({CHECK_SQL})")
    if cleared or removed:
        _log(conn, cleared, removed)


def downgrade() -> None:
    op.execute(f"ALTER TABLE applicant_kyc DROP CONSTRAINT IF EXISTS {CHECK_NAME}")
