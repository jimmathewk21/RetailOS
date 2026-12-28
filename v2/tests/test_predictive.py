import secrets
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path

from backend.predictive import Training, recommend
from backend.predictive_features import Day, calendar
from backend.predictive_models import (classification_split, errors, forecast, forecast_windows,
                                       labeled_stockouts, train_forecast, train_risk)
from backend.storage import Storage
from test_accounts import Client, PASSWORD
from test_foundation import running


class TemporalTests(unittest.TestCase):
    def days(self, count, demand):
        return [Day(date(2026, 1, 1) + timedelta(days=i), demand(i), 0, 200, False, 0) for i in range(count)]

    def test_calendar_and_temporal_features(self):
        start = date(2026, 1, 1)
        days = calendar(start, start + timedelta(days=3), None, {},
                        {start: [(4, 4)], start + timedelta(days=2): [(0, 0), (7, 7)]})
        self.assertEqual([d.demand for d in days], [None, 0, None, 0])
        self.assertEqual([d.stocked_out for d in days], [None, False, True, False])
        for horizon in (7, 14, 30):
            val, test = forecast_windows(175, horizon)
            self.assertLessEqual(max(val) + horizon, min(test))
            self.assertLessEqual(max(test) + horizon, 175)
        history = self.days(80, lambda i: i % 7)
        before, _ = forecast("lag_ridge", history[:55], 7)
        changed = history[:55] + self.days(25, lambda _: 100)
        self.assertEqual(forecast("lag_ridge", changed[:55], 7)[0], before)
        self.assertEqual(forecast("small_forest", changed[:55], 7)[0], forecast("small_forest", history[:55], 7)[0])
        self.assertEqual(errors([0, 0], [1, 1]), {"samples": 2, "mae": 1.0, "rmse": 1.0, "wape": None})

    def test_baselines_and_observed_labels(self):
        days = self.days(175, lambda i: (i % 7) * 2)
        selected = train_forecast(days, 30)
        self.assertEqual(selected["state"], "evaluated")
        self.assertEqual(selected["method"], "seasonal_naive")
        self.assertEqual(selected["holdout"]["seasonal_naive"]["mae"], 0)
        self.assertGreater(selected["holdout"]["moving_average"]["mae"], 0)
        self.assertEqual(len(selected["daily"]), 30)
        self.assertIn("historical_average", selected["holdout"])
        self.assertIn("small_forest", selected["holdout"])
        self.assertLess(selected["validation_dates"][-1], selected["holdout_dates"][0])
        self.assertEqual(train_forecast(days[:15], 7)["state"], "fallback")
        self.assertEqual(train_forecast(days[:15], 14)["state"], "unavailable")
        self.assertEqual(train_forecast(self.days(60, lambda _: None), 7)["state"], "unavailable")
        zero = train_forecast(self.days(175, lambda _: 0), 7)
        self.assertIsNone(zero["holdout"]["seasonal_naive"]["wape"])
        a = self.days(80, lambda i: i % 7)
        idx = 34
        old = a[idx]
        b = a[:idx] + [Day(old.date, None, None, 0, True, 0)] + a[idx + 1:]
        labels_a = {origin: (x, y) for origin, x, y in labeled_stockouts(a)}
        labels_b = {origin: (x, y) for origin, x, y in labeled_stockouts(b)}
        for origin in (32, 33, 34):
            self.assertEqual(labels_a[origin][0], labels_b[origin][0])
            self.assertEqual((labels_a[origin][1], labels_b[origin][1]), (0, 1))
        train, test = classification_split(b)
        self.assertLessEqual(train[-1][0] + 3, test[0][0])
        self.assertEqual(train_risk(a, 4, 7)["method"], "stock_vs_three_day_demand")

    def test_advice_uses_integers_and_configured_safety(self):
        result = recommend({"stock": 6, "cost_minor": 1234}, [2.1] * 7, Training(), "high")
        self.assertEqual((result["quantity"], result["estimated_minor"], result["coverage_days"]), (9, 11106, 2.86))
        zero = recommend({"stock": 6, "cost_minor": 1234}, [0] * 7, Training(), "low")
        self.assertEqual(zero["quantity"], 0)
        self.assertIsNone(zero["coverage_days"])


