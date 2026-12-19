import hashlib
import os
import subprocess
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import collect
import pymysql
import sources
import storage

NOW = datetime(2026, 12, 19, 6, tzinfo=timezone.utc)
DAY = NOW.date()


def payment(n):
    return dict(
        event="paid", channel="google", campaign="none", count=n, baseCents=n * 6000, taxCents=n * 420
    )


class CatalogContract(unittest.TestCase):
    def test_shared_catalog(self):
        # Change the contract and its digest together in homelab, IT and marketing-ops.
        raw = Path(__file__).with_name("catalog.py").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), "bc99648f4db373195e6c0b12797f0830dc5be5a306c152fe4ffeb04d474704ff")


class Collector(unittest.TestCase):
    @patch.dict(os.environ, NR_DAYS="5")
    def test_closed_days_and_replay(self):
        yesterday = DAY - collect.DAY
        self.assertEqual(collect.window(None, NOW), (DAY - 5 * collect.DAY, yesterday))
        self.assertIsNone(collect.window((yesterday, NOW), NOW))
        self.assertEqual(
            collect.window((yesterday, NOW), NOW + 3 * collect.DAY),
            (yesterday, yesterday + 3 * collect.DAY),
        )
        self.assertEqual(
            collect.window((yesterday, NOW), NOW + 10 * collect.DAY)[0], DAY + 5 * collect.DAY
        )
        self.assertEqual(collect.window(None, NOW - timedelta(hours=2))[1], yesterday - collect.DAY)
        self.assertEqual(collect.window((yesterday, NOW), NOW, True), collect.window(None, NOW))

    @patch("sources.client")
    @patch("storage.state")
    @patch("storage.save")
    def test_once_and_incomplete(self, save, state, client):
        state.return_value = (DAY - collect.DAY, NOW)
        collect.sync(None, NOW)
        client.assert_not_called()
        with patch("sources.conversions", return_value={}):
            with self.assertRaises(ValueError):
                collect.sync(None, NOW + collect.DAY)
        save.assert_not_called()

    def test_scope(self):
        with self.assertRaises(ValueError):
            storage.save(None, "seo", {}, NOW)
        with patch("sources.secret", return_value="fake") as secret:
            with sources.client() as client:
                self.assertFalse(client.trust_env)
            secret.assert_called_once_with("newrelic")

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
            old = storage.state(db, "conversions")
            record = {DAY: ([payment(1)], False)}
            with patch("storage.publish", side_effect=OSError()):
                with self.assertRaises(OSError):
                    storage.save(db, "conversions", record, NOW - timedelta(days=1))
            self.assertEqual(storage.state(db, "conversions"), old)
            for n in (2, 2):
                storage.save(db, "conversions", {DAY: ([payment(n)], False)}, NOW)
            self.assertEqual(storage.state(db, "conversions"), (DAY, NOW))
            with self.assertRaises(pymysql.Error):
                storage.save(
                    db,
                    "conversions",
                    {DAY: ([payment(3)], False), DAY + timedelta(days=1): ([], None)},
                    NOW,
                )
            self.assertEqual(storage.state(db, "conversions"), (DAY, NOW))
            self.assertEqual(len([r for r in storage.history(db) if r[0] == "conversions"]), 1)
            key = Path(tmp) / "key"
            subprocess.run(["age-keygen", "-o", str(key)], check=True, stderr=subprocess.DEVNULL)
            public = subprocess.check_output(["age-keygen", "-y", str(key)], text=True).strip()
            with patch.dict(os.environ, AGE_RECIPIENT=public):
                storage.backup(db, DAY)
            raw = subprocess.check_output(
                ["age", "-d", "-i", str(key), str(next(storage.BACKUP_DIR.glob("*.age")))]
            )
            self.assertIn(b'"count":2', raw)
            with self.assertRaises(RuntimeError):
                storage.restore(db, raw.splitlines())
            with patch.object(storage, "REPORT_DIR", Path(tmp) / "restored"):
                storage.republish(db)
                self.assertIn(
                    '"count":2', (storage.REPORT_DIR / "conversions" / f"{DAY}.json").read_text()
                )

            with self.assertRaises(ValueError):
                storage.save(db, "conversions", {DAY: ([], False)}, NOW)
            storage.republish(db)
            self.assertTrue((storage.REPORT_DIR / "conversions" / f"{DAY}.json").exists())
