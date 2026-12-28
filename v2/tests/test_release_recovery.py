import secrets
import tempfile
import unittest
from pathlib import Path

from test_accounts import Client, PASSWORD
from test_foundation import running
from test_recovery import RESTORE


class ReleaseRecoveryTests(unittest.TestCase):
    def test_notification_history_persists_without_reauthorizing_dispatch(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            key = secrets.token_hex(32)
            with running(workspace, RETAILOS_DESKTOP_KEY=key) as port:
                owner = Client(port, key)
                credentials = {"username": "preview-fixture-owner", "password": PASSWORD}
                self.assertEqual(owner.call("/auth/enroll", "POST", credentials)[0], 201)
                status, store, _ = owner.call("/stores", "POST", {"name": "Fixture", "code": "FIXTURE"})
                self.assertEqual(status, 201)
                status, sample, _ = owner.call("/whatsapp/simulate", "POST", {"store_id": store["id"]})
                self.assertEqual(status, 200)
                self.assertEqual(owner.call("/whatsapp/policy", "PUT", {"provider": "simulate", "enabled": True})[0], 200)
                status, archive, _ = owner.raw("/workspace/backup")
                self.assertEqual(status, 200)
                self.assertEqual(owner.raw("/workspace/restore", "POST", archive, headers=RESTORE)[0], 202)
            with running(workspace, RETAILOS_DESKTOP_KEY=key) as port:
                owner = Client(port, key)
                self.assertEqual(owner.call("/auth/login", "POST", credentials)[0], 200)
                status, report, _ = owner.call("/whatsapp")
                self.assertEqual(status, 200)
                self.assertEqual([row["id"] for row in report["history"]], [sample["id"]])
                self.assertEqual(report["history"][0]["status"], "simulated")
                self.assertEqual((report["policy"]["provider"], report["policy"]["enabled"],
                                  report["policy"]["stopped"]), ("simulate", 0, 1))
