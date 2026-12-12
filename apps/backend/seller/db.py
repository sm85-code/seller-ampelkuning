import os
from sqlalchemy import create_engine, event

def make_engine(url=None):
    url = url or os.environ["DATABASE_URL"]
    engine = create_engine(url, echo=False, hide_parameters=True, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_fk(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
    return engine
