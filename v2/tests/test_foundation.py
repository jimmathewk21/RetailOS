import http.client
import json
import os
import queue
import signal
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from backend import storage
from backend.auth import enrolled
from backend.config import Settings
from backend.owner_setup import FILENAME, write_verifier
from backend.storage import MIGRATIONS, Storage


ROOT = Path(__file__).resolve().parents[1]
SETUP_SECRET = secrets.token_urlsafe(32)


@contextmanager
def running(directory, *, provision=True, **overrides):
    mode = overrides.get('RETAILOS_MODE', 'standalone')
    if provision and mode != 'store' and not (directory / FILENAME).exists():
        database = directory / 'operations.sqlite3'
        needs_setup = True
        if database.exists():
            with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
                needs_setup = not enrolled(db)
        if needs_setup:
            directory.mkdir(parents=True, exist_ok=True)
            write_verifier(directory, mode, SETUP_SECRET)
    env = {**os.environ, "RETAILOS_DATA_DIR": str(directory), "RETAILOS_PORT": "0", **overrides}
    with subprocess.Popen([sys.executable, "-m", "backend", "--managed"], cwd=ROOT,
                          env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True) as child:
        messages = queue.Queue()
        threading.Thread(target=lambda: messages.put(child.stdout.readline()), daemon=True).start()
        try:
            address = json.loads(messages.get(timeout=25))
            assert address["event"] == "listening"
            yield address["port"]
        finally:
            child.stdin.close()
            try:
                code = child.wait(10)
            except subprocess.TimeoutExpired:
                child.kill()
                raise
            if code:
                raise RuntimeError(f"Backend exited with code {code}")


def get(port, path):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, json.load(response)


class FoundationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def test_configuration(self):
        with patch.dict(os.environ, {"RETAILOS_DATA_DIR": str(self.directory), "RETAILOS_PORT": "0"}):
            self.assertEqual(Settings.from_env(), Settings(self.directory))
        for directory, port in [("relative", "0"), (str(self.directory), "-1"),
                                (str(self.directory), "65536"), (str(self.directory), "invalid")]:
            with self.subTest(directory=directory, port=port), self.assertRaises(ValueError):
                with patch.dict(os.environ, {"RETAILOS_DATA_DIR": directory, "RETAILOS_PORT": port}):
                    Settings.from_env()

    def test_migration_retry_and_transaction_rollback(self):
        db = Storage(self.directory)
        self.addCleanup(db.close)
        with patch.object(storage, "MIGRATIONS", MIGRATIONS + (("INVALID SQL",),)):
            with self.assertRaises(sqlite3.OperationalError):
                db.open()
        with closing(sqlite3.connect(db.operational)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0], 0)
        db.open()
        with self.assertRaises(sqlite3.IntegrityError), db.transaction() as conn:
            conn.execute("INSERT INTO roles VALUES ('operator')")
            conn.execute("INSERT INTO user_roles VALUES ('missing-user', 'operator')")
        with db.transaction() as conn:
            self.assertIsNone(conn.execute("SELECT id FROM roles WHERE id = 'operator'").fetchone())
            conn.execute("INSERT INTO roles VALUES ('operator')")
        db.close()
        db.open()
        with db.transaction() as conn:
            self.assertEqual(conn.execute("SELECT id FROM roles WHERE id = 'operator'").fetchone(), ("operator",))
            self.assertEqual(conn.execute("SELECT count(*) FROM users").fetchone()[0], 0)

    def test_newer_schema_is_preserved(self):
        db = Storage(self.directory)
        with closing(sqlite3.connect(db.operational)) as conn:
            conn.execute("PRAGMA user_version = 99")
        with self.assertRaisesRegex(RuntimeError, "newer"):
            db.open()
        with closing(sqlite3.connect(db.operational)) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 99)

    def test_unclean_backend_exit_reopens_committed_workspace(self):
        key = "synthetic-abrupt-exit-desktop-key-" * 2
        write_verifier(self.directory, 'standalone', SETUP_SECRET)
        env = dict(os.environ, RETAILOS_DATA_DIR=str(self.directory), RETAILOS_PORT="0", RETAILOS_DESKTOP_KEY=key)
        with subprocess.Popen([sys.executable, "-m", "backend", "--managed"], cwd=ROOT,
                              env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
            messages = queue.Queue()
            threading.Thread(target=lambda: messages.put(child.stdout.readline()), daemon=True).start()
            server_pid = None
            try:
                address = json.loads(messages.get(timeout=25))
                self.assertEqual(address["event"], "listening")
                port, server_pid = address["port"], address["pid"]
                with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=4)) as conn:
                    conn.request("POST", "/api/auth/enroll",
                                 json.dumps({"username": "owner", "password": "Synthetic recovery password!",
                                             "setup_secret": SETUP_SECRET}),
                                 {"X-RetailOS-Desktop": key, "Origin": f"http://127.0.0.1:{port}",
                                  "Content-Type": "application/json"})
                    self.assertEqual(conn.getresponse().status, 201)
            finally:
                if server_pid is None:
                    child.kill()
                else:
                    os.kill(server_pid, signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
                child.wait(timeout=10)
        with self.assertRaises(OSError):
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                self.fail("Stopped backend still accepts connections")
        with running(self.directory, RETAILOS_DESKTOP_KEY=key):
            with Storage(self.directory).read() as db:
                self.assertEqual(db.execute("SELECT username FROM users").fetchone(), ("owner",))
                self.assertEqual(db.execute("SELECT count(*) FROM owner_enrollment").fetchone(), (1,))

    def test_analytical_publication_and_process_ownership(self):
        db = Storage(self.directory)
        db.open()
        self.addCleanup(db.close)
        with db.publication() as writer:
            writer.execute("CREATE TABLE fixture AS SELECT 4 AS units")
        with self.assertRaises(ValueError), db.publication() as writer:
            writer.execute("UPDATE fixture SET units = 9")
            raise ValueError("cancel synthetic publication")
        contender = subprocess.run(
            [sys.executable, "-m", "backend"], cwd=ROOT, timeout=20, capture_output=True,
            env=dict(os.environ, RETAILOS_DATA_DIR=str(self.directory), RETAILOS_PORT="0"),
        )
        self.assertNotEqual(contender.returncode, 0)
        self.assertNotIn(b'"listening"', contender.stdout)
        db.close()
        db.open()
        with db.publication() as writer:
            self.assertEqual(writer.execute("SELECT units FROM fixture").fetchone(), (4,))

    def test_server_lifecycle_and_degraded_readiness(self):
        with running(self.directory) as port:
            self.assertEqual(get(port, "/api/health"), (200, {"status": "alive"}))
            self.assertEqual(get(port, "/api/ready"), (200, {"status": "ready", "schema_version": len(MIGRATIONS)}))
            status, body = get(port, "/unknown")
            self.assertEqual((status, body["error"]["code"]), (404, "http_404"))
            with closing(sqlite3.connect(self.directory / "operations.sqlite3")) as conn:
                conn.execute("INSERT INTO roles VALUES ('test-role')")
                conn.commit()
        with socket.socket() as probe:
            self.assertNotEqual(probe.connect_ex(("127.0.0.1", port)), 0)
        with running(self.directory) as port:
            with closing(sqlite3.connect(self.directory / "operations.sqlite3")) as conn:
                self.assertEqual(conn.execute("SELECT id FROM roles WHERE id = 'test-role'").fetchone(), ("test-role",))
                conn.execute("PRAGMA user_version = 99")
            self.assertEqual(get(port, "/api/health")[0], 200)
            status, body = get(port, "/api/ready")
            self.assertEqual((status, body["error"]["code"]), (503, "storage_unavailable"))


if __name__ == "__main__":
    unittest.main()
