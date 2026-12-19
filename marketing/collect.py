"""Daily archive of closed Panama days. No access to the application database."""

import argparse
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import sources
import storage

DAY = timedelta(days=1)


def window(previous, now, force=False):
    horizon = int(os.environ.get("NR_DAYS", "29"))
    if not 2 <= horizon <= 90:
        raise ValueError("NR_DAYS")
    end = now.astimezone(sources.PANAMA).date() - DAY
    floor = end - (horizon - 1) * DAY
    if not previous or force:
        return floor, end
    if previous[0] >= end:
        return None
    # Replay the last closed day to include late arrivals.
    return max(floor, previous[0]), end


def sync(db, now, force=False):
    previous = storage.state(db, "conversions")
    dates = window(previous, now, force)
    if not dates:
        return
    start, end = dates
    if previous and start > previous[0] + DAY:
        print("coverage gap", previous[0] + DAY, start - DAY)
    with sources.client() as session:
        days = sources.conversions(session, start, end, now)
    if set(days) != {start + i * DAY for i in range((end - start).days + 1)}:
        raise ValueError("incomplete range")
    storage.save(db, "conversions", days, now)
    print("updated conversions", start, end)


def run(args):
    now = datetime.now(timezone.utc)
    os.umask(0o027)
    with storage.database() as db:
        if args.command == "restore":
            storage.restore(db, sys.stdin)
        elif args.command == "publish":
            storage.republish(db)
        else:
            sync(db, now, args.command == "refresh")
            storage.backup(db, now.astimezone(sources.PANAMA).date())
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["serve", "refresh", "publish", "restore"])
    args = parser.parse_args()
    while True:
        try:
            ok = run(args)
        except Exception as err:
            print("collector unavailable", type(err).__name__, file=sys.stderr)
            ok = False
        if args.command != "serve":
            return 0 if ok else 1
        time.sleep(3600 if ok else 1800)


if __name__ == "__main__":
    sys.exit(main())
