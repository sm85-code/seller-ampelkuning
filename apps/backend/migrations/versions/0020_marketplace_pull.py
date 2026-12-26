"""Separate native pull evidence from local snapshot time."""
from alembic import op
import sqlalchemy as sa
revision = '0020_marketplace_pull'
down_revision = '0019_sync_priority'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('sync_datasets',sa.Column('marketplace_synced_at',sa.DateTime(timezone=True)))
    op.add_column('sync_datasets',sa.Column('marketplace_error',sa.String(40)))
    op.add_column('sync_datasets',sa.Column('marketplace_failed_stores',sa.JSON()))
    op.create_table('marketplace_pulls',sa.Column('account_id',sa.String(36),sa.ForeignKey('easyboss_accounts.id',ondelete='CASCADE'),primary_key=True),
                    sa.Column('scope',sa.String(40),primary_key=True),sa.Column('status',sa.String(16),nullable=False),
                    sa.Column('started_at',sa.DateTime(timezone=True),nullable=False),sa.Column('finished_at',sa.DateTime(timezone=True)),
                    sa.Column('state',sa.JSON(),nullable=False))


def downgrade():
    op.drop_table('marketplace_pulls')
    for name in ('marketplace_failed_stores','marketplace_error','marketplace_synced_at'):
        op.drop_column('sync_datasets',name)
