import http.client
import json
import secrets
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend import storage
from backend.auth import Principal, digest, matches
from backend.storage import MIGRATIONS, Storage
from starlette.exceptions import HTTPException
from backend.owner_setup import FILENAME, write_verifier
from test_foundation import SETUP_SECRET, running


PASSWORD = "Synthetic account password!"
REPLACEMENT = "Different synthetic password!"


class Client:
    def __init__(self, port, key):
        self.port = port
        self.key = key
        self.cookie = ""

    def raw(self, path, method="GET", body=None, *, key=True, origin=None, headers=None):
        extra = headers or {}
        headers = {"Origin": origin if origin is not None else f"http://127.0.0.1:{self.port}"}
        if self.cookie:
            headers["Cookie"] = self.cookie
        if key:
            headers["X-RetailOS-Desktop"] = self.key
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)) as conn:
            conn.request(method, "/api" + path, body, {**headers, **extra})
            response = conn.getresponse()
            cookie = response.getheader("Set-Cookie")
            if cookie:
                self.cookie = cookie.split(";", 1)[0]
            return response.status, response.read(), {name.lower(): value for name, value in response.getheaders()}

    def call(self, path, method="GET", data=None, *, key=True, origin=None):
        if path == '/auth/enroll' and data is not None and 'enrollment_code' not in data:
            data = {'setup_secret': SETUP_SECRET, **data}
        status, body, headers = self.raw(path, method, json.dumps(data) if data is not None else None,
                                         key=key, origin=origin,
                                         headers={"Content-Type": "application/json"} if data is not None else {})
        return status, json.loads(body), headers.get("set-cookie")


class AccountTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.key = secrets.token_hex(32)

    def server(self):
        return running(self.directory, RETAILOS_DESKTOP_KEY=self.key)

    def enroll(self, client, username="owner"):
        return client.call("/auth/enroll", "POST", {"username": username, "password": PASSWORD})

    def login(self, client, username="owner", password=PASSWORD):
        return client.call("/auth/login", "POST", {"username": username, "password": password})[0]

    def test_boundary_concurrent_enrollment_and_upgrade(self):
        old = Storage(self.directory)
        with patch.object(storage, "MIGRATIONS", MIGRATIONS[:1]):
            old.open()
            with old.transaction() as db:
                db.execute("INSERT INTO audit_events(id, action) VALUES ('legacy', 'retained')")
            old.close()
        write_verifier(self.directory, 'standalone', SETUP_SECRET)
        with self.server() as port:
            clients = [Client(port, self.key) for _ in range(2)]
            with ThreadPoolExecutor(2) as pool:
                outcomes = list(pool.map(self.enroll, clients))
            self.assertEqual(sorted(status for status, _, _ in outcomes), [201, 409])
            good = clients[[status for status, _, _ in outcomes].index(201)]
            attributes = next(cookie for _, _, cookie in outcomes if cookie)
            for value in ("HttpOnly", "Secure", "SameSite=strict", "Path=/api"):
                self.assertIn(value, attributes)
            self.assertEqual(good.call("/users", key=False)[0], 403)
            self.assertEqual(good.call("/auth/logout", "POST", origin="http://localhost")[0], 403)
            self.assertEqual(self.enroll(good)[0], 409)
            self.assertEqual(good.call("/auth/state")[1]["user"]["roles"], ["owner"])
            with Storage(self.directory).read() as db:
                encoded = db.execute("SELECT password_hash FROM users").fetchone()[0]
                self.assertTrue(encoded.startswith("$argon2id$"))
                self.assertTrue(matches(encoded, PASSWORD))
                self.assertEqual(db.execute("SELECT token_hash FROM sessions").fetchone()[0],
                                 digest(good.cookie.split("=", 1)[1]))
                self.assertEqual(db.execute("SELECT action FROM audit_events WHERE id='legacy'").fetchone(), ("retained",))
        with self.server() as port:
            client = Client(port, self.key)
            self.assertFalse(client.call("/auth/state")[1]["enrollment_required"])
            self.assertEqual(self.login(client, "OWNER"), 200)

    def test_owner_setup_requires_provisioned_secret_and_limits_attempts(self):
        with running(self.directory, provision=False, RETAILOS_DESKTOP_KEY=self.key) as port:
            client = Client(port, self.key)
            self.assertEqual(self.enroll(client)[0], 403)
        write_verifier(self.directory, 'standalone', SETUP_SECRET)
        self.assertNotIn(SETUP_SECRET.encode(), (self.directory / FILENAME).read_bytes())
        with self.server() as port:
            client = Client(port, self.key)
            credentials = {'username': 'owner', 'password': PASSWORD}
            status, response, _ = client.raw('/auth/enroll', 'POST', json.dumps(credentials),
                                             headers={'Content-Type': 'application/json'})
            self.assertEqual(status, 403)
            self.assertNotIn(SETUP_SECRET.encode(), response)
            self.assertEqual(client.call('/auth/enroll', 'POST', credentials, key=False)[0], 403)
            self.assertEqual(client.call('/auth/enroll', 'POST', credentials, origin='http://localhost')[0], 403)
            for _ in range(4):
                status, response, _ = client.call('/auth/enroll', 'POST', {**credentials, 'setup_secret': 'invalid-fixture'})
                self.assertEqual(status, 403)
                self.assertNotIn('invalid-fixture', json.dumps(response))
            self.assertEqual(self.enroll(client)[0], 429)
            with Storage(self.directory).read() as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM users').fetchone()[0], 0)
        with self.server() as port:
            client = Client(port, self.key)
            self.assertEqual(self.enroll(client)[0], 201)
            self.assertEqual(self.enroll(client, 'other-owner')[0], 409)
            self.assertFalse((self.directory / FILENAME).exists())

    def test_password_logout_expiry_and_rate_limit(self):
        with self.server() as port:
            a, b = Client(port, self.key), Client(port, self.key)
            self.assertEqual(a.call("/users")[0], 401)
            self.assertEqual(self.enroll(a)[0], 201)
            self.assertEqual(self.login(b, password="Incorrect"), 401)
            self.assertEqual(self.login(b), 200)
            self.assertEqual(a.call("/auth/password", "POST",
                                 {"current_password": "Incorrect", "new_password": REPLACEMENT})[0], 403)
            self.assertEqual(a.call("/auth/password", "POST",
                                 {"current_password": PASSWORD, "new_password": REPLACEMENT})[0], 200)
            self.assertEqual(b.call("/users")[0], 401)
            self.assertEqual(self.login(a), 401)
            self.assertEqual(self.login(a, password=REPLACEMENT), 200)
            with Storage(self.directory).transaction() as db:
                db.execute("UPDATE sessions SET expires_at = 1")
            self.assertEqual(a.call("/users")[0], 401)
            self.assertEqual(self.login(a, password=REPLACEMENT), 200)
            b.cookie = a.cookie
            self.assertEqual(a.call("/auth/logout", "POST")[0], 200)
            self.assertEqual(b.call("/users")[0], 401)
            for _ in range(3):
                self.assertEqual(self.login(a, password="Incorrect"), 401)
            self.assertEqual(self.login(a, password="Incorrect"), 429)

    def test_role_store_scope_deactivation_and_last_owner(self):
        with self.server() as port:
            owner, member = Client(port, self.key), Client(port, self.key)
            self.assertEqual(self.enroll(owner)[0], 201)
            owner_id = owner.call("/auth/state")[1]["user"]["id"]
            self.assertEqual(owner.call("/users/" + owner_id, "PUT",
                                       {"role": "analyst", "enabled": True, "store_ids": []})[0], 409)
            self.assertEqual(owner.call("/users/" + owner_id, "PUT",
                                       {"role": "owner", "enabled": False, "store_ids": []})[0], 409)
            stores = []
            for name in ["East", "West"]:
                status, result, _ = owner.call("/stores", "POST", {"code": name, "name": name})
                self.assertEqual(status, 201)
                stores.append(result["id"])
            self.assertEqual(owner.call("/stores/" + stores[1])[0], 200)
            for role in ["manager", "staff", "analyst"]:
                status, result, _ = owner.call("/users", "POST", {
                    "username": role, "password": PASSWORD, "role": role, "store_ids": stores[:1]})
                self.assertEqual(status, 201)
                uid = result["id"]
                self.assertEqual(self.login(member, role), 200)
                self.assertEqual(member.call("/stores/" + stores[0])[0], 200)
                self.assertEqual(member.call("/stores/" + stores[1])[0], 403)
                self.assertEqual([item["id"] for item in member.call("/stores")[1]], stores[:1])
                self.assertEqual(member.call("/users")[0], 403)
                self.assertEqual(member.call("/users/" + uid, "PUT",
                                             {"role": "owner", "enabled": True, "store_ids": []})[0], 403)
                self.assertEqual(member.call("/stores", "POST", {"code": "Other", "name": "Other"})[0], 403)
                self.assertEqual(owner.call("/users/" + uid, "PUT",
                                            {"role": role, "enabled": False, "store_ids": stores[:1]})[0], 200)
                self.assertEqual(member.call("/stores")[0], 401)
                self.assertEqual(self.login(member, role), 401)
                self.assertEqual(owner.call("/users/" + uid, "PUT",
                                            {"role": role, "enabled": True, "store_ids": stores[:1]})[0], 200)
                self.assertEqual(self.login(member, role), 200)
                state = member.call("/auth/state")[1]["user"]
                identity = Principal(uid, role, tuple(state["roles"]), tuple(state["permissions"]), tuple(state["store_ids"]))
                if role == "manager":
                    identity.require("inventory.write", stores[0])
                else:
                    with self.assertRaises(HTTPException):
                        identity.require("inventory.write", stores[0])
                if role == "analyst":
                    with self.assertRaises(HTTPException):
                        identity.require("retail.write", stores[0])
