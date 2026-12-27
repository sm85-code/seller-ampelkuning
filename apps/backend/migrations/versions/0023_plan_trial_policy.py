"""Revise commercial entitlements and shorten existing trial periods."""
from datetime import timedelta
from alembic import op
import sqlalchemy as sa

revision = "0023_plan_trial_policy"
down_revision = "0022_verified_store_directories"
branch_labels = None
depends_on = None

REMOVED = {
    "starter": {"reports", "staff", "collect_box"},
    "bisnis": {"reports", "staff", "collect_box"},
    "pro": {"collect_box"},
}


def upgrade():
    db = op.get_bind()
    meta = sa.MetaData()
    plans = sa.Table("service_plans", meta, autoload_with=db)
    users = sa.Table("users", meta, autoload_with=db)
    for row in db.execute(sa.select(plans).where(plans.c.id.in_(REMOVED))).mappings():
        changes = {"modules": [m for m in row["modules"] if m not in REMOVED[row["id"]]]}
        if row["id"] in ("starter", "bisnis"):
            changes["staff_limit"] = 0
        db.execute(plans.update().where(plans.c.id == row["id"]).values(**changes))
    db.execute(sa.text("UPDATE service_config SET trial_days=7 WHERE id=1"))
    for row in db.execute(sa.select(users).where(users.c.trial_started_at.is_not(None))).mappings():
        end = row["trial_started_at"] + timedelta(days=7)
        changes = {}
        if row["trial_ends_at"] is None or row["trial_ends_at"] > end:
            changes["trial_ends_at"] = end
        if row["service_status"] == "trial":
            if row["service_ends_at"] is None or row["service_ends_at"] > end:
                changes["service_ends_at"] = end
            if row["service_plan_id"] not in ("starter", "bisnis"):
                changes["service_status"] = "expired"
        if changes:
            db.execute(users.update().where(users.c.id == row["id"]).values(**changes))


def downgrade():
    # Do not restore expired trials or grant entitlements automatically.
    # Production rollback of this data change requires a verified pre-migration backup.
    pass
