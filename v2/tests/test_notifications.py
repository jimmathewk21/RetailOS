import base64
import json
import os
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from ssl import CERT_REQUIRED
from urllib.parse import parse_qs

import test_intelligence
from backend.notification_provider import Outcome, Twilio, phone_number
from backend.notifications import Notifications
from test_foundation import running


ACCOUNT = "AC" + "a" * 32
KEY = "SK" + "b" * 32
SID = "SM" + "c" * 32
TEMPLATE = "HX" + "d" * 32
SECRET = "fictionalKeyForMockOnly"
PHONE = "+12025550101"
PATH = "/whatsapp"


class Response:
    def __init__(self, status=201, payload=None):
        self.status = status
        self.payload = {"sid": SID, "status": "queued"} if payload is None else payload

    def read(self, limit):
        return json.dumps(self.payload).encode()[:limit]

    def getheader(self, name, default):
        return "45" if name == "Retry-After" else default


class ProviderTests(unittest.TestCase):
    def test_provider_uses_approved_templates_and_safe_outcomes(self):
        responses = iter([Response(), Response(429), Response(401, {"message": SECRET}), Response(503),
                          TimeoutError(), Response(201, {}), Response(200, {"sid": SID, "status": "delivered"})])
        requests = []
        closed = []

        class Connection:
            def __init__(self, host, port, timeout, context):
                self.destination = host, port, timeout, context.verify_mode, context.check_hostname

            def request(self, method, path, body, headers):
                requests.append((self.destination, method, path, body, headers))

            def getresponse(self):
                response = next(responses)
                if isinstance(response, Exception):
                    raise response
                return response

            def close(self):
                closed.append(True)

        provider = Twilio({"account": ACCOUNT, "key": KEY, "secret": SECRET, "template": TEMPLATE, "sender": "+12025550102"},
                          connection=Connection)
        outcomes = [provider.send(PHONE, "Critical stock", "SHOP") for _ in range(6)]
        self.assertEqual(outcomes[0], Outcome("provider_accepted", SID))
        self.assertEqual(outcomes[1], Outcome("retry", reason="Provider rate limit", retry_after=45))
        self.assertEqual(outcomes[2], Outcome("failed", reason="Provider rejected the request (HTTP 401)"))
        self.assertTrue(all(outcome.status == "delivery_unknown" for outcome in outcomes[3:]))
        self.assertEqual(provider.lookup(SID), Outcome("delivered", SID))
        self.assertEqual(len(closed), 7)
        destination, method, endpoint, body, headers = requests[0]
        self.assertEqual(destination, ("api.twilio.com", 443, 4, CERT_REQUIRED, True))
        self.assertEqual((method, endpoint), ("POST", f"/2010-04-01/Accounts/{ACCOUNT}/Messages.json"))
        self.assertEqual(headers["Authorization"], "Basic " + base64.b64encode(f"{KEY}:{SECRET}".encode()).decode())
        self.assertEqual(parse_qs(body), {"From": ["whatsapp:+12025550102"], "To": ["whatsapp:" + PHONE],
                                        "ContentSid": [TEMPLATE],
                                        "ContentVariables": [json.dumps({"1": "Critical stock", "2": "SHOP"})]})
        self.assertEqual(phone_number("+1 (202) 555-0101"), PHONE)
        with self.assertRaises(ValueError):
            phone_number("02025550101")


