"""Separate opt-in automation worker; never runs as part of read-only sync."""
import time
from pathlib import Path
from types import SimpleNamespace
from sqlalchemy.orm import Session
from seller.auth import configure
from seller.auto_orders import run_one

def worker(once=False):
    app=SimpleNamespace(state=SimpleNamespace())
    configure(app)
    while True:
        Path("/tmp/seller-auto-order-heartbeat").touch()
        with Session(app.state.engine) as db:
            worked=run_one(db,app.state.broker)
        if once:
            return
        time.sleep(2 if worked else 15)
