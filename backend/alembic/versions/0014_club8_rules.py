"""Club8 rules confirmed 10-12-2026 (branch fix/club8-rules).

* Night rules: `deduction_matrix.multiplier` widened to numeric(12,8), so thirds (Supreme -> Classic) are exact once a
  stay's total is taken to 4 places.
* Cash accepted again (Income Tax Act s.269ST limit enforced in the app); permission `payment.cash_override` for
  ADMIN only.
* Permission `report.sales` (the Sales performance report only) for SALES; ADMIN and MANAGEMENT hold every
  permission.
* Settings `booking.block_if_overdue`, `booking.emi_min_paid_percent` and `finance.cash_limit_inr`, so they show in
  Admin on existing databases.

Idempotent.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-10
"""

import sqlalchemy as sa

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

PERMISSIONS = {
    "payment.cash_override": (
        "Record cash above the section 269ST limit, with a reason (administrators only)",
        ("ADMIN",),
    ),
    "report.sales": (
        "View the Sales performance report only (within the role's record scope)",
        ("SALES", "ADMIN", "MANAGEMENT"),
    ),
}
SETTINGS = {
    "booking.block_if_overdue": (
        "true",
        "No booking while an EMI is overdue or a default notice is open (Club8, 10-12-2026).",
    ),
    "booking.emi_min_paid_percent": (
        "50",
        "An EMI member may book once this % of the price (price + admin fees) is paid; 0 turns the rule off.",
    ),
    "finance.cash_limit_inr": (
        '"200000"',
        "Cash of this amount or more from one member in one payment or on one day is refused (Income Tax Act "
        "s.269ST); only an administrator can override it, with a reason.",
    ),
}


def upgrade() -> None:
    conn = op.get_bind()
    op.execute("ALTER TABLE deduction_matrix ALTER COLUMN multiplier TYPE numeric(12,8)")
    conn.execute(sa.text("UPDATE payment_methods SET is_active = true, name = 'Cash' WHERE code = 'CASH'"))
    for code, (desc, roles) in PERMISSIONS.items():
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
            {"c": code, "roles": list(roles)},
        )
    for key, (value, desc) in SETTINGS.items():
        conn.execute(
            sa.text(
                "INSERT INTO system_settings (id, key, value, description, version) "
                "VALUES (gen_random_uuid(), :k, CAST(:v AS jsonb), :d, 1) ON CONFLICT (key) DO NOTHING"
            ),
            {"k": key, "v": value, "d": desc},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for key in SETTINGS:
        conn.execute(sa.text("DELETE FROM system_settings WHERE key = :k"), {"k": key})
    for code in PERMISSIONS:
        conn.execute(
            sa.text("DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code = :c)"),
            {"c": code},
        )
        conn.execute(sa.text("DELETE FROM permissions WHERE code = :c"), {"c": code})
    conn.execute(
        sa.text(
            "UPDATE payment_methods SET is_active = false, name = 'Cash (disabled: agreement accepts no cash)' "
            "WHERE code = 'CASH'"
        )
    )
    op.execute("ALTER TABLE deduction_matrix ALTER COLUMN multiplier TYPE numeric(6,3)")
