"""Run in the lab, never on the application host."""

import argparse
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import sources
import storage
from catalog import REPORTS

DAY = timedelta(days=1)
PACIFIC = ZoneInfo("America/Los_Angeles")


def window(report, previous, now, force):
    source = REPORTS[report]
    today = now.astimezone(sources.PANAMA).date()
    if source == "VentaGO":
        horizon = int(os.environ.get("NR_DAYS", "29"))
        if not 2 <= horizon <= 90:
            raise ValueError("NR_DAYS")
        end, overlap = today, 2
        due = not previous or now - previous[1] >= timedelta(hours=6)
    elif source == "Search Console":
        end = now.astimezone(PACIFIC).date() - 3 * DAY
        horizon, overlap = 31, 7
        due = not previous or previous[0] < end
    else:
        end = today - DAY
        horizon, overlap = 31, 3
        due = not previous or previous[0] < end
    if not force and not due:
        return None
    start = end - (horizon - 1) * DAY
    if previous:
        start = min(end, previous[0]) - (overlap - 1) * DAY
        if source == "VentaGO":
            # Never replace an expired day with an empty result.
            start = max(start, end - (horizon - 1) * DAY)
        else:
            # Catch up in bounded batches on successive passes after long outages.
            end = min(end, start + 30 * DAY)
    return start, end


def pull(report, start, end, now):
    source = REPORTS[report]
    with sources.client(source) as session:
        if source == "VentaGO":
            return sources.conversions(session, start, end, now)
        fetch = sources.analytics if source == "GA4" else sources.search
        return {
            start + i * DAY: fetch(session, report, start + i * DAY)
            for i in range((end - start).days + 1)
        }


def sync(db, now, force=False, selected=None):
    failed = []
    # Run the most time-sensitive import before the daily reports.
    for report in sorted(REPORTS, key=lambda key: key != "conversions"):
        if selected and selected != report:
            continue
        try:
            previous = storage.state(db, report)
            dates = window(report, previous, now, force)
            if not dates:
                continue
            start, end = dates
            if previous and start > previous[0] + DAY:
                print("coverage gap", report, previous[0] + DAY, start - DAY)
            days = pull(report, start, end, now)
            if set(days) != {start + i * DAY for i in range((end - start).days + 1)}:
                raise ValueError("incomplete range")
            storage.save(db, report, days, now)
            print("updated", report, start, end)
        except Exception as err:
            print("failed", report, type(err).__name__, file=sys.stderr)
            failed.append(report)
    return failed


def run(args):
    now = datetime.now(timezone.utc)
    os.umask(0o027)
    with storage.database() as db:
        if args.command == "restore":
            storage.restore(db, sys.stdin)
        elif args.command == "publish":
            storage.republish(db)
        else:
            failed = sync(db, now, args.command == "refresh", args.report)
            storage.backup(db, now.astimezone(sources.PANAMA).date())
            return not failed
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["serve", "refresh", "publish", "restore"])
    parser.add_argument("--report", choices=list(REPORTS))
    args = parser.parse_args()
    if args.report and args.command != "refresh":
        parser.error("--report requires refresh")
    while True:
        try:
            ok = run(args)
        except Exception as err:
            print("collector unavailable", type(err).__name__, file=sys.stderr)
            ok = False
        if args.command != "serve":
            return 0 if ok else 1
        time.sleep(900 if ok else 1800)


if __name__ == "__main__":
    sys.exit(main())
