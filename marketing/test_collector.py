import os
import subprocess
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import collect
import pymysql
import sources
import storage

NOW = datetime(2026, 12, 19, 6, tzinfo=timezone.utc)
DAY = NOW.date()


class Collector(unittest.TestCase):
    @patch.dict(os.environ, NR_DAYS="29")
    def test_due_and_resume(self):
        window = collect.window
        prev = (DAY, NOW)
        self.assertIsNone(window("conversions", prev, NOW + timedelta(hours=5), False))
        self.assertEqual(window("conversions", prev, NOW + timedelta(hours=6), False)[1], DAY)
        self.assertEqual(window("conversions", prev, NOW, True)[0], DAY - timedelta(days=1))
        self.assertEqual(window("seo", None, NOW, False)[1], date(2026, 12, 15))
        self.assertIsNone(window("overview", (date(2026, 12, 18), NOW), NOW, False))
        old = (date(2026, 8, 1), NOW - timedelta(days=140))
        self.assertEqual(window("conversions", old, NOW, False)[0], date(2026, 11, 21))
        self.assertEqual(window("traffic", old, NOW, False)[0], date(2026, 7, 30))

    @patch.dict(os.environ, GA4_PROPERTY_ID="1")
    @patch("sources.post")
    def test_ga(self, post):
        post.return_value = {
            "rowCount": 2,
            "metadata": {"timeZone": "America/Panama"},
            "rows": [
                {
                    "dimensionValues": [{"value": "/private?ticket=hidden"}],
                    "metricValues": [{"value": "1"}] * 3,
                }
            ],
        }
        rows, limited = sources.analytics(None, "pages", DAY)
        self.assertTrue(limited)
        self.assertEqual(rows[0]["pagePath"], "unclassified")
        self.assertNotIn("hidden", str(rows))
        post.return_value["metadata"]["timeZone"] = "UTC"
        with self.assertRaises(ValueError):
            sources.analytics(None, "pages", DAY)

    @patch("sources.post")
    def test_search(self, post):
        post.return_value = {
            "rows": [
                dict(keys=[k], clicks=1, impressions=2, position=1.1, ctr=0.5)
                for k in ["hidden@example.org", "firma electrónica"]
            ]
        }
        rows, limited = sources.search(None, "keywords", DAY)
        self.assertTrue(limited)
        self.assertEqual([r["key"] for r in rows], ["firma electrónica"])
        self.assertEqual(post.call_args.args[2]["dataState"], "final")

    @patch.dict(os.environ, NR_ACCOUNT_ID="1")
    @patch("sources.post")
    def test_conversions(self, post):
        row = {
            "facet": [(DAY - date(1970, 1, 1)).days, "paid", "meta", "hidden"],
            "total": 1,
            "baseCents": 6000.0,
            "taxCents": 420.0,
            "email": "hidden",
        }
        post.return_value = {"data": {"actor": {"account": {"nrql": {"results": [row]}}}}}
        result = sources.conversions(None, DAY, DAY, NOW)
        self.assertNotIn("hidden", str(result))
        self.assertEqual(result[DAY][0][0]["taxCents"], 420)
        row["taxCents"] = 420.5
        with self.assertRaises(ValueError):
            sources.conversions(None, DAY, DAY, NOW)
        post.return_value["errors"] = [{}]
        with self.assertRaises(RuntimeError):
            sources.conversions(None, DAY, DAY, NOW)

    @patch("sources.google.auth.default", return_value=(object(), None))
    @patch("sources.impersonated_credentials.Credentials")
    @patch("sources.AuthorizedSession")
    @patch.dict(os.environ, GOOGLE_READER="123-compute@developer.gserviceaccount.com")
    def test_scopes(self, session, credentials, default):
        for name, scope in [("GA4", "analytics.readonly"), ("Search Console", "webmasters.readonly")]:
            sources.client(name)
            self.assertEqual(
                credentials.call_args.kwargs["target_scopes"],
                ["https://www.googleapis.com/auth/" + scope],
            )
            self.assertEqual(credentials.call_args.kwargs["lifetime"], 300)
        self.assertEqual(session.call_count, 2)

    @patch("storage.state", return_value=None)
    @patch("storage.save")
    @patch("collect.pull")
    def test_failure_isolated(self, pull, save, _):
        def pull_one(report, start, end, now):
            if report == "seo":
                raise RuntimeError("hidden")
            return {start + timedelta(days=i): ([], False) for i in range((end - start).days + 1)}

        pull.side_effect = pull_one
        self.assertEqual(collect.sync(Mock(), NOW), ["seo"])
        self.assertEqual(save.call_count, 8)


@unittest.skipUnless(os.environ.get("TEST_MYSQL_PORT"), "local disposable MySQL only")
class Integration(unittest.TestCase):
    def test_retry_and_backup(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(storage, "REPORT_DIR", Path(tmp) / "reports"),
            patch.object(storage, "BACKUP_DIR", Path(tmp) / "backups"),
            pymysql.connect(
                host="127.0.0.1",
                port=int(os.environ["TEST_MYSQL_PORT"]),
                database="ventago_marketing",
                user="marketing_test",
                password=os.environ["TEST_MYSQL_PASSWORD"],
                autocommit=True,
            ) as db,
        ):
            old = storage.state(db, "events")
            record = {DAY: ([{"eventCount": 1}], False)}
            with patch("storage.publish", side_effect=OSError()):
                with self.assertRaises(OSError):
                    storage.save(db, "events", record, NOW - timedelta(days=1))
            self.assertEqual(storage.state(db, "events"), old)
            for n in (2, 2):
                storage.save(db, "events", {DAY: ([{"eventCount": n}], False)}, NOW)
            self.assertEqual(storage.state(db, "events"), (DAY, NOW))
            with self.assertRaises(pymysql.Error):
                storage.save(db, "events", {DAY: ([], False), DAY + timedelta(days=1): ([], None)}, NOW)
            self.assertEqual(storage.state(db, "events"), (DAY, NOW))
            self.assertEqual(len([r for r in storage.history(db) if r[0] == "events"]), 1)
            key = Path(tmp) / "key"
            subprocess.run(["age-keygen", "-o", str(key)], check=True, stderr=subprocess.DEVNULL)
            public = subprocess.check_output(["age-keygen", "-y", str(key)], text=True).strip()
            with patch.dict(os.environ, AGE_RECIPIENT=public):
                storage.backup(db, DAY)
            raw = subprocess.check_output(
                ["age", "-d", "-i", str(key), str(next(storage.BACKUP_DIR.glob("*.age")))]
            )
            self.assertIn(b'"eventCount":2', raw)
            with self.assertRaises(RuntimeError):
                storage.restore(db, raw.splitlines())
            with patch.object(storage, "REPORT_DIR", Path(tmp) / "restored"):
                storage.republish(db)
                self.assertIn(
                    '"eventCount":2', (storage.REPORT_DIR / "events" / f"{DAY}.json").read_text()
                )
            storage.save(db, "conversions", {DAY: ([{"event": "paid"}], False)}, NOW)
            with self.assertRaises(ValueError):
                storage.save(db, "conversions", {DAY: ([], False)}, NOW)
            storage.republish(db)
            self.assertTrue((storage.REPORT_DIR / "events" / f"{DAY}.json").exists())
