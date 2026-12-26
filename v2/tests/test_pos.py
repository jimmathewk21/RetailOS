import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from backend import recovery, storage
from backend.auth import add_user, hash_password
from backend.storage import MIGRATIONS, Storage
from test_accounts import Client, PASSWORD
from test_foundation import running
from test_recovery import RESTORE
from test_retail import PRODUCT


class PosTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.key = secrets.token_hex(32)

    def server(self):
        return running(self.base, RETAILOS_DESKTOP_KEY=self.key)

    def call(self, client, path, method="GET", data=None, expected=200):
        status, result, _ = client.call(path, method, data)
        self.assertEqual(status, expected, result)
        return result

    def fixture(self, port, amount=5):
        owner = Client(port, self.key)
        self.call(owner, "/auth/enroll", "POST", {"username": "pos-owner", "password": PASSWORD}, 201)
        store = self.call(owner, "/stores", "POST", {"name": "Synthetic Market", "code": "POS"}, 201)["id"]
        path = f"/stores/{store}"
        first = self.call(owner, "/products", "POST", PRODUCT, 201)["id"]
        second = self.call(owner, "/products", "POST", {**PRODUCT, "sku": "SOAP", "name": "Synthetic soap",
                           "category": "Care", "price_minor": 451, "cost_minor": 200}, 201)["id"]
        for product in (first, second):
            self.call(owner, path + "/inventory/movements", "POST",
                      dict(product_id=product, request_id=uuid4().hex, kind="opening", quantity=amount,
                           reason="Synthetic opening", reference="OPEN"), 201)
        return owner, path, first, second

    def checkout(self, first, second, *, quantity=2):
        return {"request_id": uuid4().hex, "items": [
            {"product_id": first, "quantity": quantity, "expected_price_minor": PRODUCT["price_minor"]},
            {"product_id": second, "quantity": 1, "expected_price_minor": 451}],
            "payment": {"method": "cash", "tendered_minor": 15000}}

    def test_cash_quote_receipt_idempotency_history_and_reversal(self):
        with self.server() as port:
            owner, path, first, second = self.fixture(port)
            pos = path + "/pos"
            payload = self.checkout(first, second)
            results = self.call(owner, pos + "/products?category=Care&q=soap")
            self.assertEqual((results["total"], results["items"][0]["available"]), (1, 5))
            self.assertEqual(self.call(owner, pos + "/products?q=tea-1&exact=true")["items"][0]["id"], first)
            self.assertEqual(self.call(owner, pos + "/products?q=tea&exact=true")["total"], 0)
            quote_items = [{k: v for k, v in row.items() if k != "expected_price_minor"} for row in payload["items"]]
            expected = self.call(owner, pos + "/quote", "POST", {"items": quote_items})
            self.assertEqual(expected["total_minor"], 4449)
            balance = lambda: {r["product_id"]: r["quantity"] for r in self.call(owner, path + "/inventory")}
            self.assertEqual(balance(), {first: 5, second: 5})
            result = self.call(owner, pos + "/checkout", "POST", payload, 201)
            self.assertEqual(result["payment"], dict(method="cash", amount_minor=4449, tendered_minor=15000,
                                                     change_minor=10551, reference=None))
            self.assertEqual(sorted(result["items"], key=lambda line: line["product_id"]), expected["items"])
            self.assertEqual(balance(), {first: 3, second: 4})
            self.assertEqual(self.call(owner, pos + "/checkout", "POST", {**payload, "items": payload["items"][::-1]}, 201), result)
            self.call(owner, path + "/orders", "POST", {"request_id": payload["request_id"], "items": quote_items}, 409)
            self.call(owner, pos + "/checkout", "POST", {**payload, "payment": {"method": "cash", "tendered_minor": 16000}}, 409)
            self.call(owner, "/products/" + first, "PUT", {**PRODUCT, "price_minor": 9000, "cost_minor": 8000})
            self.call(owner, path, "PUT", {"name": "Renamed market", "code": "RENAMED"})
            receipt = pos + "/receipts/" + result["id"]
            self.assertEqual(self.call(owner, receipt), result)
            self.assertEqual(self.call(owner, pos + "/checkout", "POST", payload, 201), result)
            order = path + "/orders/" + result["id"]
            details = self.call(owner, order)
            self.assertEqual(next(line["cost_minor"] for line in details["items"] if line["product_id"] == first), 1351)
            day = result["posted_at"][:10]
            filtered = self.call(owner, path + "/orders?payment=cash&start=" + day + "&end=" + day + "&q=" + result["id"])
            self.assertEqual([row["id"] for row in filtered], [result["id"]])
            self.assertEqual(self.call(owner, path + "/orders?payment=upi"), [])
            self.call(owner, "/data/warehouse/publish", "POST")
            sales = self.call(owner, "/analytics")["report"]["summary"]
            self.assertEqual((sales["revenue_minor"], sales["profit_minor"]), (4449, 1547))
            reverse = order + "/reverse"
            first_reverse = self.call(owner, reverse, "POST", {"reason": "Synthetic return"})
            self.assertEqual(self.call(owner, reverse, "POST", {"reason": "Synthetic return"}), first_reverse)
            self.call(owner, reverse, "POST", {"reason": "Competing return"}, 409)
            self.assertEqual(balance(), {first: 5, second: 5})
            self.assertEqual(self.call(owner, receipt)["payment"], result["payment"])
            self.assertTrue(self.call(owner, receipt)["reversal_id"])
            self.call(owner, "/data/warehouse/publish", "POST")
            sales = self.call(owner, "/analytics")["report"]["summary"]
            self.assertEqual((sales["revenue_minor"], sales["profit_minor"]), (0, 0))
            with Storage(self.base).read() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM order_payments").fetchone(), (1,))
                self.assertEqual(db.execute("SELECT count(*) FROM audit_events WHERE action='order.payment_recorded'").fetchone(), (1,))
                self.assertEqual(db.execute("SELECT sum(quantity), min(balance_after) FROM inventory_movements").fetchone(), (10, 3))

    def test_invalid_prices_payment_concurrency_and_atomic_rollback(self):
        with self.server() as port:
            owner, path, first, second = self.fixture(port, amount=2)
            endpoint = path + "/pos/checkout"
            payload = self.checkout(first, second)
            self.call(owner, endpoint, "POST", {**payload, "total_minor": 1}, 422)
            for payment in ({"method": "cash", "tendered_minor": 0}, {"method": "cash", "tendered_minor": 1500.5},
                            {"method": "card", "reference": "REG-42"}, {"method": "upi", "externally_confirmed": True,
                             "reference": "CARD-4111111111111111"}):
                self.call(owner, endpoint, "POST", {**payload, "payment": payment}, 422)
            self.call(owner, endpoint, "POST", self.checkout(first, second, quantity=3), 409)
            wrong = [dict(line) for line in payload["items"]]
            wrong[0]["expected_price_minor"] = 1
            self.call(owner, endpoint, "POST", {**payload, "items": wrong}, 409)
            database = Storage(self.base)
            with database.transaction() as db:
                db.execute("""CREATE TRIGGER test_payment_failure BEFORE INSERT ON order_payments
                              BEGIN SELECT RAISE(ABORT,'synthetic payment record failure'); END""")
            self.call(owner, endpoint, "POST", payload, 500)
            with database.transaction() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM orders").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT sum(quantity) FROM inventory").fetchone(), (4,))
                self.assertEqual(db.execute("SELECT count(*) FROM retail_events").fetchone(), (2,))
                db.execute("DROP TRIGGER test_payment_failure")

            def pay(method):
                client = Client(port, self.key)
                client.cookie = owner.cookie
                return client.call(endpoint, "POST", {**payload, "request_id": uuid4().hex, "payment": {
                    "method": method, "externally_confirmed": True, "reference": "REGISTER-7",
                }})[:2]

            with ThreadPoolExecutor(2) as pool:
                attempts = list(pool.map(pay, ("upi", "card")))
            self.assertEqual(sorted(code for code, _ in attempts), [201, 409])
            succeeded = next(body for code, body in attempts if code == 201)
            self.assertEqual(succeeded["payment"]["amount_minor"], 4449)
            self.assertEqual(succeeded["payment"]["reference"], "REGISTER-7")
            self.assertIsNone(succeeded["payment"]["tendered_minor"])
            with database.read() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM order_payments").fetchone(), (1,))
                self.assertEqual(db.execute("SELECT min(quantity),sum(quantity) FROM inventory").fetchone(), (0, 1))
            self.call(owner, path + "/inventory/movements", "POST",
                      dict(product_id=first, request_id=uuid4().hex, kind="receipt", quantity=2,
                           reason="Synthetic receipt", reference="PAYMENT-TEST"), 201)
            remaining_method = "card" if succeeded["payment"]["method"] == "upi" else "upi"
            code, recorded = pay(remaining_method)
            self.assertEqual(code, 201, recorded)
            self.assertEqual(recorded["payment"]["method"], remaining_method)

    def test_scope_and_receipt_privacy(self):
        with self.server() as port:
            owner, path, first, second = self.fixture(port)
            other = self.call(owner, "/stores", "POST", {"name": "Other store", "code": "OTHER"}, 201)["id"]
            customer = self.call(owner, "/customers", "POST", {"name": "Synthetic shopper", "contact": "sample@example.test"}, 201)["id"]
            payload = {**self.checkout(first, second), "customer_id": customer}
            staff = Client(port, self.key)
            manager = Client(port, self.key)
            analyst = Client(port, self.key)
            for member, role in ((staff, "staff"), (manager, "manager"), (analyst, "analyst")):
                self.call(owner, "/users", "POST",
                          dict(username=role, role=role, store_ids=[path.split("/")[-1]], password=PASSWORD), 201)
                self.call(member, "/auth/login", "POST", dict(username=role, password=PASSWORD))
                cross = f"/stores/{other}"
                self.call(member, cross + "/pos/checkout", "POST", payload, 403)
                self.call(member, cross + "/orders", expected=403)
                self.call(member, cross + "/pos/receipts/" + "0" * 32, expected=403)
            self.call(analyst, path + "/pos/checkout", "POST", payload, 403)
            result = self.call(staff, path + "/pos/checkout", "POST", payload, 201)
            self.call(staff, "/auth/logout", "POST")
            self.call(staff, path + "/pos/checkout", "POST", payload, 401)
            self.call(staff, "/auth/login", "POST", dict(username="staff", password=PASSWORD))
            self.assertEqual(self.call(staff, path + "/pos/checkout", "POST", payload, 201), result)
            for member in (staff, manager, analyst):
                receipt = self.call(member, path + "/pos/receipts/" + result["id"])
                self.assertNotIn("customer_name", receipt)
                self.assertTrue(all("cost_minor" not in line for line in receipt["items"]))
            self.assertEqual(len(self.call(analyst, path + "/orders?customer=shopper")), 1)
            detail = path + "/orders/" + result["id"]
            self.assertNotIn("cost_minor", self.call(analyst, detail)["items"][0])
            self.assertIn("cost_minor", self.call(manager, detail)["items"][0])
            self.call(staff, detail + "/reverse", "POST", {"reason": "Test"}, 403)
            self.call(analyst, detail + "/reverse", "POST", {"reason": "Test"}, 403)
            self.call(manager, detail + "/reverse", "POST", {"reason": "Authorized return"})

    def test_payments_survive_backup_restore_and_v8_archive_upgrades(self):
        legacy = self.base / "legacy"
        legacy_storage = Storage(legacy)
        with patch.object(storage, "MIGRATIONS", MIGRATIONS[:8]), patch.object(recovery, "MIGRATIONS", MIGRATIONS[:8]):
            legacy_storage.open()
            try:
                with legacy_storage.transaction() as db:
                    owner_id = add_user(db, "legacy-owner", hash_password(PASSWORD))
                    db.execute("INSERT INTO user_roles VALUES (?,'owner')", (owner_id,))
                    db.execute("INSERT INTO owner_enrollment(singleton) VALUES (1)")
                    db.execute("INSERT INTO stores(id,code,name) VALUES (?,?,?)", (uuid4().hex, "LEGACY", "Legacy market"))
                with legacy_storage.read() as db:
                    scratch = self.base / "legacy-export"
                    scratch.mkdir()
                    legacy_archive = recovery.create_archive(db, scratch).read_bytes()
            finally:
                legacy_storage.close()
        with self.server() as port:
            owner, path, first, second = self.fixture(port)
            transaction = self.call(owner, path + "/pos/checkout", "POST", self.checkout(first, second), 201)
            status, archive, _ = owner.raw("/workspace/backup")
            self.assertEqual(status, 200)
            self.call(owner, path + "/orders/" + transaction["id"] + "/reverse", "POST", {"reason": "After backup"})
            self.assertEqual(owner.raw("/workspace/restore", "POST", archive, headers=RESTORE)[0], 202)
        with self.server() as port:
            owner = Client(port, self.key)
            self.call(owner, "/auth/login", "POST", dict(username="pos-owner", password=PASSWORD))
            self.assertEqual(self.call(owner, path + "/pos/receipts/" + transaction["id"]), transaction)
            self.assertEqual(owner.raw("/workspace/restore", "POST", legacy_archive, headers=RESTORE)[0], 202)
        with self.server() as port:
            owner = Client(port, self.key)
            self.call(owner, "/auth/login", "POST", dict(username="legacy-owner", password=PASSWORD))
            self.assertEqual([store["name"] for store in self.call(owner, "/stores")], ["Legacy market"])
            with Storage(self.base).read() as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (len(MIGRATIONS),))
                self.assertEqual(db.execute("SELECT count(*) FROM order_payments").fetchone(), (0,))
