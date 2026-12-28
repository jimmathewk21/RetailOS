import hashlib
import http.client
import json
import os
import secrets
import ssl
import tempfile
import time
import unittest
from contextlib import ExitStack, closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import test_network
from backend.device_vault import Vault
from backend.network_api import PREFIX
from backend.storage import Storage
from backend.sync_contract import payload_digest, stable_id
from test_accounts import Client, PASSWORD
from test_foundation import running


@unittest.skipUnless(os.name == "nt", "Store device qualification requires Windows DPAPI")
class SynchronizationTests(unittest.TestCase):
    call = test_network.NetworkTests.call
    owner = test_network.NetworkTests.owner

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.key = secrets.token_hex(32)
        cert, pem = test_network.certificate(self.root, "network")
        self.port = test_network.available_port()
        self.master_settings = {
            "RETAILOS_MODE": "master", "RETAILOS_NETWORK_BIND": "127.0.0.1",
            "RETAILOS_NETWORK_PORT": str(self.port), "RETAILOS_NETWORK_CERT": str(cert),
            "RETAILOS_NETWORK_KEY": str(pem), "RETAILOS_ORGANIZATION_NAME": "Fictional Retail",
        }
        self.store_settings = {
            "RETAILOS_MODE": "store", "RETAILOS_MASTER_URL": f"https://127.0.0.1:{self.port}",
            "RETAILOS_MASTER_CA": str(cert),
            "RETAILOS_MASTER_CA_SHA256": hashlib.sha256(cert.read_bytes()).hexdigest(),
        }
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.load_verify_locations(cafile=str(cert))

    def runtime(self, name, settings):
        return running(self.root / name, RETAILOS_DESKTOP_KEY=self.key, **settings)

    def login(self, port, name):
        client = Client(port, self.key)
        self.call(client, "/auth/login", "POST", {"username": name, "password": PASSWORD})
        return client

    def remote(self, path, method="GET", body=None, token=None, *, discard=False):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with closing(http.client.HTTPSConnection("127.0.0.1", self.port, context=self.context, timeout=5)) as conn:
            conn.request(method, path, json.dumps(body) if body is not None else None, headers)
            response = conn.getresponse()
            if not discard:
                return response.status, json.load(response)

    def deliver(self, token, *events, discard=False):
        return self.remote(PREFIX + "/events", "POST", {"events": events, "pending": len(events)}, token, discard=discard)

    def await_value(self, operation, predicate):
        until = time.monotonic() + 15
        while True:
            value = operation()
            if predicate(value):
                return value
            if time.monotonic() >= until:
                self.fail(f"Timed out waiting for synchronization: {value}")
            time.sleep(0.15)

    def synced(self, owner, *, revision, acknowledged):
        return self.await_value(lambda: self.call(owner, "/network")["sync"], lambda status: (
            status["catalog_revision"] == revision and status["pending"] == 0
            and status["acknowledged"] == acknowledged and not status["error"]))

    def balances(self, owner, store):
        return {item["product_id"]: item["quantity"] for item in self.call(owner, f"/stores/{store}/inventory")}

    def facts(self):
        with Storage(self.root / "Master").read() as db:
            return {
                "orders": db.execute("SELECT count(*),sum(total_minor) FROM orders").fetchone(),
                "payments": db.execute("""SELECT method,amount_minor,tendered_minor,change_minor
                                          FROM order_payments ORDER BY method""").fetchall(),
                "stock": dict(db.execute("SELECT product_id,quantity FROM inventory").fetchall()),
                "inbox": db.execute("SELECT count(*) FROM sync_inbox").fetchone()[0],
                "reversals": db.execute("SELECT count(*) FROM order_reversals").fetchone()[0],
                "openings": db.execute("SELECT count(*) FROM inventory_movements WHERE kind='opening'").fetchone()[0],
            }

    def sale(self, client, shop, items, payment, *, expected=201):
        return self.call(client, f"/stores/{shop}/pos/checkout", "POST", {
            "request_id": uuid4().hex, "items": [
                {"product_id": product, "quantity": quantity, "expected_price_minor": price}
                for product, quantity, price in items
            ], "payment": payment,
        }, expected)

    def report(self, master, store=None):
        self.call(master, "/data/warehouse/publish", "POST")
        return self.call(master, "/analytics" + ("?store=" + store if store else ""))["report"]["summary"]

    def test_master_predictive_uses_accepted_history(self):
        with self.runtime("Master", self.master_settings) as port:
            master = self.owner(port)
            shop, foreign = [self.call(master, "/stores", "POST", {"name": code, "code": code}, 201)["id"]
                             for code in ("FORECAST", "OTHER")]
            product = self.call(master, "/products", "POST", {"sku": "FORECAST", "name": "Fixture tea",
                                "category": "Tea", "price_minor": 1000, "cost_minor": 600}, 201)["id"]
            self.call(master, f"/network/stores/{shop}/catalog", "PUT", {
                "items": [{"product_id": product, "opening": 500, "threshold": 5}],
            })
            code = self.call(master, f"/network/stores/{shop}/enrollments", "POST", expected=201)["code"]
            token = secrets.token_urlsafe(32)
            status, scope = self.remote(PREFIX + "/enroll", "POST", {
                "enrollment_code": code, "device_key": token, "runtime_id": uuid4().hex,
            })
            self.assertEqual(status, 201)
            start = datetime.now(timezone.utc).date() - timedelta(days=145)

            def envelope(seq, kind, day, payload, identifier=None):
                return {"protocol_version": 1, "schema_version": 1, "store_id": shop,
                        "device_id": scope["device_id"], "organization_id": scope["organization_id"],
                        "event_type": kind, "catalog_revision": 1, "device_sequence": seq,
                        "event_id": identifier or uuid4().hex, "transaction_id": identifier or uuid4().hex,
                        "occurred_at": day.isoformat() + " 12:00:00", "payload": payload,
                        "payload_sha256": payload_digest(payload)}

            events = [envelope(1, "catalog.applied", start, {}, stable_id("catalog", shop, 1))]
            for day in range(1, 145):
                quantity = 1 + day % 3
                events.append(envelope(day + 1, "order.posted", start + timedelta(days=day), {
                    "items": [{"product_id": product, "quantity": quantity, "price_minor": 1000, "cost_minor": 600}],
                    "payment": {"method": "cash", "tendered_minor": quantity * 1000},
                    "total_minor": quantity * 1000,
                }))
            for offset in range(0, len(events), 8):
                status, report = self.deliver(token, *events[offset:offset + 8])
                self.assertEqual(status, 200)
                self.assertIsNone(report["blocked"])
            facts = self.facts()
            self.call(master, "/data/warehouse/publish", "POST")
            self.call(master, "/predictive/train", "POST", {}, 202)
            report = self.await_value(lambda: self.call(master, "/predictive"),
                                      lambda row: row["latest"]["state"] != "running")
            self.assertEqual(report["latest"]["state"], "ready")
            series = report["series"][0]
            self.assertEqual((series["store_id"], series["usable_days"], series["synthetic"]), (shop, 144, False))
            self.assertEqual([len(series["forecasts"][str(days)]["daily"]) for days in (7, 14, 30)], [7, 14, 30])
            self.assertEqual(facts, self.facts())
            self.call(master, "/users", "POST", {"username": "ml-reader", "password": PASSWORD,
                                                 "role": "analyst", "store_ids": [foreign]}, 201)
            reader = self.login(port, "ml-reader")
            self.assertEqual(self.call(reader, "/predictive")["series"], [])
            self.call(reader, "/predictive?store=" + shop, expected=403)
            self.call(reader, "/predictive/train", "POST", {}, expected=403)
            self.assertEqual(self.remote("/api/predictive", token=token)[0], 404)
            decision_path = "/decisions/intelligence"
            self.call(master, decision_path + "/policy", "PUT", {"mode": "advisory"})
            self.assertEqual(self.remote(PREFIX + "/events", "POST", {"events": [], "pending": 2}, token)[0], 200)
            skipped = self.call(master, decision_path + "/evaluate", "POST")["intelligence"]
            self.assertEqual((skipped["skipped"], skipped["recommended"]), (1, 0))
            self.assertEqual(self.deliver(token)[0], 200)
            generated = self.call(master, decision_path + "/evaluate", "POST")["intelligence"]
            self.assertGreater(generated["recommended"], 0)
            self.assertEqual(self.call(reader, decision_path)["decisions"], [])
            self.assertEqual(self.remote("/api" + decision_path, token=token)[0], 404)
            self.assertEqual(facts, self.facts())

    def test_bootstrap_offline_delivery_restart_and_reconciliation(self):
        master_process, a_process, b_process = ExitStack(), ExitStack(), ExitStack()
        with master_process, a_process, b_process:
            master = self.owner(master_process.enter_context(self.runtime("Master", self.master_settings)), "network-owner")
            a_port = a_process.enter_context(self.runtime("Store-A", self.store_settings))
            b_port = b_process.enter_context(self.runtime("Store-B", self.store_settings))
            a, b = Client(a_port, self.key), Client(b_port, self.key)
            shop_a, shop_b = [self.call(master, "/stores", "POST", {"name": "Fictional " + code, "code": code}, 201)["id"]
                              for code in ("A", "B")]
            products = [{"sku": sku, "name": sku, "category": "Fictional goods", "price_minor": price, "cost_minor": cost}
                        for sku, price, cost in (("TEA-A", 1000, 625), ("SOAP-A", 450, 100), ("RICE-B", 700, 200))]
            tea, soap, rice = [self.call(master, "/products", "POST", row, 201)["id"] for row in products]

            def publish(shop, assignments):
                return self.call(master, f"/network/stores/{shop}/catalog", "PUT", {
                    "items": [{"product_id": product, "opening": amount, "threshold": 2} for product, amount in assignments],
                })

            self.assertEqual(publish(shop_a, [(tea, 5), (soap, 3)])["revision"], 1)
            self.assertEqual(publish(shop_b, [(rice, 8)])["revision"], 1)
            boot_started = time.perf_counter()
            for shop, client, username in ((shop_a, a, "owner-a"), (shop_b, b, "owner-b")):
                code = self.call(master, f"/network/stores/{shop}/enrollments", "POST", expected=201)["code"]
                self.call(client, "/auth/enroll", "POST", {"username": username, "password": PASSWORD,
                          "enrollment_code": code, "trust_confirmed": True}, 201)
                self.call(client, "/network/sync", "POST")
                self.synced(client, revision=1, acknowledged=1)
                self.call(client, "/network/sync", "POST")
                self.synced(client, revision=1, acknowledged=1)
            boot_ms = (time.perf_counter() - boot_started) * 1000
            self.assertEqual(self.balances(a, shop_a), {tea: 5, soap: 3})
            self.assertEqual(self.balances(b, shop_b), {rice: 8})
            self.assertEqual(self.facts()["openings"], 3)
            overview = self.call(master, "/network")
            self.assertEqual(overview["counts"], {"stores": 2, "enrolled": 2, "revoked": 0, "blocked": 0})
            self.assertEqual({row["id"]: row["applied_revision"] for row in overview["stores"]}, {shop_a: 1, shop_b: 1})
            self.call(a, "/stores/" + shop_b + "/inventory", expected=403)
            self.call(a, "/products", "POST", products[0], 403)
            self.call(master, "/stores/" + shop_a + "/inventory/movements", "POST", {}, 404)
            self.call(a, "/synthetic", expected=404)
            self.call(a, "/decisions/intelligence", expected=404)
            self.call(a, "/whatsapp", expected=404)
            self.assertEqual(self.call(master, "/whatsapp")["policy"]["provider"], "simulate")
            self.assertEqual(self.remote("/api/whatsapp")[0], 404)
            self.call(a, "/workspace/backup", expected=404)
            self.assertEqual(self.remote("/api/products")[0], 404)
            self.call(a, "/users", "POST", {"username": "analyst-a", "password": PASSWORD, "role": "analyst",
                                           "store_ids": [shop_a]}, 201)
            analyst = self.login(a_port, "analyst-a")
            cash = {"method": "cash", "tendered_minor": 3000}
            self.sale(analyst, shop_a, [(tea, 1, 1000)], cash, expected=403)
            self.call(analyst, "/network/sync", "POST", expected=403)
            store_status = self.call(analyst, "/network")
            self.assertEqual(store_status["assignment"]["store_id"], shop_a)
            self.assertNotIn("trust_sha256", store_status)
            token_a = Vault(self.root / "Store-A").load()["token"]
            self.assertEqual(self.remote(PREFIX + "/catalog/0")[0], 401)
            self.assertEqual(self.remote(PREFIX + "/catalog/0", token=token_a)[1]["catalog"]["store_id"], shop_a)
            master_process.close()

            def outbox():
                with Storage(self.root / "Store-A").read() as db:
                    return [json.loads(row[0]) for row in db.execute(
                        "SELECT envelope FROM sync_outbox WHERE acknowledged_at IS NULL ORDER BY sequence")]

            local = Storage(self.root / "Store-A")
            with local.transaction() as db:
                db.execute("""CREATE TRIGGER fixture_outbox_failure BEFORE INSERT ON sync_outbox
                              BEGIN SELECT raise(ABORT,'fixture write failed'); END""")
            self.sale(a, shop_a, [(tea, 1, 1000)], cash, expected=500)
            self.assertEqual(outbox(), [])
            self.assertEqual(self.balances(a, shop_a), {tea: 5, soap: 3})
            self.assertEqual(self.call(a, f"/stores/{shop_a}/orders"), [])
            with local.transaction() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM order_payments").fetchone(), (0,))
                db.execute("DROP TRIGGER fixture_outbox_failure")

            sale_a = self.sale(a, shop_a, [(tea, 2, 1000), (soap, 1, 450)], cash)
            self.assertEqual((sale_a["payment"]["amount_minor"], sale_a["payment"]["change_minor"]), (2450, 550))
            self.assertEqual(self.call(a, f"/stores/{shop_a}/pos/receipts/{sale_a['id']}"), sale_a)
            sale_b = self.sale(b, shop_b, [(rice, 1, 700)], {"method": "upi", "externally_confirmed": True})
            self.assertEqual(sale_b["payment"]["amount_minor"], 700)
            for kind, quantity in (("receipt", 3), ("adjustment", -1)):
                path = f"/stores/{shop_a}/inventory/movements"
                payload = {"product_id": tea, "request_id": uuid4().hex, "kind": kind, "quantity": quantity,
                           "reason": "Fictional stock count", "reference": "SYNC-" + kind}
                change = self.call(a, path, "POST", payload, 201)
                self.assertEqual(self.call(a, path, "POST", payload, 201), change)
            self.assertEqual(self.balances(a, shop_a), {tea: 5, soap: 2})
            self.assertEqual(self.balances(b, shop_b), {rice: 7})
            self.assertEqual(self.call(b, "/network")["sync"]["pending"], 1)

            a_process.close()
            a = self.login(a_process.enter_context(self.runtime("Store-A", self.store_settings)), "owner-a")
            self.assertEqual(self.call(a, "/network/sync", "POST")["sync"]["pending"], 3)
            self.assertTrue(self.call(a, "/auth/state")["store_ready"])
            self.assertEqual(self.balances(a, shop_a), {tea: 5, soap: 2})
            a_process.close()
            queued = outbox()
            self.assertEqual([item["device_sequence"] for item in queued], [2, 3, 4])

            reopened = master_process.enter_context(self.runtime("Master", self.master_settings))
            master = self.login(reopened, "network-owner")
            self.call(master, "/users", "POST", {"username": "master-analyst", "password": PASSWORD, "role": "analyst",
                                                "store_ids": [shop_b]}, 201)
            scoped = self.login(reopened, "master-analyst")
            self.call(scoped, "/network", expected=403)
            self.call(scoped, f"/network/stores/{shop_b}/summary", expected=403)
            self.call(scoped, "/products", expected=403)
            self.call(scoped, "/analytics?store=" + shop_a, expected=403)
            with Storage(self.root / "Master").transaction() as db:
                db.execute("UPDATE network_devices SET last_contact=? WHERE store_id=?", (int(time.time()) - 121, shop_a))
            summary_a = next(row for row in self.call(master, "/network")["stores"] if row["id"] == shop_a)
            self.assertEqual(summary_a["contact_state"], "stale")
            self.call(master, "/products/" + tea, "PUT", {**products[0], "price_minor": 1400, "cost_minor": 900})
            self.assertEqual(publish(shop_a, [(tea, 0), (soap, 0)])["revision"], 2)
            one, two, three = queued
            for attack in ({**one, "store_id": shop_b}, {**one, "organization_id": uuid4().hex}):
                self.assertEqual(self.deliver(token_a, attack)[0], 403)
            self.assertEqual(self.deliver(token_a, {**one, "protocol_version": 9})[1]["blocked"]["code"], "unsupported")
            self.assertEqual(self.deliver(token_a, two)[1]["blocked"]["code"], "gap")
            blocked = next(row for row in self.call(master, "/network")["stores"] if row["id"] == shop_a)
            self.assertEqual((blocked["blocked_reason"], blocked["blocked_event"]), ("gap", two["event_id"]))
            self.assertEqual(self.deliver(token_a, {**one, "payload": {}})[1]["blocked"]["code"], "invalid")
            wrong_price = {**one["payload"], "total_minor": 1}
            invalid = {**one, "payload": wrong_price, "payload_sha256": payload_digest(wrong_price)}
            self.assertEqual(self.deliver(token_a, invalid)[1]["blocked"]["code"], "invalid")
            bad_second = {**two, "payload": {}}
            interrupted = self.deliver(token_a, one, bad_second)[1]
            self.assertEqual(interrupted["blocked"]["expected_sequence"], 3)
            self.assertEqual(len(interrupted["acknowledgments"]), 1)
            self.assertEqual(self.deliver(token_a, invalid)[1]["blocked"]["code"], "conflict")

            resumed = time.perf_counter()
            self.deliver(token_a, two, discard=True)
            self.await_value(lambda: self.facts()["stock"], lambda stock: stock.get(tea) == 6)
            a = self.login(a_process.enter_context(self.runtime("Store-A", self.store_settings)), "owner-a")
            self.synced(a, revision=2, acknowledged=5)
            self.call(b, "/network/sync", "POST")
            self.synced(b, revision=1, acknowledged=2)
            resumed_ms = (time.perf_counter() - resumed) * 1000
            self.assertEqual(self.deliver(token_a, one, two, three)[0], 200)
            self.assertEqual(self.facts(), {"orders": (2, 3150), "payments": [("cash", 2450, 3000, 550), ("upi", 700, None, None)],
                                           "stock": {tea: 5, soap: 2, rice: 7}, "inbox": 7, "reversals": 0, "openings": 3})
            for store, expected in ((None, (3150, 1600)), (shop_a, (2450, 1100)), (shop_b, (700, 500))):
                summary = self.report(master, store)
                self.assertEqual((summary["revenue_minor"], summary["profit_minor"]), expected)
            day = sale_a["posted_at"][:10]
            dated = "/analytics?start=" + day + "&end=" + day
            published = self.call(master, dated)
            report = published["report"]
            self.assertFalse(published["freshness"]["pending"])
            self.assertEqual(len(report["daily"]), 1)
            self.assertEqual(set(item["id"] for item in report["stores"]), {shop_a, shop_b})
            self.assertEqual(set(item["id"] for item in report["products_revenue"]), {tea, soap, rice})
            self.assertEqual(report["inventory"]["units"], 14)
            self.assertEqual(report["inventory"]["covered_days"], 1)
            self.assertAlmostEqual(report["inventory"]["turnover"], 1550 / 4725, places=6)
            self.assertEqual(report["seasonal_categories"][0]["units"], 4)
            self.assertEqual((report["basket_orders"], report["pairs"][0]["frequency"]), (2, 1))
            self.assertTrue(all(report[key] is None for key in ("delivery", "acquisition", "customer_value")))
            limited = self.call(scoped, dated)
            self.assertEqual(limited["report"]["summary"]["revenue_minor"], 700)
            self.assertEqual([item["id"] for item in limited["options"]["products"]], [rice])
            self.call(scoped, dated + "&product=" + tea, expected=422)
            drill = self.call(master, f"/network/stores/{shop_a}/summary")
            self.assertEqual({row["product_id"]: row["quantity"] for row in drill["inventory"]}, {tea: 5, soap: 2})
            self.assertEqual(drill["payments"], [{"method": "cash", "posted_count": 1, "posted_minor": 2450, "net_minor": 2450}])
            self.call(master, "/products/" + tea, "PUT", {**products[0], "price_minor": 1400, "cost_minor": 900, "active": False})
            self.assertTrue(self.call(master, "/network")["warehouse"]["pending"])
            self.call(master, "/data/warehouse/publish", "POST")
            self.assertEqual(self.call(master, dated)["report"]["inventory"]["units"], 14)

            details = self.call(a, f"/stores/{shop_a}/orders/{sale_a['id']}")
            historical = next(item for item in details["items"] if item["product_id"] == tea)
            self.assertEqual((historical["price_minor"], historical["cost_minor"]), (1000, 625))
            reversal = f"/stores/{shop_a}/orders/{sale_a['id']}/reverse"
            result = self.call(a, reversal, "POST", {"reason": "Fictional return"})
            self.assertEqual(self.call(a, reversal, "POST", {"reason": "Fictional return"}), result)
            self.call(a, "/network/sync", "POST")
            self.synced(a, revision=2, acknowledged=6)
            self.assertEqual(self.balances(a, shop_a), {tea: 7, soap: 3})
            self.assertEqual(self.facts()["stock"], {tea: 7, soap: 3, rice: 7})
            self.assertEqual(self.facts()["reversals"], 1)
            summary = self.report(master)
            self.assertEqual((summary["revenue_minor"], summary["profit_minor"]), (700, 500))

            assignment = self.call(b, "/network")["assignment"]
            self.call(master, "/network/devices/" + assignment["device_id"], "DELETE", expected=204)
            token_b = Vault(self.root / "Store-B").load()["token"]
            self.assertEqual(self.deliver(token_b)[0], 401)
            self.sale(b, shop_b, [(rice, 1, 700)], {"method": "card", "externally_confirmed": True})
            self.call(b, "/network/sync", "POST")
            denied = self.await_value(lambda: self.call(b, "/network")["sync"], lambda item: bool(item["error"]))
            self.assertEqual((denied["pending"], denied["error"]), (1, "Master rejected device access"))
            overview = self.call(master, "/network")
            self.assertEqual(overview["counts"]["revoked"], 1)
            self.assertEqual(next(row for row in overview["stores"] if row["id"] == shop_b)["contact_state"], "revoked")
            self.assertEqual(self.facts()["orders"], (2, 3150))
            print(f"Two Store catalog bootstrap and ACK {boot_ms:.1f} ms; restart/replay and both Store ACKs {resumed_ms:.1f} ms")