@unittest.skipUnless(os.name == "nt", "Recipient vault qualification requires Windows")
class NotificationTests(unittest.TestCase):
    setUp = test_intelligence.IntelligenceTests.setUp
    call = test_intelligence.IntelligenceTests.call
    fixture = test_intelligence.IntelligenceTests.fixture
    login = test_intelligence.IntelligenceTests.login
    member = test_intelligence.IntelligenceTests.member
    evaluate = test_intelligence.IntelligenceTests.evaluate

    def use_recipient(self, actor, recipient, user_id, stores, *, phone=PHONE, confirm=True):
        self.call(recipient, PATH + "/preferences", "PUT", {"phone": phone, "consent": True, "categories": ["low_stock"]})
        for candidate in self.call(actor, PATH)["recipients"]:
            if candidate["user_id"] == user_id:
                break
        self.call(actor, PATH + f"/recipients/{user_id}", "PUT",
                  {"stores": stores, "categories": ["low_stock"], "min_severity": 2, "enabled": True})
        if confirm:
            self.call(actor, PATH + f"/recipients/{user_id}/verify", "POST",
                      {"method": "in_person", "verified_phone": phone, "recipient_revision": candidate["revision"]})

    def test_default_consent_scope_optout_and_simulation(self):
        with running(self.directory, RETAILOS_DESKTOP_KEY=self.key) as port:
            owner, stores = self.fixture(port)
            summary = self.call(owner, PATH)
            self.assertEqual(summary["policy"]["provider"], "simulate")
            self.assertFalse(summary["ready_for_live"])
            sample = self.call(owner, PATH + "/simulate", "POST", {"store_id": stores[0]})
            self.assertEqual(sample["status"], "simulated")
            self.assertEqual(sample, self.call(owner, PATH + "/simulate", "POST", {"store_id": stores[0]}))
            manager = self.member(owner, port, "manager", "manager", stores[0])
            account = next(row["id"] for row in summary["accounts"] if row["username"] == "owner")
            uid = next(row["id"] for row in self.call(owner, PATH)["accounts"] if row["username"] == "manager")
            self.call(manager, PATH + "/policy", "PUT", {"enabled": True, "provider": "simulate"}, 403)
            self.call(owner, PATH + "/policy", "PUT", {"enabled": True, "provider": "twilio", "authorize_live": True}, 409)
            self.use_recipient(owner, owner, account, [stores[1]], phone="+12025550102")
            self.use_recipient(owner, manager, uid, [stores[0]], confirm=False)
            config = next(row for row in self.call(owner, PATH)["recipients"] if row["user_id"] == uid)
            self.call(owner, PATH + f"/recipients/{uid}/verify", "POST", {
                "method": "in_person", "verified_phone": "+12025560101", "recipient_revision": config["revision"],
            }, 409)
            with self.storage.read() as db:
                ciphertext = db.execute("SELECT phone FROM whatsapp_recipients WHERE user_id=?", (uid,)).fetchone()[0]
            self.assertNotIn(PHONE.encode(), ciphertext)
            self.assertNotIn(PHONE, json.dumps(self.call(owner, PATH)))
            self.call(owner, PATH + f"/recipients/{uid}", "PUT",
                      {"stores": [stores[1]], "categories": ["low_stock"], "enabled": True, "min_severity": 1}, 403)
            self.call(manager, PATH + "?store=" + stores[1], expected=403)
            self.call(manager, PATH + "/" + sample["id"], expected=404)
            self.evaluate(owner)
            self.call(owner, PATH + "/policy", "PUT", {"enabled": True, "provider": "simulate"})
            worker = Notifications(self.storage)
            worker.tick()
            self.assertEqual(self.call(manager, PATH)["history"], [])
            self.assertEqual(len([row for row in self.call(owner, PATH)["history"] if row["category"] == "low_stock"]), 1)
            self.use_recipient(owner, manager, uid, [stores[0]])
            worker.tick()
            worker.tick()
            history = self.call(manager, PATH)["history"]
            self.assertEqual(len(history), 1)
            self.assertEqual((history[0]["status"], history[0]["attempts"]), ("simulated", 1))
            self.call(manager, PATH + "/preferences", "PUT", {"consent": False})
            worker.tick()
            self.assertFalse(self.call(manager, PATH)["recipient"]["consent_at"])
            self.call(owner, PATH + "/stop", "POST")
            self.assertTrue(self.call(owner, PATH)["policy"]["stopped"])

    def test_retries_ambiguous_recovery_and_eligibility(self):
        class Fake:
            def __init__(self):
                self.plan = iter([Outcome("retry", reason="Provider rate limit", retry_after=45),
                                  Outcome("delivery_unknown", reason="No response"),
                                  Outcome("failed", reason="Rejected"), Outcome("provider_accepted", SID)])
                self.sent = []
                self.entered = threading.Event()
                self.release = threading.Event()

            def send(self, phone, category, store):
                self.sent.append((phone, category, store))
                if len(self.sent) == 1:
                    self.entered.set()
                    self.release.wait(5)
                return next(self.plan)

        with running(self.directory, RETAILOS_DESKTOP_KEY=self.key) as port:
            owner, stores = self.fixture(port)
            account = self.call(owner, PATH)["accounts"][0]["id"]
            manager = self.member(owner, port, "manager-test", "manager", stores[1])
            uid = next(row["id"] for row in self.call(owner, PATH)["accounts"] if row["username"] == "manager-test")
            self.use_recipient(owner, owner, account, stores)
            self.use_recipient(owner, manager, uid, [stores[1]], phone="+12025550103")
            self.evaluate(owner)
            provider = Fake()
            worker = Notifications(self.storage, provider=provider)
            with self.storage.transaction() as db:
                db.execute("UPDATE whatsapp_policy SET enabled=1,provider='twilio',authorized_by=?", (account,))
                db.execute("UPDATE users SET enabled=0 WHERE id=?", (uid,))
            with ThreadPoolExecutor(2) as pool:
                first = pool.submit(worker.tick)
                try:
                    self.assertTrue(provider.entered.wait(5))
                    pool.submit(worker.tick).result(timeout=5)
                finally:
                    provider.release.set()
                first.result(timeout=5)
            with self.storage.read() as db:
                retry = db.execute("SELECT id,attempts,next_retry,last_attempt FROM whatsapp_outbox WHERE reason='Provider rate limit'").fetchone()
                self.assertEqual((retry[1], retry[2] - retry[3]), (1, 45))
                self.assertEqual(db.execute("SELECT count(*) FROM whatsapp_outbox WHERE user_id=?", (uid,)).fetchone(), (0,))
            with self.storage.transaction() as db:
                db.execute("UPDATE whatsapp_outbox SET next_retry=1 WHERE id=?", (retry[0],))
            worker = Notifications(self.storage, provider=provider)
            worker.initialize()
            for _ in range(6):
                worker.tick()
            with self.storage.read() as db:
                self.assertEqual(db.execute("SELECT status,attempts FROM whatsapp_outbox WHERE id=?", (retry[0],)).fetchone(),
                                 ("delivery_unknown", 2))
                self.assertTrue(db.execute("SELECT 1 FROM whatsapp_outbox WHERE status='failed'").fetchone())
                sending = db.execute("SELECT id FROM whatsapp_outbox WHERE status='provider_accepted'").fetchone()
            with self.storage.transaction() as db:
                db.execute("UPDATE whatsapp_outbox SET status='sending' WHERE id=?", sending)
            Notifications(self.storage, provider=provider).initialize()
            self.assertEqual(len(provider.sent), 4)
            self.assertTrue(all(message[0] == PHONE for message in provider.sent))
            with self.storage.read() as db:
                self.assertEqual(db.execute("SELECT status FROM whatsapp_outbox WHERE id=?", sending).fetchone()[0], "delivery_unknown")
                self.assertEqual(db.execute("SELECT count(*) FROM whatsapp_outbox").fetchone(), (3,))

    def test_daily_limit_and_cooldown(self):
        with running(self.directory, RETAILOS_DESKTOP_KEY=self.key) as port:
            owner, stores = self.fixture(port)
            account = self.call(owner, PATH)["accounts"][0]["id"]
            self.use_recipient(owner, owner, account, stores)
            self.evaluate(owner)
            self.call(owner, PATH + "/policy", "PUT", {"provider": "simulate", "enabled": True, "daily_limit": 1})
            worker = Notifications(self.storage)
            for _ in range(4):
                worker.tick()
            history = self.call(owner, PATH)["history"]
            self.assertEqual(sum(row["status"] == "simulated" for row in history), 1)
            self.assertEqual(sum(row["reason"] == "Daily recipient limit reached" for row in history), 2)
            self.assertEqual(len(history), 3)

    def test_stale_decisions_never_enter_queue(self):
        with running(self.directory, RETAILOS_DESKTOP_KEY=self.key) as port:
            owner, stores = self.fixture(port)
            account = self.call(owner, PATH)["accounts"][0]["id"]
            self.use_recipient(owner, owner, account, stores)
            self.evaluate(owner)
            with self.storage.transaction() as db:
                db.execute("UPDATE analytical_source SET revision=revision+1")
            self.call(owner, PATH + "/policy", "PUT", {"provider": "simulate", "enabled": True})
            Notifications(self.storage).tick()
            self.assertEqual(self.call(owner, PATH)["history"], [])
