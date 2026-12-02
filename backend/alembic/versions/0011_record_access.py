"""Record-level access (docs/DECISIONS.md D-ACC-1).

* `roles.record_scope`: ALL / COMPANY / TEAM / OWN, default ALL (no change in what anyone sees).
* `users.reports_to_id`: "Reports to", the chain behind "Own team".
* `user_companies`: the companies each user works for ("Own company only").
* `leads.company_id`: the brand being pitched. Existing leads keep none until fixed in Admin.
* Permissions `export.all` and `member.reassign`, granted to ADMIN and MANAGEMENT.

Idempotent: revision 0001 builds the tables from the live models, so a fresh database already has all of this.
Grants for the new table come from the default privileges set in 0009.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-01
"""

import sqlalchemy as sa

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

PERMISSIONS = {
    "member.reassign": "Reassign members to another relationship manager in bulk",
    "export.all": "Export all records, beyond the role's record scope",
}
CHECK = "ck_roles_record_scope"


def upgrade() -> None:
    conn = op.get_bind()
    op.execute("ALTER TABLE roles ADD COLUMN IF NOT EXISTS record_scope varchar(20) NOT NULL DEFAULT 'ALL'")
    if not conn.execute(sa.text("SELECT 1 FROM pg_constraint WHERE conname = :n"), {"n": CHECK}).first():
        op.execute(
            f"ALTER TABLE roles ADD CONSTRAINT {CHECK} CHECK (record_scope IN ('ALL', 'COMPANY', 'TEAM', 'OWN'))"
        )
    op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS reports_to_id uuid REFERENCES users(id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_users_reports_to_id ON users (reports_to_id)")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS user_companies (
            user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            company_id uuid NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
            CONSTRAINT pk_user_companies PRIMARY KEY (user_id, company_id)
        )
        """
    )
    op.execute("ALTER TABLE leads ADD COLUMN IF NOT EXISTS company_id uuid REFERENCES companies(id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_leads_company_id ON leads (company_id)")
    for code, desc in PERMISSIONS.items():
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
                "SELECT r.id, p.id FROM roles r, permissions p WHERE r.code IN ('ADMIN', 'MANAGEMENT') AND p.code = :c "
                "AND NOT EXISTS (SELECT 1 FROM role_permissions rp WHERE rp.role_id = r.id AND rp.permission_id = p.id)"
            ),
            {"c": code},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for code in PERMISSIONS:
        conn.execute(
            sa.text("DELETE FROM role_permissions WHERE permission_id IN (SELECT id FROM permissions WHERE code = :c)"),
            {"c": code},
        )
        conn.execute(sa.text("DELETE FROM permissions WHERE code = :c"), {"c": code})
    op.execute("DROP INDEX IF EXISTS ix_leads_company_id")
    op.execute("ALTER TABLE leads DROP COLUMN IF EXISTS company_id")
    op.execute("DROP TABLE IF EXISTS user_companies")
    op.execute("DROP INDEX IF EXISTS ix_users_reports_to_id")
    op.execute("ALTER TABLE users DROP COLUMN IF EXISTS reports_to_id")
    op.execute(f"ALTER TABLE roles DROP CONSTRAINT IF EXISTS {CHECK}")
    op.execute("ALTER TABLE roles DROP COLUMN IF EXISTS record_scope")
