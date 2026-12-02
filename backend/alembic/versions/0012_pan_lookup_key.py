"""The ID lookup hash gets its own key (docs/DECISIONS.md D-PRIV-3).

Until now `applicant_kyc.lookup_hash` (PAN duplicate checks; "same ID again" on an edit) was an HMAC whose key was
derived from the sign-in signing key. It now uses CRM_PAN_LOOKUP_KEY (Key Vault `pan-lookup-key`). This migration
decrypts every stored ID that has a hash and recomputes the hash with the new key; nothing else changes (the
ciphertext, the masked value and Aadhaar rows, which hold neither, are untouched). The count goes in the activity log.

Needs the KYC key (to decrypt) and CRM_PAN_LOOKUP_KEY in its environment: the Azure migration job has both
(infra/terraform/modules/crm/apps.tf). A row that cannot be decrypted stops the migration (its id is named, never a
value), so nothing is left half done. A second run changes nothing and logs nothing. The downgrade recomputes the
hashes with the old derivation, which needs CRM_JWT_SIGNING_KEY.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-02
"""

import hashlib
import hmac
from collections.abc import Callable
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op
from app.audit.hashchain import GENESIS, compute_hash

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

AUDIT_LOCK_KEY = 815_001  # app/audit/service.py: the same lock keeps the hash chain linear


def _old_hash(value: str) -> str:
    from app.core.config import get_settings

    key = hashlib.sha256(b"lookup|" + get_settings().jwt_signing_key.get_secret_value().encode()).digest()
    return hmac.new(key, value.strip().upper().encode(), hashlib.sha256).hexdigest()


def _recompute(conn: sa.Connection, hash_fn: Callable[[str], str]) -> int:
    from app.core.crypto import decrypt_field

    rows = conn.execute(
        sa.text(
            "SELECT id, value_encrypted, lookup_hash FROM applicant_kyc "
            "WHERE value_encrypted IS NOT NULL AND lookup_hash IS NOT NULL AND id_type <> 'AADHAAR' ORDER BY id"
        )
    ).all()
    changed = 0
    for row_id, token, current in rows:
        try:
            plain = decrypt_field(token)
        except Exception as e:  # never show the value; the id is enough to investigate
            raise RuntimeError(
                f"Migration 0012: ID record {row_id} could not be decrypted ({type(e).__name__})"
            ) from None
        new = hash_fn(plain)
        if new != current:
            conn.execute(sa.text("UPDATE applicant_kyc SET lookup_hash = :h WHERE id = :i"), {"h": new, "i": row_id})
            changed += 1
    return changed


def _log(conn: sa.Connection, summary: str) -> None:
    conn.execute(sa.text("SELECT pg_advisory_xact_lock(:k)"), {"k": AUDIT_LOCK_KEY})
    last = conn.execute(sa.text("SELECT seq, hash FROM activity_log ORDER BY seq DESC LIMIT 1")).first()
    seq, prev = (last[0] + 1, last[1]) if last else (1, GENESIS)
    row = {
        "seq": seq,
        "occurred_at": datetime.now(UTC),
        "user_id": None,
        "action": "ID_LOOKUP_KEY_CHANGED",
        "entity_type": "applicant_kyc",
        "entity_id": None,
        "entity_ref": None,
        "member_id": None,
        "summary": summary,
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
    from app.core.crypto import lookup_hash

    conn = op.get_bind()
    n = _recompute(conn, lookup_hash)
    if n:
        _log(
            conn,
            f"ID lookup hashes recomputed with their own key (pan-lookup-key) for {n} ID record(s) (migration 0012)",
        )


def downgrade() -> None:
    conn = op.get_bind()
    n = _recompute(conn, _old_hash)
    if n:
        _log(conn, f"ID lookup hashes recomputed with the old key for {n} ID record(s) (migration 0012 downgrade)")
