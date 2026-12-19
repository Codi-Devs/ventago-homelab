"""One writer for this schema. The agent only reads the published files."""

import json
import os
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

import pymysql
from catalog import REPORTS, aggregate
from sources import secret

REPORT_DIR = Path("/reports")
BACKUP_DIR = Path("/backups")


@contextmanager
def database():
    with pymysql.connect(
        host="ventago-homelab-mysql",
        user="marketing_sync",
        password=secret("mysql"),
        database="ventago_marketing",
        autocommit=True,
        charset="utf8mb4",
        connect_timeout=6,
        read_timeout=30,
        write_timeout=30,
    ) as db:
        with db.cursor() as cur:
            cur.execute("SELECT GET_LOCK('ventago_marketing.sync',0)")
            if cur.fetchone()[0] != 1:
                raise RuntimeError("already running")
        yield db  # Connection close releases the lock, including after a crash.


def state(db, report):
    if report not in REPORTS:
        raise ValueError("unexpected report")
    with db.cursor() as cur:
        cur.execute("SELECT through_day,completed_at FROM sync_state WHERE report=%s", (report,))
        row = cur.fetchone()
        if row:
            return row[0], row[1].replace(tzinfo=timezone.utc)


def encode(obj):
    return json.dumps(obj, allow_nan=False, ensure_ascii=False, separators=(",", ":"))


def atomic(path, write, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            write(out)
            os.fchmod(out.fileno(), mode)
            out.flush()
            os.fsync(out.fileno())
            out.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def publish(record):
    report, day, stamp, limited, metrics = record
    if report not in REPORTS:
        raise ValueError("unexpected report")
    data = dict(
        report=report,
        day=str(day),
        collected=stamp.replace(tzinfo=timezone.utc).isoformat(),
        limited=bool(limited),
        rows=[aggregate(row) for row in json.loads(metrics)],
    )
    payload = encode(data).encode()
    if len(payload) > 512000:
        raise ValueError("oversized report")
    atomic(REPORT_DIR / report / (str(day) + ".json"), lambda out: out.write(payload), 0o640)


def save(db, report, days, stamp):
    if report not in REPORTS:
        raise ValueError("unexpected report")
    utc = stamp.astimezone(timezone.utc).replace(tzinfo=None)
    records = [
        (report, day, utc, limited, encode([aggregate(row) for row in rows]))
        for day, (rows, limited) in days.items()
    ]
    db.begin()
    try:
        with db.cursor() as cur:
            # A partial retention window or missing stream must never erase a known payment day.
            cur.execute(
                "SELECT report_day FROM daily_reports WHERE report=%s AND report_day BETWEEN %s AND %s AND JSON_LENGTH(metrics)>0",
                (report, min(days), max(days)),
            )
            for (day,) in cur:
                if not days[day][0]:
                    raise ValueError("missing historical conversions")
            for record in records:
                cur.execute(
                    """INSERT INTO daily_reports (report,report_day,collected_at,limited,metrics)
                    VALUES (%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE
                    collected_at=VALUES(collected_at), limited=VALUES(limited), metrics=VALUES(metrics)""",
                    record,
                )
        db.commit()
    except Exception:
        db.rollback()
        raise
    for record in records:
        publish(record)
    # If publication fails the watermark stays behind, so the whole window retries.
    with db.cursor() as cur:
        cur.execute(
            """INSERT INTO sync_state (report,through_day,completed_at) VALUES (%s,%s,%s)
                ON DUPLICATE KEY UPDATE through_day=GREATEST(through_day,VALUES(through_day)),
                completed_at=VALUES(completed_at)""",
            (report, max(days), utc),
        )


def history(db):
    with db.cursor(pymysql.cursors.SSCursor) as cur:
        cur.execute(
            "SELECT report,report_day,collected_at,limited,metrics FROM daily_reports WHERE report='conversions' ORDER BY report_day"
        )
        yield from cur


def republish(db):
    for record in history(db):
        publish(record)


def backup(db, day):
    path = BACKUP_DIR / f"{day}.jsonl.age"
    if path.exists():
        return
    with db.cursor() as cur:
        cur.execute("SELECT 1 FROM daily_reports LIMIT 1")
        if not cur.fetchone():
            raise RuntimeError("refuse empty backup")

    def encrypt(out):
        with subprocess.Popen(
            ["age", "-r", os.environ["AGE_RECIPIENT"]],
            stdin=subprocess.PIPE,
            stdout=out,
            stderr=subprocess.DEVNULL,
        ) as proc:
            with proc.stdin:
                for report, key, stamp, limited, rows in history(db):
                    line = [
                        report,
                        str(key),
                        stamp.isoformat(),
                        limited,
                        [aggregate(row) for row in json.loads(rows)],
                    ]
                    proc.stdin.write((encode(line) + "\n").encode())
            if proc.wait() != 0:
                raise RuntimeError("age")

    atomic(path, encrypt)
    # Keep 30 successful daily copies. Each contains the full retained history.
    for old in sorted(BACKUP_DIR.glob("????-??-??.jsonl.age"))[:-30]:
        old.unlink()


def restore(db, stream):
    # Restore only to a freshly provisioned lab database, never overwrite newer totals.
    with db.cursor() as cur:
        cur.execute("SELECT 1 FROM daily_reports LIMIT 1")
        if cur.fetchone():
            raise RuntimeError("nonempty target")
        db.begin()
        try:
            for line in stream:
                report, day, timestamp, limited, rows = json.loads(line)
                if report not in REPORTS or not isinstance(rows, list):
                    raise ValueError("archive")
                cur.execute(
                    "INSERT INTO daily_reports VALUES (%s,%s,%s,%s,%s)",
                    (
                        report,
                        date.fromisoformat(day),
                        datetime.fromisoformat(timestamp),
                        limited,
                        encode([aggregate(row) for row in rows]),
                    ),
                )
            db.commit()
        except Exception:
            db.rollback()
            raise
    republish(db)
