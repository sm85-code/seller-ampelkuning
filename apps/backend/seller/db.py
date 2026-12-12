import os
from sqlalchemy import create_engine, event

# Postgres only: bound every lock wait and any transaction left idle, so one stuck request can never
# wedge the service behind a row lock.
PG_OPTIONS = {"options": "-c lock_timeout=5000 -c idle_in_transaction_session_timeout=120000"}

def make_engine(url=None):
    url = url or os.environ["DATABASE_URL"]
    engine = create_engine(url, echo=False, hide_parameters=True, pool_pre_ping=True,
                           connect_args=PG_OPTIONS if url.startswith("postgresql") else {})
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_fk(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
    return engine