class PredictiveRuntime(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.key = secrets.token_hex(32)

    def call(self, client, path, method="GET", data=None, status=200):
        actual, body, _ = client.call(path, method, data)
        self.assertEqual(actual, status, body)
        return body

    def wait(self, client, wanted):
        until = time.monotonic() + 15
        while time.monotonic() < until:
            report = self.call(client, "/predictive")
            if report["latest"]["state"] != "running":
                self.assertEqual(report["latest"]["state"], wanted, report["latest"])
                return report
            time.sleep(.1)
        self.fail("Training did not finish")

    def state(self):
        with Storage(self.path).read() as db:
            return {table: db.execute("SELECT * FROM " + table + " ORDER BY rowid").fetchall()
                    for table in ("orders", "inventory", "inventory_movements", "retail_events")}

    def test_demo_training_persistence_failure_and_scope(self):
        with running(self.path, RETAILOS_DESKTOP_KEY=self.key) as port:
            client = Client(port, self.key)
            self.call(client, "/auth/enroll", "POST", {"username": "owner", "password": PASSWORD}, 201)
            self.assertIsNone(self.call(client, "/predictive")["model"])
            self.call(client, "/predictive/train", "POST", {}, 409)
            self.call(client, "/data/warehouse/publish", "POST")
            self.call(client, "/predictive/train", "POST", {}, 202)
            self.assertIsNone(self.wait(client, "failed")["model"])
            self.assertTrue(self.call(client, "/predictive/demo", "POST")["created"])
            self.assertFalse(self.call(client, "/predictive/demo", "POST")["created"])
            self.call(client, "/data/warehouse/publish", "POST")
            state = self.state()
            self.call(client, "/predictive/train", "POST", {}, 202)
            report = self.wait(client, "ready")
            self.assertEqual(state, self.state())
            version = report["model"]["id"]
            by_name = {pair["store"]: pair for pair in report["series"]}
            coast, hill = by_name["ML Demo Coast"], by_name["ML Demo Hill"]
            self.assertTrue(coast["synthetic"] and hill["synthetic"])
            self.assertEqual(set(coast["forecasts"]), {"7", "14", "30"})
            for forecast in coast["forecasts"].values():
                self.assertEqual(forecast["state"], "evaluated")
                self.assertTrue(forecast["holdout"][forecast["method"]]["samples"])
            self.assertGreater(hill["stockout_days"], 0)
            self.assertEqual(hill["risk"]["method"], "balanced_logistic")
            self.assertGreater(hill["risk"]["holdout"]["positives"], 0)
            self.assertGreater(len(coast["anomalies"]["observations"]), 0)
            self.assertTrue(coast["advice"]["id"])
            self.assertEqual(self.call(client, "/predictive/train", "POST", {}, 202),
                             {"id": version, "state": "ready", "reused": True})
            with Storage(self.path).transaction() as db:
                db.execute("""CREATE TRIGGER fail_prediction BEFORE INSERT ON predictive_series
                              BEGIN SELECT RAISE(ABORT,'synthetic test'); END""")
            self.call(client, "/predictive/train", "POST", {"lead_days": 4}, 202)
            failed = self.wait(client, "failed")
            self.assertEqual(failed["model"]["id"], version)
            self.assertEqual(failed["series"], report["series"])
            self.assertEqual(state, self.state())
            with Storage(self.path).transaction() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM predictive_series").fetchone(), (2,))
                db.execute("DROP TRIGGER fail_prediction")
            self.call(client, "/users", "POST", {"username": "analyst", "password": PASSWORD,
                      "role": "analyst", "store_ids": [coast["store_id"]]}, 201)
            analyst = Client(port, self.key)
            self.call(analyst, "/auth/login", "POST", {"username": "analyst", "password": PASSWORD})
            scoped = self.call(analyst, "/predictive")
            self.assertEqual([p["store_id"] for p in scoped["series"]], [coast["store_id"]])
            self.assertIsNone(scoped["latest"])
            self.call(analyst, "/predictive?store=" + hill["store_id"], status=403)
            self.call(analyst, "/predictive/train", "POST", {}, 403)
            self.call(analyst, "/predictive/demo", "POST", status=403)
        with running(self.path, RETAILOS_DESKTOP_KEY=self.key) as port:
            client = Client(port, self.key)
            self.call(client, "/auth/login", "POST", {"username": "owner", "password": PASSWORD})
            persisted = self.call(client, "/predictive")
            self.assertEqual(persisted["model"]["id"], version)
            self.assertEqual(persisted["series"], report["series"])
            with Storage(self.path).transaction() as db:
                db.execute("UPDATE products SET name=name || ' (updated)'")
            self.assertTrue(self.call(client, "/predictive")["stale"])
            self.call(client, "/predictive/train", "POST", {}, 409)
            for pair in report["series"]:
                forecast = pair["forecasts"]["7"]
                if forecast["state"] == "evaluated":
                    print(pair["store"], "usable", pair["usable_days"], "training_seconds", pair["training_seconds"],
                          "7-day heldout", forecast["method"], forecast["holdout"], "risk", pair["risk"]["holdout"])
