import http.client
import json
import secrets
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

import duckdb

from backend import storage
from backend.storage import MIGRATIONS, Storage
from test_accounts import Client, PASSWORD
from test_foundation import running


class DataTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.key = secrets.token_hex(32)
        self.db = Storage(self.path)

    def server(self):
        return running(self.path, RETAILOS_DESKTOP_KEY=self.key)

    def call(self, client, path, method="GET", body=None, expected=200):
        status, result, _ = client.call(path, method, body)
        self.assertEqual(status, expected, result)
        return result

    def enroll(self, port):
        client = Client(port, self.key)
        self.call(client, "/auth/enroll", "POST", dict(username="test-owner", password=PASSWORD), 201)
        return client

    def preview(self, client, dataset, csv, expected=200):
        query = urlencode({"dataset": dataset, "name": f"{dataset}.csv"})
        headers = {"X-RetailOS-Desktop": self.key, "Cookie": client.cookie,
                   "Origin": f"http://127.0.0.1:{client.port}", "Content-Type": "text/csv"}
        with closing(http.client.HTTPConnection("127.0.0.1", client.port, timeout=15)) as conn:
            conn.request("POST", "/api/data/imports/preview?" + query, csv, headers)
            response = conn.getresponse()
            body = json.load(response)
        self.assertEqual(response.status, expected, body)
        return body

    def confirm(self, client, job):
        return self.call(client, f"/data/imports/{job['id']}/confirm", "POST")

    def load(self, client, dataset, csv, accepted):
        info = self.preview(client, dataset, csv)
        self.assertEqual(info["valid"], accepted, info["rows"])
        info = self.confirm(client, info)
        self.assertEqual(info["accepted"], accepted)
        return info

    def test_import_publication_and_restart_reconcile(self):
        with patch.object(storage, "MIGRATIONS", MIGRATIONS[:3]):
            self.db.open()
            with self.db.transaction() as db:
                db.execute("INSERT INTO stores(id,code,name) VALUES (?, 'OLD', 'Stage C store')", ("a"*32,))
            self.db.close()
        with self.server() as port:
            client = self.enroll(port)
            self.assertTrue(self.call(client, "/data/warehouse")["pending"])
            empty = self.call(client, "/data/warehouse/publish", "POST")
            self.assertEqual(empty["event_sequence"], 0)
            stores = self.load(client, "stores", "code,name,city,region\neast,Demo East,Pune,West\n", 1)
            self.assertEqual(stores["accepted"], 1)
            self.assertEqual(len(self.call(client, "/stores")), 2)
            file = ("sku,name,category,cost_minor,price_minor\ntea,Tea,Grocery,65,199\n"
                    "soap,Soap,Home,30,50\nmissing,Missing\ninvalid,Invalid,Home,2.5,50\n"
                    "tea,Tea,Grocery,65,199\n")
            preview = self.preview(client, "products", file)
            self.assertEqual((preview["valid"], preview["rejected"], preview["duplicate"]), (2, 2, 1))
            self.assertEqual(self.call(client, "/products"), [])
            self.assertEqual(self.confirm(client, preview)["accepted"], 2)
            self.assertEqual(self.confirm(client, preview)["accepted"], 2)
            self.assertEqual(self.preview(client, "products", file)["id"], preview["id"])
            replay = self.preview(client, "products", file.replace("199\n", "200\n", 1))
            self.assertEqual((replay["valid"], replay["rejected"], replay["duplicate"]), (0, 3, 2))
            self.load(client, "customers", "customer_ref,name,contact\nc-1,Synthetic Person,fixture@example.test\n", 1)
            self.load(client, "inventory", "movement_ref,store_code,sku,kind,quantity,reason\n"
                      "m-1,east,tea,opening,10,Count\nm-2,east,soap,receipt,5,Delivery\n", 2)
            self.load(client, "shipments", "shipment_ref,store_code,shipped_date,promised_date,delivered_date\n"
                      "ship-1,east,2026-01-01,2026-01-05,2026-01-04\n"
                      "ship-2,east,2026-01-03,2026-01-10,\n", 2)
            sales = self.preview(client, "sales", "order_ref,store_code,sku,quantity,customer_ref\n"
                                 "o-1,east,tea,2,c-1\no-1,east,soap,1,c-1\n"
                                 "bad,east,tea,3,\nbad,east,unknown,1,\n")
            self.assertEqual((sales["valid"], sales["rejected"]), (2, 2))
            self.confirm(client, sales)
            east = next(store["id"] for store in self.call(client, "/stores") if store["code"] == "east")
            order_path = f"/stores/{east}/orders"
            order = self.call(client, order_path)[0]
            self.assertEqual(order["total_minor"], 448)
            self.assertEqual(sum(r["quantity"] for r in self.call(client, f"/stores/{east}/inventory")), 12)
            first = self.call(client, "/data/warehouse/publish", "POST")
            self.assertEqual(first["event_sequence"], 3)
            sku = next(item for item in self.call(client, "/products") if item["sku"] == "tea")
            self.call(client, f"/products/{sku['id']}", "PUT",
                      dict(sku="tea", name="Updated tea", category="Grocery", cost_minor=80, price_minor=250))
            dirty = self.call(client, "/data/warehouse")
            self.assertTrue(dirty["pending"])
            self.assertEqual(dirty["event_sequence"], 3)
            changed = self.call(client, "/data/warehouse/publish", "POST")
            self.assertTrue(changed["updated"])
            self.call(client, f"{order_path}/{order['id']}/reverse", "POST", {"reason": "Synthetic correction"})
            last = self.call(client, "/data/warehouse/publish", "POST")
            self.assertEqual(last["event_sequence"], 4)
            repeat = self.call(client, "/data/warehouse/publish", "POST")
            self.assertFalse(repeat["updated"])
            self.assertEqual(repeat["published_at"], last["published_at"])
        with closing(duckdb.connect(str(self.db.analytics_path), read_only=True)) as target:
            self.assertEqual(target.execute("SELECT count(*),sum(quantity),sum(revenue_minor) FROM fact_sales").fetchone(), (4, 0, 0))
            self.assertEqual(target.execute("""SELECT DISTINCT price_minor,cost_minor FROM fact_sales
                                               WHERE sku_at_sale='tea'""").fetchall(), [(199, 65)])
            self.assertEqual(target.execute("SELECT sum(quantity) FROM fact_inventory").fetchone(), (15,))
            self.assertEqual(target.execute("SELECT count(*),sum(quantity) FROM fact_inventory_movements").fetchone(), (6, 15))
            self.assertEqual(target.execute("SELECT count(*), count(delivered_date) FROM fact_shipments").fetchone(), (2, 1))
            self.assertEqual(target.execute("SELECT count(*) FROM dim_product_history WHERE sku='tea'").fetchone(), (2,))
            self.assertEqual(target.execute("SELECT count(*) FROM dim_date WHERE date=DATE '2026-01-02'").fetchone(), (1,))
        with self.server() as port:
            client = Client(port, self.key)
            self.call(client, "/auth/login", "POST", dict(username="test-owner", password=PASSWORD))
            self.assertEqual(self.call(client, "/data/warehouse")["published_at"], last["published_at"])
            self.assertEqual(self.call(client, f"/data/imports/{sales['id']}")["accepted"], 2)

    def test_revalidation_and_publication_failure_recovery(self):
        with self.server() as port:
            client = self.enroll(port)
            self.call(client, "/demo", "POST")
            store = self.call(client, "/stores")[0]
            sku = next(p["sku"] for p in self.call(client, "/products") if p["name"] == "Demo Assam Tea")
            header = "order_ref,store_code,sku,quantity\n"
            a = self.preview(client, "sales", header + f"sale-a,{store['code']},{sku},7\n")
            b = self.preview(client, "sales", header + f"sale-b,{store['code']},{sku},7\n")
            self.assertEqual((a["valid"], b["valid"]), (1, 1))
            self.assertEqual(self.confirm(client, a)["accepted"], 1)
            rejected = self.confirm(client, b)
            self.assertEqual((rejected["accepted"], rejected["rejected"]), (0, 1))
            self.assertIn("Insufficient stock", rejected["rows"][0]["reason"])
            published = self.call(client, "/data/warehouse/publish", "POST")
            with self.db.transaction() as source:
                # Synthetic source inconsistency triggers the reconciliation gate.
                source.execute("UPDATE inventory SET quantity=quantity+1")
            self.call(client, "/data/warehouse/publish", "POST", expected=503)
            failed = self.call(client, "/data/warehouse")
            self.assertEqual(failed["published_at"], published["published_at"])
            self.assertTrue(failed["pending"])
            self.assertTrue(failed["last_failure"])
            self.assertEqual(len(self.call(client, f"/stores/{store['id']}/orders")), 1)
        with closing(duckdb.connect(str(self.db.analytics_path), read_only=True)) as target:
            self.assertEqual(target.execute("SELECT sum(quantity) FROM fact_inventory").fetchone(), (23,))
            self.assertEqual(target.execute("SELECT sum(revenue_minor) FROM fact_sales").fetchone(), (70875,))
        with self.server() as port:
            client = Client(port, self.key)
            self.call(client, "/auth/login", "POST", dict(username="test-owner", password=PASSWORD))
            with self.db.transaction() as source:
                source.execute("UPDATE inventory SET quantity=quantity-1")
            recovered = self.call(client, "/data/warehouse/publish", "POST")
            self.assertTrue(recovered["updated"])
            self.assertIsNone(recovered["last_failure"])
            self.assertFalse(recovered["pending"])

    def test_invalid_files_empty_and_authorization(self):
        with self.server() as port:
            owner = self.enroll(port)
            self.preview(owner, "sales", b"order_ref,store_code,sku,quantity\n\"unclosed", 422)
            self.preview(owner, "sales", b"unknown,fields\nx,y", 422)
            self.preview(owner, "products", b"\xff", 422)
            self.preview(owner, "products", b"x" * (512 * 1024 + 1), 413)
            empty = self.preview(owner, "customers", "customer_ref,name\n")
            self.assertEqual((empty["total"], empty["valid"]), (0, 0))
            self.assertEqual(self.confirm(owner, empty)["accepted"], 0)
            self.call(owner, "/users", "POST", dict(username="manager", password=PASSWORD, role="manager", store_ids=[]), 201)
            other = Client(port, self.key)
            self.call(other, "/auth/login", "POST", dict(username="manager", password=PASSWORD))
            self.preview(other, "customers", "customer_ref,name\nx,Example\n", 403)
            self.call(other, "/data/imports", expected=403)
            self.call(other, "/data/imports/schemas", expected=403)
            self.call(other, f"/data/imports/{empty['id']}", expected=403)
            self.call(other, f"/data/imports/{empty['id']}/confirm", "POST", expected=403)
            self.call(other, "/data/warehouse", expected=403)
            self.call(other, "/data/warehouse/publish", "POST", expected=403)
