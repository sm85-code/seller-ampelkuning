import os
from alembic import context
from seller.db import make_engine
from seller.models import Base

def run():
    url = os.environ["DATABASE_URL"]
    if context.is_offline_mode():
        context.configure(url=url, target_metadata=Base.metadata, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
    else:
        engine = make_engine(url)
        with engine.connect() as conn:
            if engine.dialect.name == "sqlite":
                conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
                conn.commit()
            context.configure(connection=conn, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
            if engine.dialect.name == "sqlite":
                if conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall():
                    raise RuntimeError("migration foreign key violation")
        engine.dispose()

run()
