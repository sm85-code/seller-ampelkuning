"""Standalone sync worker. Start only after the migration and deployment gates."""
import argparse
import time
from types import SimpleNamespace
from sqlalchemy.orm import Session
from seller.auth import configure
from seller.sync_engine import refresh_one


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true", help="Process at most one due job")
    args = parser.parse_args()
    app = SimpleNamespace(state=SimpleNamespace())
    configure(app)
    while True:
        with Session(app.state.engine) as db:
            worked = refresh_one(db, app.state.broker)
        if args.once:
            return
        # Rate limit across jobs; each paginated read is also paced in the engine.
        time.sleep(2 if worked else 5)


if __name__ == "__main__":
    main()
