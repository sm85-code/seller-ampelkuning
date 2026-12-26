"""Separate opt-in automation worker; never runs as part of read-only sync."""
import time
from pathlib import Path
from types import SimpleNamespace
from sqlalchemy.orm import Session
from seller.auth import configure
from seller.auto_orders import run_one,CycleReads
from seller.easyboss import RateLimited

def worker(once=False):
    app=SimpleNamespace(state=SimpleNamespace())
    configure(app)
    heartbeat=Path("/tmp/seller-auto-order-heartbeat").touch
    cache=CycleReads()
    delay=180
    while True:
        heartbeat()
        try:
            with Session(app.state.engine) as db:
                worked=run_one(db,app.state.broker,cache,heartbeat)
        except RateLimited as exc:
            if once:
                return
            # Pause the entire automation worker (quota may be shared).
            remaining=max(delay,exc.retry_after)
            delay=min(delay*2,3600)
            while remaining>0:
                step=min(remaining,30)
                time.sleep(step)
                remaining-=step
                heartbeat()
            continue
        if worked:
            delay=180
        if once:
            return
        time.sleep(0 if worked else 1)
