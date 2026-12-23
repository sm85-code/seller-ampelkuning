"""Add commercial service state without revoking existing access."""
from alembic import op
import sqlalchemy as sa

revision = '0009_saas_foundation'
down_revision = '0008_isolate_super_admin'
branch_labels = None
depends_on = None


def upgrade():
    plans = op.create_table('service_plans',
        sa.Column('id', sa.String(40), primary_key=True),
        sa.Column('name', sa.String(100), nullable=False),
        sa.Column('modules', sa.JSON(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False))
    config = op.create_table('service_config',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('trial_days', sa.Integer(), nullable=False),
        sa.CheckConstraint('id = 1 AND trial_days BETWEEN 1 AND 365', name='valid_service_config'))
    op.bulk_insert(plans, [{'id':'standard','name':'Order & Product Management',
        'modules':['home','stores','orders','products','reports','collect_box','staff','activity','sync'], 'active':True}])
    op.bulk_insert(config, [{'id':1,'trial_days':14}])
    # Batch mode matches the existing SQLite test migrations; Postgres uses ALTER TABLE.
    with op.batch_alter_table('users') as batch:
        batch.add_column(sa.Column('service_status', sa.String(24), server_default='legacy', nullable=False))
        batch.add_column(sa.Column('service_plan_id', sa.String(40), nullable=True))
        batch.create_foreign_key('fk_users_service_plan', 'service_plans', ['service_plan_id'], ['id'])
        for name in ('service_started_at','service_ends_at','trial_started_at','trial_ends_at'):
            batch.add_column(sa.Column(name, sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column('module_overrides', sa.JSON(), nullable=True))
    op.execute(sa.text("UPDATE users SET service_status = 'pending' WHERE role = 'account_admin' AND active = false AND NOT EXISTS (SELECT 1 FROM easyboss_accounts WHERE owner_id = users.id)"))


def downgrade():
    with op.batch_alter_table('users') as batch:
        batch.drop_constraint('fk_users_service_plan', type_='foreignkey')
        for name in ('module_overrides','trial_ends_at','trial_started_at','service_ends_at','service_started_at','service_plan_id','service_status'):
            batch.drop_column(name)
    op.drop_table('service_config')
    op.drop_table('service_plans')
