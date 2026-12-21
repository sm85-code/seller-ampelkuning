"""Separate existing EasyBoss principals from privileged dashboard sessions."""
from uuid import uuid4
from alembic import op
import sqlalchemy as sa

revision = "0008_isolate_super_admin"
down_revision = "0007_audit_context"
branch_labels = None
depends_on = None


def upgrade():
    db = op.get_bind()
    rows = db.execute(sa.text("""
        SELECT a.id, a.login_email, a.alias
        FROM easyboss_accounts a JOIN users u ON a.owner_id = u.id
        WHERE u.role = 'super_admin' AND a.login_email <> u.email
    """)).mappings().all()
    for row in rows:
        # Fail on an unexpected identity conflict rather than silently grant access.
        new_id = str(uuid4())
        db.execute(sa.text("""
            INSERT INTO users (id, email, full_name, role, active, created_at)
            VALUES (:id, :email, :name, 'account_admin', :active, CURRENT_TIMESTAMP)
        """), dict(id=new_id, email=row['login_email'], name=row['alias'], active=True))
        db.execute(sa.text("UPDATE easyboss_accounts SET owner_id = :owner WHERE id = :id"),
                   dict(owner=new_id, id=row['id']))
    # Old sessions record only user_id, not the credential used. Revoke all
    # privileged dashboard sessions; independently authenticated MCP is unaffected.
    db.execute(sa.text("DELETE FROM dashboard_sessions WHERE user_id IN (SELECT id FROM users WHERE role = 'super_admin')"))


def downgrade():
    # Do not recreate the vulnerability or undo identity separation on rollback.
    pass
