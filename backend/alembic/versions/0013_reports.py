"""Reports (docs/DECISIONS.md D-REP-1).

* Permission `report.view`, granted to ADMIN, MANAGEMENT and FINANCE (agreed 02-12-2026).
* Indexes the reports use: unpaid ASF by date raised, unpaid instalments by due date, members by purchase date and
  company, leads by entry date, ledger movements by date, notices by issue date, terminations and cancellations by
  date. The same indexes are declared on the models, so a fresh database (revision 0001) already has them.

Idempotent (IF NOT EXISTS / NOT EXISTS).

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-02
"""

import sqlalchemy as sa

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

PERMISSION = ("report.view", "View reports and the dashboard's Performance area (within the role's record scope)")
ROLES = ("ADMIN", "MANAGEMENT", "FINANCE")
INDEXES = {
    "ix_asf_charges_open_raised_on": "asf_charges (raised_on) WHERE status = 'RAISED'",
    "ix_instalments_unpaid_due": "schedule_instalments (due_date) WHERE amount_paid < amount_due",
    "ix_members_purchase_date": "members (purchase_date)",
    "ix_members_company_id": "members (company_id)",
    "ix_leads_entry_date": "leads (entry_date)",
    "ix_ent_ledger_created_at": "entitlement_ledger (created_at)",
    "ix_default_notices_issued_on": "default_notices (issued_on)",
    "ix_member_status_history_to_changed": "member_status_history (to_status, changed_at)",
    "ix_res_status_history_to_changed": "reservation_status_history (to_status, changed_at)",
}


def upgrade() -> None:
    conn = op.get_bind()
    code, desc = PERMISSION
    conn.execute(
        sa.text(
            "INSERT INTO permissions (id, code, description) SELECT gen_random_uuid(), CAST(:c AS varchar), :d "
            "WHERE NOT EXISTS (SELECT 1 FROM permissions WHERE code = CAST(:c AS varchar))"
        ),
        {"c": code, "d": desc},
    )
    conn.execute(
        sa.text(
            "INSERT INTO role_permissions (role_id, permission_id) "
            "SELECT r.id, p.id FROM roles r, permissions p WHERE r.code = ANY(:roles) AND p.code = :c "
            "AND NOT EXISTS (SELECT 1 FROM role_permissions rp WHERE rp.role_id = r.id AND rp.permission_id = p.id)"
        ),
        {"c": code, "roles": list(ROLES)},
    )
    for name, spec in INDEXES.items():
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {spec}")


def downgrade() -> None:
    conn = op.get_bind()
    for name in INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {name}")
    conn.execute(
        sa.text("DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code = :c)"),
        {"c": PERMISSION[0]},
    )
    conn.execute(sa.text("DELETE FROM permissions WHERE code = :c"), {"c": PERMISSION[0]})
