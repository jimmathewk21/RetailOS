import hashlib
import http.client
import json
import os
import secrets
import socket
import ssl
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from backend import recovery, storage
from backend.auth import add_user, hash_password
from backend.network_api import PREFIX, verifier
from backend.network_runtime import Runtime
from backend.storage import MIGRATIONS, Storage
from test_accounts import Client, PASSWORD, REPLACEMENT
from test_foundation import running
from test_recovery import RESTORE


def certificate(parent, name):
    cert, key = parent / (name + ".pem"), parent / (name + ".key")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", str(key), "-out", str(cert), "-days", "2",
                    "-subj", "/CN=RetailOS LAN fixture", "-addext", "subjectAltName=IP:127.0.0.1"],
                   check=True, capture_output=True)
    return cert, key


def available_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


class NetworkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.key = secrets.token_hex(32)

    def call(self, client, path, method="GET", body=None, expected=200):
        if expected == 204:
            self.assertEqual(client.raw(path, method)[0], 204)
            return None
        status, result, _ = client.call(path, method, body)
        self.assertEqual(status, expected, result)
        return result

    def owner(self, port, username="owner", password=PASSWORD):
        client = Client(port, self.key)
        self.call(client, "/auth/enroll", "POST", {"username": username, "password": password}, 201)
        return client

    def test_runtime_database_binding_and_standalone_backup(self):
        legacy_dir = self.base / "schema-nine"
        legacy = Storage(legacy_dir)
        with patch.object(storage, "MIGRATIONS", MIGRATIONS[:9]), patch.object(recovery, "MIGRATIONS", MIGRATIONS[:9]):
            legacy.open()
            try:
                with legacy.transaction() as db:
                    uid = add_user(db, "legacy-owner", hash_password(PASSWORD))
                    db.execute("INSERT INTO user_roles VALUES (?,'owner')", (uid,))
                    db.execute("INSERT INTO owner_enrollment(singleton) VALUES (1)")
                scratch = self.base / "export"
                scratch.mkdir()
                with legacy.read() as db:
                    archive = recovery.create_archive(db, scratch).read_bytes()
            finally:
                legacy.close()
        for mode in ("master", "store"):
            with self.assertRaisesRegex(ValueError, "different runtime"):
                Runtime(mode, legacy).validate()
        with legacy.read() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (9,))
        master = Storage(self.base / "master")
        master.directory.mkdir()
        runtime = Runtime("master", master)
        runtime.validate()
        master.open(runtime.initialize)
        master.close()
        for mode in ("store", "standalone"):
            with self.assertRaisesRegex(ValueError, "different runtime"):
                Runtime(mode, master).validate()
        copied = Storage(self.base / "copied")
        copied.directory.mkdir()
        copied.operational.write_bytes(master.operational.read_bytes())
        with self.assertRaisesRegex(ValueError, "different runtime"):
            Runtime("master", copied).validate()
        synthetic = Storage(self.base / "synthetic-workspaces" / "fixture")
        synthetic.directory.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "Synthetic and network"):
            Runtime("store", synthetic).validate()
        with running(self.base / "regular", RETAILOS_DESKTOP_KEY=self.key) as port:
            owner = self.owner(port)
            self.assertEqual(self.call(owner, "/auth/state")["runtime"], "standalone")
            self.call(owner, "/network", expected=404)
            self.assertEqual(owner.raw("/workspace/restore", "POST", archive, headers=RESTORE)[0], 202)
        with running(self.base / "regular", RETAILOS_DESKTOP_KEY=self.key) as port:
            owner = Client(port, self.key)
            self.call(owner, "/auth/login", "POST", {"username": "legacy-owner", "password": PASSWORD})
            self.assertEqual(self.call(owner, "/auth/state")["runtime"], "standalone")
            self.assertTrue(self.call(owner, "/demo", "POST")["created"])
            self.assertEqual(len(self.call(owner, "/stores")), 1)

    def test_master_is_disabled_by_default(self):
        with running(self.base / "master", RETAILOS_MODE="master", RETAILOS_DESKTOP_KEY=self.key) as port:
            owner = self.owner(port)
            self.assertIsNone(self.call(owner, "/network")["listener"])
            store = self.call(owner, "/stores", "POST", {"code": "ONE", "name": "One"}, 201)["id"]
            self.call(owner, f"/network/stores/{store}/enrollments", "POST", expected=409)
            self.call(owner, f"/stores/{store}/pos/products", expected=404)
            self.call(owner, "/synthetic", expected=404)
            self.call(owner, "/workspace/backup", expected=404)

    @unittest.skipUnless(os.name == "nt", "Store vault qualification requires Windows")
    def test_three_runtimes_on_tls(self):
        cert, key = certificate(self.base, "trusted")
        untrusted, _ = certificate(self.base, "untrusted")
        port = available_port()
        server_settings = {"RETAILOS_MODE": "master", "RETAILOS_NETWORK_BIND": "127.0.0.1",
                           "RETAILOS_NETWORK_PORT": str(port), "RETAILOS_NETWORK_CERT": str(cert),
                           "RETAILOS_NETWORK_KEY": str(key), "RETAILOS_ORGANIZATION_NAME": "Fixture Retail"}
        trust_settings = {"RETAILOS_MODE": "store", "RETAILOS_MASTER_URL": f"https://127.0.0.1:{port}",
                          "RETAILOS_MASTER_CA": str(cert),
                          "RETAILOS_MASTER_CA_SHA256": hashlib.sha256(cert.read_bytes()).hexdigest()}
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=str(cert))
        master_dir = self.base / "master"
        timings = []

        def remote(suffix, method="GET", data=None, token=None, host="127.0.0.1"):
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = "Bearer " + token
            with closing(http.client.HTTPSConnection(host, port, context=context, timeout=5)) as conn:
                conn.request(method, PREFIX + suffix, json.dumps(data) if data else None, headers)
                response = conn.getresponse()
                return response.status, json.load(response)

        with running(master_dir, RETAILOS_DESKTOP_KEY=self.key, **server_settings) as local:
            master = self.owner(local)
            self.assertEqual(remote("/protocol"), (200, {"protocol_version": 1}))
            with self.assertRaises(ssl.SSLCertVerificationError):
                remote("/protocol", host="localhost")
            with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=2)) as plaintext:
                with self.assertRaises(OSError):
                    plaintext.request("GET", PREFIX + "/protocol")
                    plaintext.getresponse()
            with closing(http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=5)) as conn:
                for forbidden in ("/api/users", "/api/workspace/backup", "/api/products", "/api/network"):
                    conn.request("GET", forbidden)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 404)
                    response.read()
            self.call(master, "/workspace/backup", expected=404)
            shops = [self.call(master, "/stores", "POST", {"code": code, "name": "Fixture " + code}, 201)["id"]
                     for code in ("A", "B", "RACE", "EXPIRED", "CANCELLED")]
            member = Client(local, self.key)
            for role in ("manager", "staff", "analyst"):
                self.call(master, "/users", "POST", {"username": role, "password": PASSWORD, "role": role,
                          "store_ids": [shops[0]]}, 201)
                self.call(member, "/auth/login", "POST", {"username": role, "password": PASSWORD})
                self.call(member, "/network", expected=403)
                self.call(member, "/stores", "POST", {"code": "EXTRA", "name": "Denied"}, 403)
                self.call(member, f"/network/stores/{shops[0]}/enrollments", "POST", expected=403)
            codes = [self.call(master, f"/network/stores/{sid}/enrollments", "POST", expected=201) for sid in shops]
            self.assertTrue(all(len(code["code"]) == 43 for code in codes))
            self.assertEqual(len({code["code"] for code in codes}), len(codes))
            master_info = self.call(master, "/network")
            self.assertNotIn(codes[0]["code"], json.dumps(master_info))
            self.assertNotIn(verifier(codes[0]["code"]), json.dumps(master_info))
            db = Storage(master_dir)
            with db.transaction() as conn:
                conn.execute("UPDATE network_enrollments SET expires_at=1 WHERE id=?", (codes[3]["id"],))
            self.call(master, "/network/enrollments/" + codes[4]["id"], "DELETE", expected=204)

            def redeem(code, **extra):
                return remote("/enroll", "POST", {"enrollment_code": code, "device_key": secrets.token_urlsafe(32),
                                                  "runtime_id": uuid4().hex, **extra})

            self.assertEqual(redeem(codes[3]["code"])[0], 403)
            self.assertEqual(redeem(codes[4]["code"])[0], 403)
            self.assertEqual(remote("/enroll", "POST", {"untrusted_input": "x" * 2049})[0], 413)
            rejected = redeem(codes[0]["code"], store_id=shops[1])
            self.assertEqual(rejected[0], 400)
            self.assertNotIn(codes[0]["code"], json.dumps(rejected))
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(redeem, [codes[2]["code"]] * 2))
            self.assertEqual(sorted(result[0] for result in results), [201, 403])

            with ExitStack() as stack:
                ends = [stack.enter_context(running(self.base / folder, RETAILOS_DESKTOP_KEY=self.key, **trust_settings))
                        for folder in ("store-a", "store-b")]
                stores = []
                for i, published in enumerate(ends):
                    unauthenticated = Client(published, self.key)
                    self.call(unauthenticated, "/network/enroll", "POST", {"code": codes[i]["code"]}, 401)
                    store = Client(published, self.key)
                    credentials = {"username": f"store-owner-{i}", "password": REPLACEMENT}
                    self.call(store, "/auth/enroll", "POST", {**credentials, "setup_secret": None}, 403)
                    self.call(store, "/auth/enroll", "POST", {**credentials,
                              "setup_secret": "wrong-local-code", "enrollment_code": codes[i]["code"],
                              "trust_confirmed": True}, 422)
                    self.call(store, "/auth/enroll", "POST", {**credentials,
                              "enrollment_code": codes[i]["code"], "trust_confirmed": False}, 403)
                    self.call(store, "/auth/enroll", "POST", {**credentials,
                              "enrollment_code": secrets.token_urlsafe(32), "trust_confirmed": True}, 403)
                    self.assertIsNone(self.call(store, "/auth/state")["user"])
                    started = perf_counter()
                    self.call(store, "/auth/enroll", "POST", {**credentials,
                              "enrollment_code": codes[i]["code"], "trust_confirmed": True}, 201)
                    result = self.call(store, "/network/check", "POST")
                    timings.append((perf_counter() - started) * 1000)
                    self.assertEqual(result["assignment"]["store_id"], shops[i])
                    self.assertTrue(result["connected"])
                    self.call(store, "/stores", "POST", {"code": "NEW", "name": "Denied"}, 403)
                    self.call(store, f"/stores/{shops[1-i]}", expected=403)
                    self.call(store, f"/stores/{shops[i]}/orders", expected=409)
                    self.call(store, f"/stores/{shops[i]}/pos/checkout", "POST", {}, 409)
                    self.call(store, f"/stores/{shops[i]}/inventory/movements", "POST", {}, 409)
                    self.call(store, "/synthetic", expected=404)
                    self.call(store, "/network/enroll", "POST", {"code": codes[1-i]["code"]}, 409)
                    self.assertEqual([row["id"] for row in self.call(store, "/stores")], [shops[i]])
                    self.call(store, "/auth/login", "POST", {"username": "owner", "password": PASSWORD}, 401)
                    stores.append((store, result["assignment"]["device_id"]))
                self.assertEqual(redeem(codes[1]["code"])[0], 403)
                self.assertEqual(remote("/heartbeat", "POST")[0], 401)
                from backend.device_vault import Vault

                raw = (self.base / "store-a" / "network-device.dpapi").read_bytes()
                token = Vault(self.base / "store-a").load()["token"]
                self.assertNotIn(token.encode(), raw)
                self.assertNotIn(token, json.dumps(self.call(stores[0][0], "/network")))
                self.assertNotIn(token, json.dumps(self.call(master, "/network")))
                org = master_info["organization_id"]
                self.assertEqual(remote(f"/organizations/{org}/stores/{shops[0]}", token=token)[0], 200)
                self.assertEqual(remote(f"/organizations/{org}/stores/{shops[1]}", token=token)[0], 403)
                self.assertEqual(remote(f"/organizations/{uuid4().hex}/stores/{shops[0]}", token=token)[0], 403)
                self.call(master, "/network/devices/" + stores[1][1], "DELETE", expected=204)
                self.call(stores[1][0], "/network/check", "POST", expected=403)
                self.call(master, f"/network/stores/{shops[1]}/enrollments", "POST", expected=409)
                self.call(stores[0][0], "/network/check", "POST")
            for _ in range(24):
                status, _ = redeem(secrets.token_urlsafe(32))
                if status == 429:
                    break
            self.assertEqual(status, 429)

            rogue = {**trust_settings, "RETAILOS_MASTER_CA": str(untrusted),
                     "RETAILOS_MASTER_CA_SHA256": hashlib.sha256(untrusted.read_bytes()).hexdigest()}
            with running(self.base / "untrusted-store", RETAILOS_DESKTOP_KEY=self.key, **rogue) as local_store:
                store = Client(local_store, self.key)
                self.call(store, "/auth/enroll", "POST", {"username": "local-owner", "password": PASSWORD,
                          "enrollment_code": secrets.token_urlsafe(32), "trust_confirmed": True}, 502)
                self.assertIsNone(self.call(store, "/auth/state")["user"])
        with running(master_dir, RETAILOS_DESKTOP_KEY=self.key, **server_settings) as local:
            self.assertEqual(remote("/heartbeat", "POST", token=token)[0], 200)
            with running(self.base / "store-a", RETAILOS_DESKTOP_KEY=self.key, **trust_settings) as local_store:
                store = Client(local_store, self.key)
                self.call(store, "/auth/login", "POST", {"username": "store-owner-0", "password": REPLACEMENT})
                started = perf_counter()
                self.assertEqual(self.call(store, "/network/check", "POST")["assignment"]["store_id"], shops[0])
                heartbeat = (perf_counter() - started) * 1000
            with running(self.base / "store-b", RETAILOS_DESKTOP_KEY=self.key, **trust_settings) as local_store:
                store = Client(local_store, self.key)
                self.call(store, "/auth/login", "POST", {"username": "store-owner-1", "password": REPLACEMENT})
                self.assertEqual(self.call(store, "/network")["assignment"]["store_id"], shops[1])
                self.call(store, "/network/check", "POST", expected=403)
        print("N1_TLS_TIMING " + json.dumps({"enrollment_ms": [round(t, 2) for t in timings],
                                           "restart_heartbeat_ms": round(heartbeat, 2)}), flush=True)
