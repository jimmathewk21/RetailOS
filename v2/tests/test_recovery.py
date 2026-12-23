import io
import secrets
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from backend import storage
from backend.auth import add_user, digest, hash_password
from backend.recovery import Recovery
from backend.storage import MIGRATIONS, Storage
from backend.warehouse import Warehouse
from test_accounts import Client, PASSWORD, REPLACEMENT
from test_foundation import running


ISSUE = "/auth/recovery/issue"
RESET = "/auth/recovery/reset"
RESTORE = {"Content-Type": "application/zip", "X-RetailOS-Restore": "RESTORE"}


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)
        self.key = secrets.token_hex(32)
        self.storage = Storage(self.path)

    def server(self):
        return running(self.path, RETAILOS_DESKTOP_KEY=self.key)

    def test_stage_g_upgrade_and_one_time_password_recovery(self):
        with patch.object(storage, "MIGRATIONS", MIGRATIONS[:7]):
            self.storage.open()
            with self.storage.transaction() as db:
                owner = add_user(db, "owner", hash_password(PASSWORD))
                db.execute("INSERT INTO user_roles VALUES (?, 'owner')", (owner,))
                db.execute("INSERT INTO owner_enrollment(singleton) VALUES (1)")
            self.storage.close()
        with self.server() as port:
            a, b = Client(port, self.key), Client(port, self.key)
            login = {"username": "owner", "password": PASSWORD}
            self.assertEqual(a.call(ISSUE, "POST", {"current_password": PASSWORD})[0], 401)
            self.assertEqual(a.call(RESET, "POST", {"credential": "a" * 43, "password": REPLACEMENT})[0], 403)
            self.assertEqual(a.call("/auth/login", "POST", login)[0], 200)
            self.assertEqual(b.call("/auth/login", "POST", login)[0], 200)
            self.assertEqual(a.call(ISSUE, "POST", {"current_password": "incorrect"})[0], 403)
            old = a.call(ISSUE, "POST", {"current_password": PASSWORD})[1]["credential"]
            code = a.call(ISSUE, "POST", {"current_password": PASSWORD})[1]["credential"]
            self.assertEqual(a.call(RESET, "POST", {"credential": old, "password": REPLACEMENT})[0], 403)
            with self.storage.read() as db:
                self.assertEqual(db.execute("SELECT token_hash FROM owner_recovery").fetchone(), (digest(code),))
            with ThreadPoolExecutor(2) as pool:
                result = list(pool.map(
                    lambda _: Client(port, self.key).call(RESET, "POST", {"credential": code, "password": REPLACEMENT})[0],
                    range(2)))
            self.assertEqual(sorted(result), [200, 403])
            self.assertEqual(a.call("/users")[0], 401)
            self.assertEqual(b.call("/users")[0], 401)
            self.assertEqual(a.call("/auth/login", "POST", login)[0], 401)
            self.assertEqual(a.call("/auth/login", "POST", {**login, "password": REPLACEMENT})[0], 200)
            with self.storage.read() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM owner_recovery").fetchone(), (0,))
                self.assertEqual(db.execute("SELECT count(*) FROM audit_events WHERE action='owner.recovered'").fetchone(), (1,))

    def test_restore_rejects_invalid_archives_and_supports_cancellation(self):
        with self.server() as port:
            client = Client(port, self.key)
            self.assertEqual(client.raw("/workspace/backup")[0], 401)
            self.assertEqual(client.call("/auth/enroll", "POST", {"username": "owner", "password": PASSWORD})[0], 201)
            status, body, headers = client.raw("/workspace/backup")
            self.assertEqual(status, 200)
            self.assertEqual(headers["content-type"], "application/zip")
            self.assertEqual(headers["x-content-type-options"], "nosniff")
            self.assertIn("frame-ancestors 'none'", headers["content-security-policy"])
            self.assertEqual(client.raw("/workspace/backup", headers={"Host": "example.invalid"})[0], 400)
            self.assertEqual(client.raw("/workspace/restore", "POST", body,
                                        headers={"Content-Type": "application/zip"})[0], 422)
            self.assertEqual(client.raw("/workspace/restore", "POST", body,
                                        headers=RESTORE, origin="https://example.invalid")[0], 403)
            malicious = io.BytesIO()
            with zipfile.ZipFile(malicious, "w") as archive:
                archive.writestr("../operations.sqlite3", "invalid")
                archive.writestr("manifest.json", "{}")
            self.assertEqual(client.raw("/workspace/restore", "POST", malicious.getvalue(), headers=RESTORE)[0], 422)
            corrupt = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(body)) as original, zipfile.ZipFile(corrupt, "w") as archive:
                archive.writestr("manifest.json", original.read("manifest.json"))
                data = original.read("operations.sqlite3")
                archive.writestr("operations.sqlite3", data[:-1] + bytes([data[-1] ^ 1]))
            self.assertEqual(client.raw("/workspace/restore", "POST", corrupt.getvalue(), headers=RESTORE)[0], 422)
            self.assertFalse(client.call("/workspace/restore")[1]["pending"])
            self.assertEqual(client.raw("/workspace/restore", "POST", body, headers=RESTORE)[0], 202)
            self.assertEqual(client.raw("/workspace/restore", "POST", body, headers=RESTORE)[0], 409)
            self.assertEqual(client.raw("/workspace/restore", "DELETE")[0], 204)
            self.assertFalse(client.call("/workspace/restore")[1]["pending"])

    def test_publication_failure_reverts_to_safety_backup(self):
        with self.server() as port:
            client = Client(port, self.key)
            self.assertEqual(client.call("/auth/enroll", "POST", {"username": "owner", "password": PASSWORD})[0], 201)
            status, archive, _ = client.raw("/workspace/backup")
            self.assertEqual(status, 200)
            self.assertEqual(client.call("/stores", "POST", {"code": "SAFE", "name": "Retain on failure"})[0], 201)
            self.assertEqual(client.raw("/workspace/restore", "POST", archive, headers=RESTORE)[0], 202)
        self.storage.open()
        try:
            warehouse = Warehouse(self.storage)
            recovery = Recovery(self.storage)
            with patch.object(warehouse, "publish", side_effect=RuntimeError("synthetic rebuild failure")):
                recovery.apply(warehouse)
            self.assertTrue(recovery.failed)
            with self.storage.read() as db:
                self.assertEqual(db.execute("SELECT name FROM stores WHERE code='SAFE'").fetchone(),
                                 ("Retain on failure",))
                self.assertEqual(db.execute("SELECT count(*) FROM sessions").fetchone(), (0,))
            self.assertEqual(len(list(self.path.glob("pre-restore-*.zip"))), 1)
        finally:
            self.storage.close()
