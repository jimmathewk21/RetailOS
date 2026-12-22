import secrets
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

from backend.storage import Storage
from test_accounts import Client, PASSWORD
from test_foundation import running


class AnalyticsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.key = secrets.token_hex(32)

    def call(self, client, path, method="GET", data=None, expected=200):
        status, value, _ = client.call(path, method, data)
        self.assertEqual(status, expected, value)
        return value

    def owner(self, port):
        client = Client(port, self.key)
        self.call(client, "/auth/enroll", "POST", {"username": "owner", "password": PASSWORD}, 201)
        return client

    def report(self, client, **params):
        return self.call(client, "/analytics?" + urlencode(params))

    def test_nine_categories_match_independent_synthetic_oracle(self):
        with running(self.path, RETAILOS_DESKTOP_KEY=self.key) as port:
            owner = self.owner(port)
            pending = self.call(owner, "/analytics")
            self.assertIsNone(pending["report"])
            self.assertTrue(pending["freshness"]["pending"])
            self.call(owner, "/data/warehouse/publish", "POST")
            empty = self.call(owner, "/analytics")["report"]
            self.assertEqual(empty["summary"]["event_lines"], 0)
            for key in ("margin", "average_order_minor"):
                self.assertIsNone(empty["summary"][key])
            self.assertIsNone(empty["inventory"]["turnover"])
            self.assertIsNone(empty["delivery"]["on_time_rate"])
            self.assertEqual(empty["pairs"], [])
            demo = self.call(owner, "/analytics/demo", "POST")
            self.assertTrue(demo["created"])
            self.assertFalse(self.call(owner, "/analytics/demo", "POST")["created"])
            dates = {key: demo[key] for key in ("start", "end")}
            stale = self.report(owner, **dates)
            self.assertTrue(stale["freshness"]["pending"])
            self.assertEqual(stale["report"]["summary"]["orders"], 0)
            self.call(owner, "/data/warehouse/publish", "POST")
            published = self.report(owner, **dates)
            self.assertFalse(published["freshness"]["pending"])
            before = published["freshness"]["published_at"]
            m = published["report"]
            self.assertEqual(tuple(m["summary"][key] for key in
                                   ("revenue_minor", "cost_minor", "profit_minor", "units", "orders", "reversed_orders")),
                             (3230, 1300, 1930, 15, 7, 1))
            self.assertAlmostEqual(m["summary"]["average_order_minor"], 3470 / 7, places=5)
            self.assertEqual([row["revenue_minor"] for row in m["monthly"]], [870, 1480, 0, 880])
            self.assertEqual([row["growth"] for row in m["monthly"]], [None, round(610 / 870, 6), -1, None])
            by_day = {row["period"]: row for row in m["daily"]}
            first = date.fromisoformat(demo["start"])
            second_day = (first + timedelta(days=1)).isoformat()
            self.assertEqual((by_day[second_day]["revenue_minor"], by_day[second_day]["orders"]), (870, 2))
            self.assertEqual([(row["city"], row["revenue_minor"]) for row in m["cities"]],
                             [("Pune", 1990), ("Kolkata", 1240)])
            self.assertAlmostEqual(sum(row["contribution"] for row in m["cities"]), 1)
            self.assertEqual([row["orders"] for row in m["stores"]], [2, 5])
            self.assertEqual([(row["sku"], row["units"]) for row in m["products_units"]],
                             [("BI-DEMO-TEA", 11), ("BI-DEMO-SOAP", 4)])
            self.assertEqual(m["products_revenue"][0]["revenue_minor"], 2750)
            self.assertEqual(m["categories"][1]["profit_minor"], 280)
            # Independent running closing valuation. Sum both stores each day before averaging.
            last = date.fromisoformat(demo["end"])
            starts = [date.fromisoformat(row["period"]) for row in m["monthly"]]
            changes = {starts[0].replace(day=2): -350, starts[1].replace(day=5): -500,
                       starts[1].replace(day=9): -100, starts[3].replace(day=3): -300,
                       starts[3].replace(day=4): -50, starts[3].replace(day=5): -100,
                       starts[3].replace(day=8): 100}
            running_value, total = 4100, 0
            days = (last - first).days + 1
            for step in range(days):
                running_value += changes.get(first + timedelta(days=step), 0)
                total += running_value
            i = m["inventory"]
            self.assertEqual((i["units"], i["low"], i["out_of_stock"], i["covered_days"]), (32, 2, 1, days))
            self.assertAlmostEqual(i["average_inventory_minor"], total / days)
            self.assertAlmostEqual(i["turnover"], 1300 / (total / days), places=5)
            self.assertEqual(m["delivery"], {"shipments": 3, "completed": 2, "average_days": 4.0,
                                             "on_time": 1, "pending": 1, "delayed": 1, "on_time_rate": .5})
            self.assertEqual([row["units"] for row in m["monthly"]], [4, 8, 0, 3])
            self.assertTrue(m["seasonal_products"])
            self.assertTrue(m["seasonal_categories"])
            self.assertEqual([(row["new"], row["returning"]) for row in m["acquisition"]],
                             [(1, 0), (1, 0), (0, 0), (1, 1)])
            self.assertEqual((m["customer_value"]["revenue_minor"], m["customer_value"]["profit_minor"],
                              m["customer_value"]["buyers"], m["customer_value"]["repeat_buyers"]), (2980, 1780, 3, 1))
            self.assertEqual(m["basket_orders"], 6)
            pair = m["pairs"][0]
            self.assertEqual((pair["frequency"], pair["support"], pair["lift"]), (2, .333333, .8))
            self.assertEqual(sorted((pair["a_confidence"], pair["b_confidence"])), [.4, .666667])
            limited = self.report(owner, **dates, city="Pune", category="Grocery", limit=1)["report"]
            self.assertEqual(limited["summary"]["revenue_minor"], 1750)
            self.assertEqual(len(limited["products_units"]), 1)
            self.assertEqual(limited["delivery"]["completed"], 1)
            one = self.report(owner, start=second_day, end=second_day)["report"]
            self.assertEqual(len(one["daily"]), 1)
            self.assertIsNone(one["monthly"][0]["growth"])
            self.assertEqual(one["summary"]["orders"], 2)
            with Storage(self.path).read() as source:
                gross, count = source.execute("SELECT sum(total_minor), count(*) FROM orders").fetchone()
                reversed_total = source.execute("SELECT sum(total_minor) FROM orders JOIN order_reversals ON order_id=orders.id").fetchone()[0]
                self.assertEqual((gross - reversed_total, count), (m["summary"]["revenue_minor"], m["summary"]["orders"]))
                customer_id = source.execute("SELECT id FROM customers WHERE name='BI Demo Asha'").fetchone()[0]
            self.call(owner, "/customers/" + customer_id, "PUT", {"name": "Renamed fixture", "active": False})
            self.assertTrue(self.report(owner, **dates)["freshness"]["pending"])
            self.call(owner, "/data/warehouse/publish", "POST")
            refreshed = self.report(owner, **dates)
            self.assertEqual(refreshed["report"]["acquisition"], m["acquisition"])
            self.assertNotEqual(refreshed["freshness"]["published_at"], before)

    def test_access_filters_and_missing_historical_cost(self):
        with running(self.path, RETAILOS_DESKTOP_KEY=self.key) as port:
            owner = self.owner(port)
            demo = self.call(owner, "/analytics/demo", "POST")
            dates = {key: demo[key] for key in ("start", "end")}
            with Storage(self.path).transaction() as db:
                db.execute("UPDATE inventory_movements SET unit_cost_minor=NULL WHERE kind='opening'")
            self.call(owner, "/data/warehouse/publish", "POST")
            result = self.report(owner, **dates)
            self.assertIsNone(result["report"]["inventory"]["turnover"])
            self.assertGreater(result["report"]["inventory"]["units"], 0)
            east = next(row["id"] for row in result["options"]["stores"] if row["city"] == "Kolkata")
            west = next(row["id"] for row in result["options"]["stores"] if row["city"] == "Pune")
            for role in ("analyst", "manager", "staff"):
                self.call(owner, "/users", "POST", {"username": role, "password": PASSWORD,
                          "role": role, "store_ids": [east]}, 201)
                member = Client(port, self.key)
                self.call(member, "/auth/login", "POST", {"username": role, "password": PASSWORD})
                if role == "staff":
                    self.call(member, "/analytics", expected=403)
                    continue
                scoped = self.report(member, **dates)
                self.assertEqual([row["id"] for row in scoped["options"]["stores"]], [east])
                self.assertEqual(scoped["report"]["summary"]["revenue_minor"], 1240)
                self.assertEqual(scoped["report"]["delivery"]["shipments"], 2)
                self.assertIsNone(scoped["freshness"]["event_sequence"])
                self.call(member, "/analytics?store=" + west, expected=403)
                self.assertEqual(self.report(member, **dates, city="Pune")["report"]["summary"]["event_lines"], 0)
                self.call(member, "/analytics/demo", "POST", expected=403)
                self.call(member, "/data/warehouse/publish", "POST", expected=403)
            self.call(Client(port, self.key), "/analytics", expected=401)
            for query in ("limit=0", "limit=51", "start=invalid", "start=2026-07-01&end=2026-06-01",
                          "start=2001-01-01", "store=" + "f" * 32, "product=" + "f" * 32):
                self.call(owner, "/analytics?" + query, expected=422)
