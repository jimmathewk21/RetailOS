import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from backend import storage
from backend.storage import MIGRATIONS, Storage
from test_accounts import Client, PASSWORD
from test_foundation import running


PRODUCT = dict(sku="TEA-1", name="Synthetic tea", category="Grocery",
               price_minor=1999, cost_minor=1351, active=True)


class RetailTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.key = secrets.token_hex(32)

    def server(self):
        return running(self.path, RETAILOS_DESKTOP_KEY=self.key)

    def enroll(self, port):
        client = Client(port, self.key)
        self.call(client, "/auth/enroll", "POST", dict(username="test-owner", password=PASSWORD), 201)
        return client

    def call(self, client, path, method="GET", body=None, expected=200):
        status, value, _ = client.call(path, method, body)
        self.assertEqual(status, expected, value)
        return value

    def store(self, client, code="EAST"):
        return self.call(client, "/stores", "POST", dict(code=code, name="Synthetic " + code,
                                                       city="Pune", region="West"), 201)["id"]

    def product(self, client, data=PRODUCT):
        return self.call(client, "/products", "POST", data, 201)["id"]

    def stock(self, client, store, product, amount=10, kind="opening"):
        return self.call(client, f"/stores/{store}/inventory/movements", "POST",
                         dict(product_id=product, request_id=uuid4().hex, kind=kind, quantity=amount,
                              reason="Synthetic stock", reference="TEST-REF"), 201)

    def draft(self, product, quantity=3, **extra):
        return dict(request_id=uuid4().hex, items=[dict(product_id=product, quantity=quantity)], **extra)

    def test_stage_b_migration_catalog_and_idempotent_demo(self):
        db = Storage(self.path)
        with patch.object(storage, "MIGRATIONS", MIGRATIONS[:2]):
            db.open()
            with db.transaction() as conn:
                conn.execute("INSERT INTO stores(id,code,name) VALUES ('legacy','OLD','Existing store')")
            db.close()
        with self.server() as port:
            owner = self.enroll(port)
            self.assertEqual(self.call(owner, "/stores")[0]["id"], "legacy")
            sid = self.store(owner)
            self.call(owner, "/stores", "POST", dict(code="east", name="Duplicate"), 409)
            self.call(owner, f"/stores/{sid}", "PUT", dict(code="EAST", name="Updated",
                                                          city="Pune", region="West", active=False))
            self.call(owner, "/products", "POST", {**PRODUCT, "price_minor": 19.99}, 422)
            self.call(owner, "/products", "POST", {**PRODUCT, "name": "   "}, 422)
            self.product(owner)
            self.call(owner, "/products", "POST", {**PRODUCT, "sku": "tea-1"}, 409)
            self.assertEqual(len(self.call(owner, "/products?q=Tea&category=grocery&active=true")), 1)
            customer = self.call(owner, "/customers", "POST", dict(name="Synthetic person", contact="synthetic@example.test"), 201)
            row = self.call(owner, "/customers?q=person")[0]
            self.assertEqual(row["id"], customer["id"])
            self.assertTrue(row["registered_at"])
            self.assertTrue(self.call(owner, "/demo", "POST")["created"])
            self.assertFalse(self.call(owner, "/demo", "POST")["created"])
            with db.read() as conn:
                self.assertEqual(conn.execute("SELECT count(*),sum(quantity) FROM inventory").fetchone(), (3, 30))
                self.assertEqual(conn.execute("SELECT count(*) FROM retail_events").fetchone(), (3,))

    def test_post_retry_history_reversal_and_restart(self):
        with self.server() as port:
            owner = self.enroll(port)
            sid, pid = self.store(owner), self.product(owner)
            other = self.product(owner, {**PRODUCT, "sku": "SOAP", "price_minor": 257})
            cid = self.call(owner, "/customers", "POST", {"name": "Synthetic shopper"}, 201)["id"]
            self.stock(owner, sid, pid)
            self.stock(owner, sid, other, kind="receipt")
            base = f"/stores/{sid}"
            stock_api = base + "/inventory"
            self.call(owner, stock_api + f"/{pid}/threshold", "PUT", {"threshold": 7})
            draft = self.draft(pid, customer_id=cid)
            draft["items"].append(dict(product_id=other, quantity=2))
            order = self.call(owner, base + "/orders", "POST", draft, 201)
            oid = order["id"]
            self.assertEqual(order["total_minor"], 6511)
            self.assertEqual([line["cost_minor"] for line in order["items"]], [1351, 1351])
            self.assertEqual(self.call(owner, base + "/orders", "POST",
                                       {**draft, "items": draft["items"][::-1]}, 201)["id"], oid)
            self.call(owner, base + "/orders", "POST", {**draft, "items": draft["items"][:1]}, 409)
            self.assertEqual(self.call(owner, stock_api + "?low=true")[0]["quantity"], 7)
            self.call(owner, f"/products/{pid}", "PUT", {**PRODUCT, "active": False,
                                                        "price_minor": 9000, "cost_minor": 8000})
            self.call(owner, f"/customers/{cid}", "PUT", {"name": "Renamed", "active": False})
            self.call(owner, f"/stores/{sid}", "PUT", {"code": "EAST", "name": "Closed", "active": False})
            self.call(owner, base + "/orders", "POST", self.draft(other), 409)
            reverse = base + f"/orders/{oid}/reverse"
            canceled = self.call(owner, reverse, "POST", {"reason": "Synthetic return"})
            self.assertEqual(self.call(owner, reverse, "POST", {"reason": "Synthetic return"}), canceled)
            self.call(owner, reverse, "POST", {"reason": "Different return"}, 409)
        with self.server() as port:
            owner = Client(port, self.key)
            self.call(owner, "/auth/login", "POST", dict(username="test-owner", password=PASSWORD))
            persisted = self.call(owner, base + f"/orders/{oid}")
            self.assertEqual(persisted["total_minor"], 6511)
            self.assertEqual(persisted["customer_name"], "Synthetic shopper")
            self.assertEqual(persisted["items"][-1]["price_minor"], 1999)
            self.assertEqual(len(self.call(owner, base + "/orders?reversed=true")), 1)
            self.assertEqual(sorted(row["quantity"] for row in self.call(owner, stock_api)), [10, 10])
            with Storage(self.path).read() as db:
                self.assertEqual(db.execute("""SELECT i.quantity, sum(m.quantity) FROM inventory i
                                               JOIN inventory_movements m USING(store_id, product_id)
                                               GROUP BY i.store_id, i.product_id""").fetchall(), [(10, 10), (10, 10)])
                self.assertEqual(db.execute("SELECT kind, version FROM retail_events WHERE order_id=? ORDER BY sequence",
                                            (oid,)).fetchall(), [("order.posted", 1), ("order.reversed", 1)])
                self.assertEqual(set(db.execute("SELECT action FROM audit_events WHERE entity_id=?", (oid,))),
                                 {("order.posted",), ("order.reversed",)})

    def test_failures_competing_orders_and_ledger(self):
        with self.server() as port:
            owner = self.enroll(port)
            sid, pid = self.store(owner), self.product(owner)
            base = f"/stores/{sid}"
            self.stock(owner, sid, pid, 5)
            stock = base + "/inventory/movements"
            adjust = dict(product_id=pid, request_id=uuid4().hex, kind="adjustment", quantity=-1,
                          reason="Synthetic count correction", reference="COUNT-1")
            first = self.call(owner, stock, "POST", adjust, 201)
            self.assertEqual(self.call(owner, stock, "POST", adjust, 201), first)
            self.call(owner, stock, "POST", {**adjust, "request_id": uuid4().hex, "quantity": -5}, 409)
            self.call(owner, base + "/orders", "POST", self.draft(pid, 5), 409)
            self.call(owner, base + "/orders", "POST", self.draft(pid, 0), 422)
            db = Storage(self.path)
            with db.transaction() as conn:
                conn.execute("""CREATE TRIGGER test_publication_failure BEFORE INSERT ON retail_events
                                WHEN NEW.kind='order.posted'
                                BEGIN SELECT RAISE(ABORT,'synthetic publication failure'); END""")
            draft = self.draft(pid, 3)
            self.call(owner, base + "/orders", "POST", draft, 500)
            with db.transaction() as conn:
                self.assertEqual(conn.execute("SELECT count(*) FROM orders").fetchone(), (0,))
                self.assertEqual(conn.execute("SELECT count(*) FROM order_items").fetchone(), (0,))
                self.assertEqual(conn.execute("SELECT count(*) FROM audit_events WHERE action='order.posted'").fetchone(), (0,))
                self.assertEqual(conn.execute("SELECT sum(quantity), count(*) FROM inventory_movements").fetchone(), (4, 2))
                conn.execute("DROP TRIGGER test_publication_failure")
            def submit(payload):
                client = Client(port, self.key)
                client.cookie = owner.cookie
                return client.call(base + "/orders", "POST", payload)[0]
            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(sorted(pool.map(submit, [draft, self.draft(pid, 3)])), [201, 409])
            self.assertEqual(self.call(owner, base + "/inventory")[0]["quantity"], 1)
            self.assertEqual(len(self.call(owner, stock)), 3)
            with db.read() as conn:
                self.assertEqual(conn.execute("SELECT sum(quantity) FROM inventory_movements").fetchone(), (1,))

    def test_direct_role_and_store_permissions(self):
        with self.server() as port:
            owner = self.enroll(port)
            east, west = self.store(owner), self.store(owner, "WEST")
            pid = self.product(owner)
            self.stock(owner, east, pid)
            for role in ("manager", "staff", "analyst"):
                member = Client(port, self.key)
                self.call(owner, "/users", "POST",
                          dict(username=role, password=PASSWORD, role=role, store_ids=[east]), 201)
                self.call(member, "/auth/login", "POST", dict(username=role, password=PASSWORD))
                self.call(member, f"/stores/{west}/inventory", expected=403)
                self.call(member, f"/stores/{west}/inventory/workspace?q=tea", expected=403)
                self.call(member, f"/stores/{west}/inventory/workspace/{pid}", expected=403)
                self.call(member, f"/stores/{west}/inventory/movements?product_id={pid}", expected=403)
                self.call(member, f"/stores/{west}/orders", "POST", self.draft(pid), 403)
                self.call(member, "/products", "POST", PRODUCT, 403)
                self.call(member, "/demo", "POST", expected=403)
                self.call(member, f"/stores/{east}/inventory")
                self.assertEqual(self.call(member, f"/stores/{east}/inventory/workspace")["total"], 1)
                detail = self.call(member, f"/stores/{east}/inventory/workspace/{pid}")
                self.assertEqual(detail["ledger_quantity"], 11 if role == "staff" else 10)
                post = f"/stores/{east}/orders"
                allowed = role in ("manager", "staff")
                result = self.call(member, post, "POST", self.draft(pid, 1), 201 if allowed else 403)
                if allowed:
                    self.call(member, post + "/" + result["id"] + "/reverse", "POST", {"reason": "Correction"},
                              200 if role == "manager" else 403)
                self.call(member, f"/stores/{east}/inventory/movements", "POST",
                          dict(product_id=pid, request_id=uuid4().hex, quantity=1, kind="adjustment",
                               reason="Audit", reference="TEST"), 201 if role == "manager" else 403)

    def test_inventory_workspace_search_filters_pagination_and_reconciliation(self):
        with self.server() as port:
            owner = self.enroll(port)
            east, west = self.store(owner), self.store(owner, "WEST")
            base = f"/stores/{east}/inventory"
            workspace = base + "/workspace"
            empty = self.call(owner, workspace)
            self.assertEqual((empty["total"], empty["categories"], empty["balances"]), (0, [], []))
            tea = self.product(owner)
            soap = self.product(owner, {**PRODUCT, "sku": "SOAP", "name": "Bar soap", "category": "Care"})
            zero = self.product(owner, {**PRODUCT, "sku": "RICE", "name": "Synthetic rice"})
            self.stock(owner, west, tea, 25)
            self.call(owner, workspace + f"/{tea}", expected=404)
            self.stock(owner, east, tea, 5, "receipt")
            self.stock(owner, east, soap, 3)
            self.stock(owner, east, tea, -3, "adjustment")
            self.call(owner, base + f"/{tea}/threshold", "PUT", {"threshold": 2})
            self.call(owner, base + f"/{zero}/threshold", "PUT", {"threshold": 0})
            result = self.call(owner, workspace)
            self.assertEqual(result["categories"], ["Care", "Grocery"])
            self.assertEqual(result["total"], 3)
            self.assertEqual([result["summary"][key] for key in ("balances", "units", "low", "out_of_stock")],
                             [3, 5, 1, 1])
            self.assertTrue(result["summary"]["checked_at"])
            for query, expected in (
                ("q=tEa-1", [tea]), ("q=BAR+soap", [soap]), ("category=Care&status=in", [soap]),
                ("category=Grocery&status=low", [tea]), ("status=out", [zero]), ("q=missing", []),
                ("sort=quantity_desc&limit=1", [soap]), ("sort=quantity_asc&limit=1&offset=1", [tea]),
                ("sort=name", [soap, zero, tea]),
            ):
                with self.subTest(query=query):
                    page = self.call(owner, workspace + "?" + query)
                    self.assertEqual([row["product_id"] for row in page["balances"]], expected)
                    self.assertEqual(page["summary"]["units"], 5)
            self.call(owner, workspace + "?status=unknown", expected=422)
            self.call(owner, workspace + "?sort=unknown", expected=422)
            self.call(owner, workspace + "?limit=101", expected=422)
            self.call(owner, workspace + "?offset=9223372036854775808", expected=422)
            detail = self.call(owner, workspace + f"/{tea}")
            self.assertEqual((detail["quantity"], detail["ledger_quantity"], detail["movement_count"]), (2, 2, 2))
            self.assertTrue(detail["last_movement_at"])
            detail = self.call(owner, workspace + f"/{zero}")
            self.assertEqual((detail["quantity"], detail["ledger_quantity"], detail["movement_count"]), (0, 0, 0))
            self.assertIsNone(detail["last_movement_at"])
            history = self.call(owner, base + f"/movements?product_id={tea}")
            self.assertEqual([(row["quantity"], row["balance_after"]) for row in history], [(-3, 2), (5, 5)])
