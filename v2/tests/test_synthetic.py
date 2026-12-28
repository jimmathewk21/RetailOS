import json
import os
import secrets
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError

from backend.storage import Storage
from backend.predictive import Training, train_pair
from backend.predictive_features import load_snapshot
from backend.synthetic import Simulation
from backend.synthetic_jobs import Start, SyntheticJobs
from backend.synthetic_workspace import MARKER, Workspace, read_json, safe_path
from backend.warehouse import Warehouse
from test_accounts import Client, PASSWORD, REPLACEMENT
from test_foundation import running


QUICK = dict(seed=173, stores=2, products=30, customers=100, start="2025-10-01",
             end="2025-10-30", orders_per_store_day=10, scenario="disruption")
BUSINESS = dict(seed=173, stores=3, products=75, customers=500, start="2025-08-01",
                end="2025-11-28", orders_per_store_day=20, scenario="disruption")


def payload(config, confirmation="GENERATE"):
    return {"config": config, "account": {"username": "sandbox-owner", "password": REPLACEMENT},
            "confirmation": confirmation}


class SyntheticTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.key = secrets.token_hex(32)

    def wait(self, status):
        until = time.monotonic() + 120
        while time.monotonic() < until:
            result = status()
            if result["job"]["status"] in {"ready", "failed", "cancelled"}:
                return result
            time.sleep(0.025)
        self.fail("Synthetic run did not reach a terminal state")

    def call(self, client, path, method="GET", data=None, expected=200):
        status, result, _ = client.call(path, method, data)
        self.assertEqual(status, expected, result)
        return result

    def test_limits_and_estimate(self):
        self.assertEqual(Simulation(**QUICK).estimate(),
                         dict(days=30, baseline_visits=600, maximum_visits=1200, maximum_sale_lines=4800, truth_rows=1800))
        for change in ({"seed": -1}, {"products": 5}, {"stores": 6}, {"customers": 1001},
                       {"start": "2025-10-26"}, {"start": "bad"}, {"end": "2099-10-30"},
                       {"start": "2020-10-05"}, {"start": "2025-05-04", "stores": 5, "orders_per_store_day": 25}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                Simulation(**{**QUICK, **change})

    def test_slot_refuses_unsafe_files_and_competing_launcher(self):
        workspace = Workspace(self.base)
        with workspace.lock(), self.assertRaises(RuntimeError):
            with Workspace(self.base).lock():
                self.fail("A second sidecar acquired the workspace lock")
        workspace.save({})
        slot = workspace.prepare("dataset-a", "test-run")
        original = self.base / "original.txt"
        original.write_text("unrelated", encoding="utf-8")
        os.link(original, slot / "analytics.duckdb")
        with self.assertRaises(ValueError):
            safe_path(slot / "analytics.duckdb")
        with self.assertRaises(ValueError):
            workspace.prepare("dataset-a", "replacement")
        self.assertEqual(original.read_text(encoding="utf-8"), "unrelated")
        self.assertEqual(read_json(slot / MARKER)["run_id"], "test-run")

    def test_determinism_replacement_interruption_and_publication_failure(self):
        workspace = Workspace(self.base)
        jobs = SyntheticJobs(workspace)
        self.addCleanup(jobs.close)

        def generate(config, confirmation):
            jobs.start(Start(**payload(config, confirmation)))
            result = self.wait(jobs.status)
            jobs.thread.join()
            self.assertEqual(result["job"]["status"], "ready", result["job"])
            return result

        def facts():
            directory = workspace.root / workspace.state()["current"]
            with Storage(directory).read() as db:
                return (db.execute("""SELECT o.id,o.customer_id,o.posted_at,i.product_id,i.quantity,
                                            i.price_minor,i.cost_minor,r.id,r.reversed_at FROM orders o
                                     JOIN order_items i ON i.order_id=o.id LEFT JOIN order_reversals r ON r.order_id=o.id
                                     ORDER BY o.id,i.product_id""").fetchall(),
                        db.execute("""SELECT store_id,product_id,kind,quantity,balance_after,request_id,
                                            order_id,recorded_at,unit_cost_minor FROM inventory_movements
                                     ORDER BY store_id,product_id,recorded_at,rowid""").fetchall(),
                        db.execute("SELECT * FROM shipments ORDER BY id").fetchall(),
                        (directory / "truth.jsonl").read_bytes())

        first = generate(QUICK, "GENERATE")
        before = facts()
        second = generate(QUICK, "REPLACE")
        self.assertEqual(facts(), before)
        self.assertNotEqual(first["job"]["run_id"], second["job"]["run_id"])
        self.assertEqual(first["job"]["summary"], second["job"]["summary"])
        third = generate({**QUICK, "seed": 174}, "REPLACE")
        self.assertNotEqual(facts(), before)
        previous_slot = workspace.state()["current"]
        with patch.object(Warehouse, "publish", side_effect=RuntimeError("synthetic test failure")):
            jobs.start(Start(**payload(QUICK, "REPLACE")))
            failed = self.wait(jobs.status)
            jobs.thread.join()
        self.assertEqual(failed["job"]["status"], "failed")
        self.assertIn("published", failed["job"]["message"])
        self.assertEqual(workspace.state()["current"], previous_slot)
        self.assertEqual(failed["dataset"]["run_id"], third["job"]["run_id"])
        entered = threading.Event()
        release = threading.Event()
        def delayed(*args):
            entered.set()
            release.wait(10)
            args[-1]("generating", 1, {})

        with patch("backend.synthetic_jobs.simulate", delayed):
            jobs.start(Start(**payload(QUICK, "REPLACE")))
            self.assertTrue(entered.wait(10))
            jobs.cancelled.set()
            release.set()
            self.assertEqual(self.wait(jobs.status)["job"]["status"], "cancelled")
            jobs.thread.join()
        self.assertEqual(workspace.state()["current"], previous_slot)
        workspace.save({**workspace.state(), "job": {"status": "queued", "run_id": "interrupted-test"}})
        SyntheticJobs(workspace).recover()
        self.assertEqual(workspace.state()["job"]["status"], "failed")
        self.assertEqual(workspace.state()["current"], previous_slot)

    def test_api_isolation_roles_and_business_reconciliation(self):
        with running(self.base, RETAILOS_DESKTOP_KEY=self.key) as port:
            live = Client(port, self.key)
            self.call(live, "/synthetic", expected=401)
            self.call(live, "/auth/enroll", "POST", {"username": "primary-owner", "password": PASSWORD}, 201)
            self.call(live, "/demo", "POST")
            original = self.call(live, "/stores")
            for role in ("manager", "staff", "analyst"):
                self.call(live, "/users", "POST", {"username": role, "password": PASSWORD,
                          "role": role, "store_ids": [original[0]["id"]]}, 201)
                member = Client(port, self.key)
                self.call(member, "/auth/login", "POST", {"username": role, "password": PASSWORD})
                self.call(member, "/synthetic", expected=403)
                for route, body in (("/preview", QUICK), ("/runs", payload(QUICK)), ("/cancel", None),
                                    ("/switch", {"target": "synthetic"})):
                    self.call(member, "/synthetic" + route, "POST", body, 403)
            self.call(live, "/synthetic/reset", "POST", {"path": str(self.base)}, 404)
            self.call(live, "/synthetic/switch", "POST", {"target": "synthetic", "path": str(self.base)}, 422)
            self.call(live, "/synthetic/preview", "POST", QUICK)
            self.call(live, "/synthetic/runs", "POST", payload(QUICK), 202)
            ready = self.wait(lambda: self.call(live, "/synthetic"))
            self.assertEqual(ready["job"]["status"], "ready", ready["job"])
            self.assertEqual(self.call(live, "/stores"), original)
            self.call(live, "/synthetic/switch", "POST", {"target": "synthetic"})
            live_cookie = live.cookie

        with running(self.base, RETAILOS_DESKTOP_KEY=self.key) as port:
            sandbox = Client(port, self.key)
            sandbox.cookie = live_cookie
            self.assertIsNone(self.call(sandbox, "/auth/state")["user"])
            self.assertEqual(self.call(sandbox, "/auth/state")["workspace"], "synthetic")
            self.call(sandbox, "/auth/login", "POST", {"username": "primary-owner", "password": PASSWORD}, 401)
            self.call(sandbox, "/auth/login", "POST", {"username": "sandbox-owner", "password": REPLACEMENT})
            shops = self.call(sandbox, "/stores")
            self.assertTrue(all(shop["name"].startswith("Synthetic") for shop in shops))
            for path in ("/workspace/backup", "/data/imports", "/decisions", "/decisions/automation", "/decisions/intelligence", "/whatsapp"):
                self.call(sandbox, path, expected=404)
            self.call(sandbox, "/synthetic/runs", "POST", payload(QUICK, "REPLACE"), 409)
            report = self.call(sandbox, "/analytics?start=2025-10-01&end=2025-10-30")
            self.assertFalse(report["freshness"]["pending"])
            report = report["report"]
            summary = ready["job"]["summary"]
            self.assertEqual((report["summary"]["orders"], report["summary"]["revenue_minor"], report["summary"]["profit_minor"]),
                             (summary["orders"], summary["net_revenue_minor"], summary["gross_profit_minor"]))
            self.assertGreater(summary["reversals"], 0)
            self.assertGreater(summary["unfulfilled_units"], 0)
            for key in ("cities", "products_revenue", "seasonal_products", "pairs", "acquisition"):
                self.assertTrue(report[key], key)
            self.assertGreater(report["customer_value"]["repeat_buyers"], 0)
            self.assertIsNotNone(report["inventory"]["turnover"])
            self.assertGreater(report["delivery"]["shipments"], 0)
            balances = self.call(sandbox, f"/stores/{shops[0]['id']}/inventory/workspace")
            self.assertEqual(balances["total"], QUICK["products"])
            self.assertEqual(len(self.call(sandbox, "/predictive")["stores"]), 2)
            self.call(sandbox, "/users", "POST", {"username": "synthetic-analyst", "password": REPLACEMENT,
                      "role": "analyst", "store_ids": [shops[0]["id"]]}, 201)
            analyst = Client(port, self.key)
            self.call(analyst, "/auth/login", "POST", {"username": "synthetic-analyst", "password": REPLACEMENT})
            self.call(analyst, "/synthetic", expected=403)
            self.call(analyst, "/analytics?store=" + shops[1]["id"], expected=403)
            self.call(analyst, f"/stores/{shops[1]['id']}/inventory/workspace", expected=403)
            self.call(sandbox, "/synthetic/switch", "POST", {"target": "live"})

        with running(self.base, RETAILOS_DESKTOP_KEY=self.key) as port:
            live = Client(port, self.key)
            self.call(live, "/auth/login", "POST", {"username": "primary-owner", "password": PASSWORD})
            self.assertEqual(self.call(live, "/stores"), original)
            self.assertEqual(self.call(live, "/auth/state")["workspace"], "live")
            self.call(live, "/auth/login", "POST", {"username": "sandbox-owner", "password": REPLACEMENT}, 401)

    def test_representative_volume(self):
        workspace = Workspace(self.base)
        jobs = SyntheticJobs(workspace)
        self.addCleanup(jobs.close)
        for config, word in ((QUICK, "GENERATE"), (BUSINESS, "REPLACE")):
            jobs.start(Start(**payload(config, word)))
            result = self.wait(jobs.status)["job"]
            jobs.thread.join()
            self.assertEqual(result["status"], "ready", result)
            self.assertTrue(result["summary"]["reconciled"])
            self.assertGreater(result["summary"]["orders"], Simulation(**config).opportunities // 2)
            self.assertEqual(result["summary"]["stock_balances"], config["stores"] * config["products"])
            directory = workspace.root / workspace.state()["current"]
            self.assertEqual(read_json(directory / MARKER)["run_id"], result["run_id"])
            print("SYNTHETIC_BENCHMARK " + json.dumps(result), flush=True)
            fixture = Storage(directory)
            fixture.open()
            try:
                with fixture.analytical_read() as target, fixture.read() as source:
                    snapshot = load_snapshot(target, source, synthetic_end=config["end"])
                started = time.perf_counter()
                artifacts = [train_pair(pair, Training())[0] for pair in snapshot["pairs"]]
                elapsed = time.perf_counter() - started
                self.assertTrue(all(row["synthetic"] and row["data_end"] == config["end"] for row in artifacts))
                self.assertTrue(any("daily" in row["forecasts"]["7"] for row in artifacts))
                evaluated = next((row["forecasts"]["7"] for row in artifacts
                                  if row["forecasts"]["7"]["state"] == "evaluated"), None)
                print("SYNTHETIC_ML", config["end"], len(artifacts), round(elapsed, 3),
                      evaluated["holdout"] if evaluated else "limited-history baseline only", flush=True)
            finally:
                fixture.close()
