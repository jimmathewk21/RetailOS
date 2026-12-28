import json
import secrets
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from backend.predictive import ALGORITHM
from backend.storage import Storage
from test_accounts import Client, PASSWORD
from test_foundation import running


INTELLIGENCE = "/decisions/intelligence"
REASON = {"reason": "Disposable fixture review"}


class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.storage = Storage(self.directory)
        self.key = secrets.token_hex(32)

    def call(self, client, path, method="GET", body=None, expected=200):
        code, result, _ = client.call(path, method, body)
        self.assertEqual(code, expected, result)
        return result

    def login(self, port, username):
        client = Client(port, self.key)
        self.call(client, "/auth/login", "POST", {"username": username, "password": PASSWORD})
        return client

    def fixture(self, port, *, synthetic=False):
        owner = Client(port, self.key)
        self.call(owner, "/auth/enroll", "POST", {"username": "owner", "password": PASSWORD}, 201)
        stores = [self.call(owner, "/stores", "POST", {"code": code, "name": code}, 201)["id"]
                  for code in ("NORTH", "SOUTH", "EAST")]
        first, second = [self.call(owner, "/products", "POST", {
            "sku": code, "name": code, "category": "Goods", "price_minor": 700, "cost_minor": 300,
        }, 201)["id"] for code in ("TEA", "RICE")]
        if synthetic:
            self.call(owner, f"/stores/{stores[0]}/inventory/movements", "POST", {
                "product_id": first, "request_id": uuid4().hex, "kind": "opening", "quantity": 1,
                "reason": "Synthetic BI opening stock", "reference": "Legacy demo fixture",
            }, 201)
        published = self.call(owner, "/data/warehouse/publish", "POST")["published_at"]
        run = uuid4().hex
        with self.storage.transaction() as db:
            operator = db.execute("SELECT id FROM users WHERE username='owner'").fetchone()[0]
            source_id, revision = db.execute("SELECT id,revision FROM analytical_source").fetchone()
            db.execute("""INSERT INTO predictive_runs(id,source_id,source_revision,published_at,settings,algorithm,
                                                      state,actor_id,finished_at)
                          VALUES (?,?,?,?,?,?,'ready',?,CURRENT_TIMESTAMP)""",
                       (run, source_id, revision, published, "{}", ALGORITHM, operator))
            db.execute("INSERT INTO predictive_active VALUES (1,?)", (run,))
            for store, product in [(store, first) for store in stores] + [(stores[0], second)]:
                payload = {"stock": 0, "threshold": 2, "usable_days": 50, "cost_minor": 300,
                           "synthetic": synthetic and store != stores[0],
                           "data_end": datetime.now(timezone.utc).date().isoformat(),
                           "risk": {"level": "high", "method": "stock_vs_three_day_demand"},
                           "anomalies": {"observations": []}}
                db.execute("INSERT INTO predictive_series VALUES (?,?,?,?)", (run, store, product, json.dumps(payload)))
        return owner, stores

    def member(self, owner, port, username, role, store):
        self.call(owner, "/users", "POST", {"username": username, "password": PASSWORD,
                                           "role": role, "store_ids": [store]}, 201)
        return self.login(port, username)

    def records(self, owner):
        return self.call(owner, INTELLIGENCE)["decisions"]

    def evaluate(self, owner):
        return self.call(owner, INTELLIGENCE + "/evaluate", "POST")["intelligence"]

    def business_facts(self):
        with self.storage.read() as db:
            return [db.execute("SELECT count(*) FROM " + table).fetchone()[0]
                    for table in ("orders", "order_payments", "inventory_movements", "purchase_orders", "retail_events")]

    def test_advisory_approval_scope_retry_expiry_and_restart(self):
        with running(self.directory, RETAILOS_DESKTOP_KEY=self.key) as port:
            owner, stores = self.fixture(port)
            before = self.business_facts()
            manager = self.member(owner, port, "manager", "manager", stores[0])
            analyst = self.member(owner, port, "analyst", "analyst", stores[0])
            staff = self.member(owner, port, "staffer", "staff", stores[0])
            self.call(staff, INTELLIGENCE, expected=403)
            self.call(manager, INTELLIGENCE + "/policy", "PUT", {}, 403)
            self.call(analyst, INTELLIGENCE + "/evaluate", "POST", expected=403)
            self.call(owner, INTELLIGENCE + "/policy", "PUT", {"mode": "advisory"})
            self.assertEqual(self.evaluate(owner)["recommended"], 4)
            self.assertEqual(self.evaluate(owner)["recommended"], 0)
            records = self.records(owner)
            self.assertEqual(set(item["status"] for item in records), {"recommended"})
            local = [item for item in records if item["store_id"] == stores[0]]
            remote = next(item for item in records if item["store_id"] != stores[0])
            self.assertEqual(len(self.records(manager)), 2)
            self.call(manager, INTELLIGENCE + "/" + remote["id"], expected=403)
            path = INTELLIGENCE + "/" + local[0]["id"]
            self.assertEqual([item["status"] for item in self.call(manager, path)["history"]],
                             ["detected", "recommended"])
            self.call(manager, path + "/approve", "POST", REASON, 409)
            self.assertEqual(self.business_facts(), before)
            self.call(owner, INTELLIGENCE + "/policy", "PUT", {"mode": "human"})
            self.call(analyst, path + "/approve", "POST", REASON, 403)
            self.call(manager, path + "/execute", "POST", REASON, 409)
            self.call(manager, path + "/approve", "POST", REASON)
            with self.storage.transaction() as db:
                db.execute("""CREATE TRIGGER fixture_task_failure BEFORE INSERT ON intelligence_tasks
                              BEGIN SELECT raise(ABORT,'fixture task failure'); END""")
            self.call(manager, path + "/execute", "POST", REASON, 409)
            self.assertIsNone(self.call(manager, path)["receipt"])
            with self.storage.transaction() as db:
                db.execute("DROP TRIGGER fixture_task_failure")
            with ThreadPoolExecutor(2) as pool:
                executions = list(pool.map(lambda _: self.call(manager, path + "/execute", "POST", REASON), range(2)))
            self.assertEqual(executions[0]["receipt"]["id"], executions[1]["receipt"]["id"])
            self.assertEqual(self.call(manager, path)["receipt"]["mode"], "human")
            self.call(manager, path + "/dismiss", "POST", REASON)
            self.assertIsNotNone(self.call(manager, path)["receipt"]["dismissed_at"])
            with self.storage.transaction() as db:
                db.execute("UPDATE intelligence_decisions SET created_at=1,expires_at=2 WHERE id=?", (local[1]["id"],))
            self.call(manager, INTELLIGENCE + "/" + local[1]["id"] + "/approve", "POST", REASON, 409)
            self.assertEqual(self.business_facts(), before)
            self.call(owner, INTELLIGENCE + "/policy", "PUT", {"mode": "human", "scheduled": True})
            with self.storage.transaction() as db:
                db.execute("UPDATE decision_runs SET started_at=0")
        with running(self.directory, RETAILOS_DESKTOP_KEY=self.key) as port:
            operator = self.login(port, "owner")
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                last = self.call(operator, INTELLIGENCE)["latest"]
                if last and last["started_at"] and last["outcome"] == "success":
                    break
                time.sleep(.2)
            else:
                self.fail("Scheduled evaluation did not resume")
            persisted = self.call(operator, path)
            self.assertEqual(persisted["receipt"]["id"], executions[0]["receipt"]["id"])
            self.assertTrue({"approved", "failed", "executing", "executed", "dismissed"}
                            .issubset({item["status"] for item in persisted["history"]}))
            self.assertEqual(self.business_facts(), before)

    def test_autonomy_policy_limits_dry_run_stop_and_staleness(self):
        with running(self.directory, RETAILOS_DESKTOP_KEY=self.key) as port:
            owner, stores = self.fixture(port)
            before = self.business_facts()
            policy = {"mode": "autonomous", "enabled": True, "dry_run": True,
                      "store_ids": stores[:2], "allowed_kinds": ["stockout"], "max_per_day": 1}
            self.call(owner, INTELLIGENCE + "/policy", "PUT", {**policy, "store_ids": []}, 422)
            self.call(owner, INTELLIGENCE + "/policy", "PUT", policy)
            self.assertEqual(self.evaluate(owner)["dry_run"], 1)
            self.assertTrue(all(row["status"] == "recommended" for row in self.records(owner)))
            self.call(owner, INTELLIGENCE + "/policy", "PUT", {**policy, "dry_run": False})
            self.assertEqual(self.evaluate(owner)["created"], 1)
            self.assertEqual(self.evaluate(owner)["created"], 0)
            task = next(row for row in self.records(owner) if row["status"] == "executed")
            receipt = self.call(owner, INTELLIGENCE + "/" + task["id"])["receipt"]
            self.assertEqual(receipt["mode"], "autonomous")
            self.assertIn(task["store_id"], stores[:2])
            self.call(owner, INTELLIGENCE + "/policy", "PUT", {**policy, "dry_run": False, "max_per_day": 5,
                                                               "store_ids": [task["store_id"]]})
            self.assertEqual(self.evaluate(owner)["created"], 0)
            self.call(owner, INTELLIGENCE + "/stop", "POST")
            self.assertTrue(self.call(owner, INTELLIGENCE)["stopped"])
            self.assertEqual(self.evaluate(owner)["created"], 0)
            self.call(owner, INTELLIGENCE + "/policy", "PUT", {**policy, "dry_run": False, "max_per_day": 5})
            with self.storage.transaction() as db:
                db.execute("UPDATE analytical_source SET revision=revision+1")
            self.assertEqual(self.evaluate(owner)["skipped"], 4)
            self.assertEqual(self.business_facts(), before)

    def test_synthetic_evidence_never_creates_task(self):
        with running(self.directory, RETAILOS_DESKTOP_KEY=self.key) as port:
            owner, stores = self.fixture(port, synthetic=True)
            self.call(owner, INTELLIGENCE + "/policy", "PUT", {"mode": "autonomous", "enabled": True,
                      "dry_run": False, "store_ids": stores, "allowed_kinds": ["stockout"]})
            self.assertEqual(self.evaluate(owner)["created"], 0)
            row = next(row for row in self.records(owner) if row["store_id"] == stores[0])
            self.assertTrue(row["evidence"]["synthetic"])
            self.call(owner, INTELLIGENCE + "/policy", "PUT", {"mode": "human"})
            self.call(owner, INTELLIGENCE + "/" + row["id"] + "/approve", "POST", REASON, 409)
