import secrets
import sqlite3
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import duckdb

from backend.decision_automation import DecisionAutomation
from backend.storage import Storage
from test_accounts import Client, PASSWORD
from test_foundation import running


POLICY = dict(cost_threshold_minor=5_000_000, max_quantity=2, expires_hours=24, max_age_hours=48,
              source_reserve=4, enabled=False, interval_seconds=30)


class DecisionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.db = Storage(self.path)
        self.key = secrets.token_hex(32)

    def server(self):
        return running(self.path, RETAILOS_DESKTOP_KEY=self.key)

    def call(self, client, path, method="GET", data=None, status=200):
        actual, body, _ = client.call(path, method, data)
        self.assertEqual(actual, status, body)
        return body

    def owner(self, port, enroll=True):
        client = Client(port, self.key)
        self.call(client, "/auth/enroll" if enroll else "/auth/login", "POST",
                  {"username": "owner", "password": PASSWORD}, 201 if enroll else 200)
        return client

    def train(self, client, settings=None):
        self.call(client, "/data/warehouse/publish", "POST")
        self.call(client, "/predictive/train", "POST", settings or {}, 202)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            report = self.call(client, "/predictive")
            if report["latest"]["state"] == "ready":
                return report
            if report["latest"]["state"] == "failed":
                self.fail(report["latest"])
            time.sleep(.08)
        self.fail("Training did not finish")

    def setup_demo(self, owner):
        self.call(owner, "/predictive/demo", "POST")
        report = self.train(owner)
        self.call(owner, "/decisions/automation", "PUT", POLICY)
        supplier = self.call(owner, "/decisions/suppliers", "POST", {"code": "SIM", "name": "Synthetic Vendor"}, 201)["id"]
        pairs = {item["store"]: item for item in report["series"]}
        return supplier, pairs["ML Demo Hill"], pairs["ML Demo Coast"]

    def proposal(self, client, hill, supplier=None, source=None, expected=200):
        return self.call(client, "/decisions", "POST", {"kind": "transfer" if source else "replenishment",
                         "recommendation_id": hill["advice"]["id"], "supplier_id": supplier,
                         "source_store_id": source, "justification": "Synthetic justified demand"}, expected)

    def balances(self, product):
        with self.db.read() as db:
            return dict(db.execute("SELECT store_id,quantity FROM inventory WHERE product_id=?", (product,)))

    def counts(self):
        with self.db.read() as db:
            return tuple(db.execute("SELECT count(*) FROM " + t).fetchone()[0] for t in
                         ("inventory_movements", "retail_events", "purchase_orders", "execution_receipts"))

    def user(self, owner, role, stores):
        self.call(owner, "/users", "POST", {"username": role, "password": PASSWORD,
                  "role": role, "store_ids": stores}, 201)
        client = Client(owner.port, self.key)
        self.call(client, "/auth/login", "POST", {"username": role, "password": PASSWORD})
        return client

    def concurrent(self, client, path, data):
        def request(_):
            local = Client(client.port, self.key)
            local.cookie = client.cookie
            return local.call(path, "POST", data)[:2]
        with ThreadPoolExecutor(2) as pool:
            return list(pool.map(request, range(2)))

    def test_procurement_transfer_rollback_and_restart(self):
        with self.server() as port:
            owner = self.owner(port)
            supplier, hill, coast = self.setup_demo(owner)
            product, dest, origin = hill["product_id"], hill["store_id"], coast["store_id"]
            before = self.balances(product)
            proposal = self.proposal(owner, hill, supplier)
            self.assertEqual(self.proposal(owner, hill, supplier), {"id": proposal["id"], "created": False})
            d = proposal["id"]
            self.call(owner, f"/decisions/execute/{d}", "POST", {"confirm": True}, 409)
            decisions = self.concurrent(owner, f"/decisions/proposals/{d}/approve", {"reason": "Demand reviewed"})
            self.assertEqual(sorted(status for status, _ in decisions), [200, 409])
            with self.assertRaisesRegex(sqlite3.IntegrityError, "Frozen decision"), self.db.transaction() as conn:
                conn.execute("UPDATE decisions SET quantity=quantity+1 WHERE id=?", (d,))
            approvals_stock = self.balances(product)
            self.assertEqual(before, approvals_stock)
            executions = self.concurrent(owner, f"/decisions/execute/{d}", {"confirm": True})
            self.assertEqual([status for status, _ in executions], [200, 200])
            receipt = executions[0][1]
            self.assertEqual(receipt, executions[1][1])
            self.assertEqual(receipt["result"]["inventory_delta"], 0)
            self.assertEqual(self.balances(product), before)
            po = receipt["result"]["purchase_id"]
            self.assertEqual(receipt["result"]["total_minor"], 13000)
            self.call(owner, f"/decisions/purchases/{po}/receive", "POST",
                      {"confirm": True, "quantity": 3, "reference": "Synthetic delivery"}, 422)
            # Refresh a model without changing the scoped balance. Outstanding supply must be counted.
            self.call(owner, "/stores", "POST", {"code": "OTHER", "name": "Unrelated store"}, 201)
            refreshed = self.train(owner)
            hill = next(pair for pair in refreshed["series"] if pair["store_id"] == dest)
            summary = next(row for row in self.call(owner, "/decisions")["recommendations"] if row["store_id"] == dest)
            self.assertEqual(summary["inbound"], 2)
            receive = {"confirm": True, "quantity": 2, "reference": "Synthetic delivery"}
            before_receipt = self.counts()
            goods = self.call(owner, f"/decisions/purchases/{po}/receive", "POST", receive)
            self.assertEqual(goods, self.call(owner, f"/decisions/purchases/{po}/receive", "POST", receive))
            self.assertEqual(self.counts(), (before_receipt[0]+1, before_receipt[1]+1, *before_receipt[2:]))
            self.call(owner, f"/decisions/purchases/{po}/cancel", "POST", {"confirm": True, "reason": "Too late"}, 409)
            self.assertEqual(self.balances(product)[dest], before[dest] + 2)
            self.proposal(owner, hill, source=origin, expected=409)
            refreshed = self.train(owner)
            hill = next(pair for pair in refreshed["series"] if pair["store_id"] == dest)
            manager = self.user(owner, "manager", [dest])
            self.proposal(manager, hill, source=origin, expected=403)
            transfer = self.proposal(owner, hill, source=origin)["id"]
            self.call(owner, f"/decisions/proposals/{transfer}/approve", "POST", {"reason": "Stock reserve checked"})
            initial_counts, initial_balances = self.counts(), self.balances(product)
            with self.db.transaction() as conn:
                conn.execute("""CREATE TRIGGER test_transfer_failure BEFORE INSERT ON retail_events
                                WHEN NEW.store_id=(SELECT store_id FROM decisions WHERE kind='transfer' AND status='approved')
                                BEGIN SELECT RAISE(ABORT,'simulated ledger failure'); END""")
            self.call(owner, f"/decisions/execute/{transfer}", "POST", {"confirm": True}, 409)
            self.assertEqual((self.counts(), self.balances(product)), (initial_counts, initial_balances))
            self.assertEqual(self.call(owner, f"/decisions/proposals/{transfer}")["status"], "failed")
            with self.db.transaction() as conn:
                conn.execute("DROP TRIGGER test_transfer_failure")
            moved = self.call(owner, f"/decisions/execute/{transfer}", "POST", {"confirm": True})
            movement = moved["result"]["movements"]
            self.assertEqual([row["delta"] for row in movement], [-2, 2])
            self.assertEqual(sum(self.balances(product).values()), sum(initial_balances.values()))
            self.assertEqual(self.balances(product)[origin], initial_balances[origin] - 2)
            self.assertEqual(self.balances(product)[dest], initial_balances[dest] + 2)
            self.assertEqual(self.call(owner, "/data/warehouse/publish", "POST")["pending"], False)
            with self.db.read() as db:
                retained = {table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                            for table in ("orders", "inventory_movements", "users", "purchase_orders",
                                          "decisions", "decision_history", "execution_receipts", "audit_events")}
            status, archive, _ = owner.raw("/workspace/backup")
            self.assertEqual(status, 200)
            self.call(owner, "/stores", "POST", {"code": "POST-BACKUP", "name": "After backup"}, 201)
            status, _, _ = owner.raw("/workspace/restore", "POST", archive, headers={
                "Content-Type": "application/zip", "X-RetailOS-Restore": "RESTORE",
            })
            self.assertEqual(status, 202)
            old_cookie = owner.cookie
        with self.server() as port:
            revoked = Client(port, self.key)
            revoked.cookie = old_cookie
            self.assertEqual(revoked.call("/users")[0], 401)
            with self.db.read() as db:
                self.assertIsNone(db.execute("SELECT 1 FROM stores WHERE code='POST-BACKUP'").fetchone())
                for table, count in retained.items():
                    delta = int(table == "audit_events")
                    self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], count + delta, table)
            self.assertEqual(len(list(self.path.glob("pre-restore-*.zip"))), 1)
            owner = self.owner(port, enroll=False)
            details = self.call(owner, f"/decisions/proposals/{transfer}")
            self.assertEqual(details["receipt"]["id"], moved["id"])
            self.assertEqual([attempt["outcome"] for attempt in details["attempts"]], ["failed", "executed"])
            self.assertEqual(self.call(owner, f"/decisions/purchases/{po}")["status"], "received")
        with closing(duckdb.connect(str(self.db.analytics_path), read_only=True)) as target:
            self.assertEqual(dict(target.execute("SELECT store_id,quantity FROM fact_inventory WHERE product_id=?",
                                                 (product,)).fetchall()), self.balances(product))

    def test_permissions_and_material_revalidation(self):
        with self.server() as port:
            owner = self.owner(port)
            supplier, hill, coast = self.setup_demo(owner)
            dest, origin = hill["store_id"], coast["store_id"]
            manager = self.user(owner, "manager", [dest])
            analyst = self.user(owner, "analyst", [dest])
            staff = self.user(owner, "staff", [dest])
            self.call(staff, "/decisions", status=403)
            self.proposal(analyst, hill, supplier, expected=403)
            self.proposal(manager, hill, source=origin, expected=403)
            d = self.proposal(manager, hill, supplier)["id"]
            self.call(analyst, f"/decisions/proposals/{d}/approve", "POST", {"reason": "Not authorized"}, 403)
            # Unrelated writes do not invalidate a reviewed recommendation.
            self.call(owner, "/stores", "POST", {"code": "UNRELATED", "name": "Unrelated store"}, 201)
            self.call(manager, f"/decisions/proposals/{d}/approve", "POST", {"reason": "Within store scope"})
            self.call(manager, f"/decisions/proposals/{d}/reject", "POST", {"reason": "Already approved"}, 409)
            self.call(analyst, f"/decisions/execute/{d}", "POST", {"confirm": True}, 403)
            with self.db.transaction() as conn:
                conn.execute("UPDATE products SET cost_minor=cost_minor+1 WHERE id=?", (hill["product_id"],))
            self.call(manager, f"/decisions/execute/{d}", "POST", {"confirm": True}, 409)
            self.assertEqual(self.call(manager, f"/decisions/proposals/{d}")["status"], "superseded")
            self.proposal(manager, hill, supplier, expected=409)
            self.assertEqual(self.counts()[2:], (0, 0))
            new = self.train(owner)
            hill = next(item for item in new["series"] if item["store_id"] == dest)
            proposal = self.proposal(owner, hill, supplier)["id"]
            self.call(owner, f"/decisions/proposals/{proposal}/reject", "POST", {"reason": "Synthetic rejection"})
            self.call(owner, f"/decisions/proposals/{proposal}/approve", "POST", {"reason": "Too late"}, 409)
            self.call(owner, "/decisions/automation", "PUT", {**POLICY, "source_reserve": 9999})
            self.proposal(owner, hill, source=origin, expected=409)
            proposal = self.proposal(owner, hill, supplier)["id"]
            self.call(owner, f"/decisions/suppliers/{supplier}", "PUT",
                      {"code": "SIM", "name": "Synthetic Vendor", "active": False})
            self.call(owner, f"/decisions/proposals/{proposal}/approve", "POST", {"reason": "Vendor inactive"}, 409)
            self.call(owner, f"/decisions/suppliers/{supplier}", "PUT",
                      {"code": "SIM", "name": "Synthetic Vendor", "active": True})
            proposal = self.proposal(owner, hill, supplier)["id"]
            self.call(owner, f"/decisions/proposals/{proposal}/approve", "POST", {"reason": "Vendor available"})
            receipt = self.call(owner, f"/decisions/execute/{proposal}", "POST", {"confirm": True})
            purchase = receipt["result"]["purchase_id"]
            before = self.balances(hill["product_id"])
            self.call(owner, f"/decisions/purchases/{purchase}/cancel", "POST",
                      {"confirm": True, "reason": "Synthetic order cancelled"})
            self.call(owner, f"/decisions/purchases/{purchase}/receive", "POST",
                      {"confirm": True, "quantity": 2, "reference": "Cancelled order"}, 409)
            self.assertEqual(before, self.balances(hill["product_id"]))

    def test_automation_overlap_restart_and_notification_scope(self):
        with self.server() as port:
            owner = self.owner(port)
            _, hill, coast = self.setup_demo(owner)
            analyst = self.user(owner, "analyst", [hill["store_id"]])
            self.call(analyst, "/decisions/automation/evaluate", "POST", status=403)
            self.assertFalse(self.call(owner, "/decisions/automation")["policy"]["enabled"])
            before = self.counts()
            first = self.call(owner, "/decisions/automation/evaluate", "POST")
            self.assertGreater(first["proposals"], 0)
            self.assertGreater(first["alerts"], 0)
            second = self.call(owner, "/decisions/automation/evaluate", "POST")
            self.assertEqual((second["proposals"], second["alerts"]), (0, 0))
            self.assertEqual(self.counts(), before)
            alerts = self.call(analyst, "/decisions/notifications")
            self.assertTrue(all(alert["store_id"] == hill["store_id"] for alert in alerts))
            outside = next(alert for alert in self.call(owner, "/decisions/notifications") if alert["store_id"] == coast["store_id"])
            self.call(analyst, f"/decisions/notifications/{outside['id']}/read", "POST", status=403)
            self.call(analyst, f"/decisions/notifications/{alerts[0]['id']}/read", "POST")
            self.assertTrue(next(item["read"] for item in self.call(analyst, "/decisions/notifications")
                                 if item["id"] == alerts[0]["id"]))
            self.call(owner, "/decisions/automation", "PUT", {**POLICY, "enabled": True})
        with self.db.transaction() as conn:
            actor = conn.execute("SELECT enabled_by FROM decision_policy").fetchone()[0]
            conn.execute("UPDATE decision_runs SET started_at=0")
            conn.execute("INSERT INTO decision_runs(id,actor_id,started_at,outcome) VALUES ('interrupted',?,0,'running')", (actor,))
        with self.server() as port:
            owner = self.owner(port, enroll=False)
            self.assertTrue(self.call(owner, "/decisions/automation")["policy"]["enabled"])
            until = time.monotonic() + 10
            while time.monotonic() < until:
                latest = self.call(owner, "/decisions/automation")["latest"]
                if latest["id"] != "interrupted" and latest["outcome"] == "success":
                    break
                time.sleep(.25)
            else:
                self.fail("Enabled automation did not resume")
            with self.db.read() as conn:
                self.assertEqual(conn.execute("SELECT outcome FROM decision_runs WHERE id='interrupted'").fetchone(), ("failed",))
            self.assertEqual(self.counts(), before)
        worker = DecisionAutomation(self.db)
        with worker.guard:
            self.assertIsNone(worker.evaluate())
