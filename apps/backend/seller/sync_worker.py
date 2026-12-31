"""Standalone sync worker with durable schedules and heartbeat."""
import argparse
import time
import logging
from sqlalchemy.exc import DBAPIError
from pathlib import Path
from types import SimpleNamespace
from sqlalchemy.orm import Session
from seller.auth import configure
from seller.sync_engine import refresh_one, seed_schedules
from seller.web_push import deliver_one
from seller.contextual_sync import process_one
from seller.marketplace_pull import expire_pulls


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Process at most one due job")
    args = parser.parse_args()
    app = SimpleNamespace(state=SimpleNamespace())
    configure(app)
    app.state.broker.sync_worker = True
    next_seed = 0
    while True:
        Path("/tmp/seller-sync-heartbeat").touch()
        worked = False
        try:
            with Session(app.state.engine) as db:
                expire_pulls(db)
                if time.monotonic() >= next_seed:
                    seed_schedules(db)
                    next_seed = time.monotonic() + 60
                manual = process_one(db, app.state.broker)
                worked = refresh_one(db, app.state.broker, True) or manual
                for _ in range(5):
                    if not deliver_one(db, app.state.box):
                        break
        except DBAPIError:
            # Session context rolls back and closes. The durable lease/deadline
            # allows the next iteration to recover without a process crash.
            logging.getLogger(__name__).warning("Sync database connection failed; retrying")
        if args.once:
            return
        # Rate limit across jobs; each paginated read is also paced in the engine.
        time.sleep(2 if worked else 5)


if __name__ == "__main__":
    main()
