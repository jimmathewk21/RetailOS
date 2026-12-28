import asyncio
import json
import logging
import os
import threading
import time
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, field_validator

from .accounts import Input, StoreId
from .auth import audit, principal
from .catalog import owner, rows
from .decision_rules import one
from .device_vault import dpapi
from .notification_events import LABELS, candidates
from .notification_provider import Outcome, Simulated, Twilio, phone_number, provider_vault


log = logging.getLogger("retailos")
Category = Literal["low_stock", "stockout", "approval", "excess", "anomaly", "sync", "failure"]
Categories = Annotated[list[Category], Field(max_length=7)]
Severity = Annotated[int, Field(ge=1, le=3)]
MAX_PENDING = 250
MAX_ATTEMPTS = 3
EXPIRY = 900


class Preferences(Input):
    phone: Annotated[str, Field(min_length=2, max_length=40)] | None = None
    consent: bool
    categories: Categories = Field(default_factory=list)
    min_severity: Severity = 2

    @field_validator("phone")
    @classmethod
    def normalize(cls, value):
        return phone_number(value) if value is not None else None


class Routing(Input):
    stores: Annotated[list[StoreId], Field(max_length=50)]
    categories: Categories
    min_severity: Severity
    enabled: bool


class Verification(Input):
    method: Literal["in_person", "independent_callback"]
    verified_phone: Annotated[str, Field(min_length=2, max_length=40)]
    recipient_revision: StoreId

    @field_validator("verified_phone")
    @classmethod
    def normalize(cls, value):
        return phone_number(value)


class Policy(Input):
    enabled: bool
    provider: Literal["simulate", "twilio"]
    stopped: bool = False
    cooldown: Annotated[int, Field(ge=1, le=1440)] = 30
    daily_limit: Annotated[int, Field(ge=1, le=25)] = 5
    authorize_live: bool = False


class Sample(Input):
    store_id: StoreId


def authorized(db, user, store=None):
    roles = db.execute("""SELECT r.role_id FROM user_roles r JOIN users u ON u.id=r.user_id
        WHERE u.enabled=1 AND r.user_id=? AND r.role_id IN ('owner','manager')""", (user,)).fetchall()
    return ("owner",) in roles or (("manager",) in roles and (store is None or db.execute(
        "SELECT 1 FROM user_stores WHERE user_id=? AND store_id=?", (user, store)).fetchone() is not None))


def matches(db, recipient, store, category, severity):
    return (recipient["enabled"] and recipient["consent_at"] is not None and recipient["verified_at"] is not None
            and authorized(db, recipient["user_id"], store)
            and store in json.loads(recipient["stores"])
            and category in json.loads(recipient["categories"]) and category in json.loads(recipient["preferences"])
            and severity >= max(recipient["min_severity"], recipient["preferred_severity"]))


def organization(db):
    row = db.execute("SELECT organization_id FROM network_runtime WHERE mode='master'").fetchone()
    return row[0] if row else db.execute("SELECT id FROM analytical_source").fetchone()[0]


def state(db, notification, status, at, reason=None, *, sid=None, delay=0):
    db.execute("""UPDATE whatsapp_outbox SET status=?,reason=?,next_retry=?,provider_sid=coalesce(?,provider_sid)
                  WHERE id=?""", (status, reason, at + delay, sid, notification))
    db.execute("INSERT INTO whatsapp_history(notification_id,at,status,reason) VALUES (?,?,?,?)",
               (notification, at, status, reason))


def invalidate_after_restore(db):
    db.execute("UPDATE whatsapp_policy SET enabled=0,provider='simulate',stopped=1,authorized_by=NULL")
    db.execute("UPDATE whatsapp_recipients SET consent_at=NULL,verified_at=NULL,verified_by=NULL,enabled=0")
    for notification, status in db.execute("SELECT id,status FROM whatsapp_outbox WHERE status IN ('queued','sending')").fetchall():
        state(db, notification, "cancelled" if status == "queued" else "delivery_unknown",
              int(time.time()), "Restored workspace requires renewed authorization")


class Notifications:
    def __init__(self, storage, *, network=False, provider=None):
        self.storage = storage
        self.network = network
        self.guard = threading.Lock()
        self.simulated = Simulated()
        self.twilio = provider
        if provider is None and os.environ.get("RETAILOS_WHATSAPP_LIVE") == "1":
            try:
                config = provider_vault(storage.directory).load()
                if config:
                    self.twilio = Twilio(config)
            except (OSError, ValueError, KeyError, TypeError):
                log.warning("whatsapp.credentials_unavailable")

    def initialize(self):
        with self.storage.transaction() as db:
            for identifier, in db.execute("SELECT id FROM whatsapp_outbox WHERE status='sending'").fetchall():
                state(db, identifier, "delivery_unknown", int(time.time()), "Stopped before provider outcome was recorded")

    @staticmethod
    def enqueue(db, notice, recipient, org, provider, at, cooldown):
        if cooldown and db.execute("""SELECT 1 FROM whatsapp_outbox WHERE user_id=? AND store_id=?
              AND category=? AND provider=? AND created_at>?
              AND status<>'cancelled'
              LIMIT 1""", (recipient["user_id"], notice.store, notice.category, provider, at - cooldown * 60)).fetchone():
            return 0
        identifier = uuid4().hex
        count = db.execute("""INSERT INTO whatsapp_outbox(id,event_key,source_id,organization_id,user_id,store_id,
              category,severity,recipient_revision,provider,status,created_at,expires_at,next_retry)
              VALUES (?,?,?,?,?,?,?,?,?,?,'queued',?,?,?)
              ON CONFLICT(organization_id,event_key,user_id,provider) DO NOTHING""",
              (identifier, notice.key, notice.source, org, recipient["user_id"], notice.store, notice.category,
               notice.severity, recipient["revision"], provider, at, at + EXPIRY, at)).rowcount
        if count:
            state(db, identifier, "queued", at)
        return count

    def collect(self, db, policy, at):
        org = organization(db)
        if org.startswith("synthetic:"):
            return {}
        notices = {notice.key: notice for notice in candidates(db, at, self.network)}
        recipients = rows(db.execute("""SELECT * FROM whatsapp_recipients
            WHERE enabled=1 AND consent_at IS NOT NULL AND verified_at IS NOT NULL ORDER BY user_id LIMIT 100"""))
        remaining = MAX_PENDING - db.execute("SELECT count(*) FROM whatsapp_outbox WHERE status='queued'").fetchone()[0]
        remaining = min(24, remaining)
        for notice in notices.values():
            for recipient in recipients:
                if remaining <= 0:
                    return notices
                if matches(db, recipient, notice.store, notice.category, notice.severity):
                    remaining -= self.enqueue(db, notice, recipient, org, policy["provider"], at, policy["cooldown"])
        return notices

    def claim(self, db, policy, notices, at):
        org = organization(db)
        pending = rows(db.execute("""SELECT * FROM whatsapp_outbox WHERE status='queued' AND next_retry<=?
                                     ORDER BY next_retry,id LIMIT 8""", (at,)))
        for item in pending:
            rid = item["id"]
            recipient = one(db, "SELECT * FROM whatsapp_recipients WHERE user_id=?", (item["user_id"],))
            if (item["organization_id"] != org or item["provider"] != policy["provider"] or at >= item["expires_at"]
                    or item["event_key"] not in notices or not recipient or recipient["revision"] != item["recipient_revision"]
                    or not matches(db, recipient, item["store_id"], item["category"], item["severity"])):
                state(db, rid, "suppressed", at, "Consent, scope, configuration or evidence is no longer current")
                continue
            usage = db.execute("""SELECT count(*) FROM whatsapp_outbox
                WHERE id<>? AND user_id=? AND provider=? AND last_attempt>=?""",
                (rid, item["user_id"], item["provider"], at - at % 86400)).fetchone()[0]
            if usage >= policy["daily_limit"]:
                state(db, rid, "suppressed", at, "Daily recipient limit reached")
                continue
            if db.execute("""SELECT 1 FROM whatsapp_outbox WHERE id<>? AND user_id=? AND store_id=?
                  AND category=? AND provider=? AND last_attempt>? LIMIT 1""",
                          (rid, item["user_id"], item["store_id"], item["category"], item["provider"],
                           at - policy["cooldown"] * 60)).fetchone():
                state(db, rid, "suppressed", at, "Recipient cooldown is active")
                continue
            store = db.execute("SELECT code FROM stores WHERE id=? AND active=1", (item["store_id"],)).fetchone()
            if not store:
                state(db, rid, "suppressed", at, "Store is inactive")
                continue
            db.execute("UPDATE whatsapp_outbox SET attempts=attempts+1,last_attempt=? WHERE id=?", (at, rid))
            state(db, rid, "sending", at)
            return item, recipient["phone"], store[0]
        return None

    def tick(self):
        if not self.guard.acquire(blocking=False):
            return
        try:
            at = int(time.time())
            with self.storage.transaction() as db:
                policy = one(db, "SELECT * FROM whatsapp_policy")
                if not policy["enabled"] or policy["stopped"]:
                    return
                provider = self.simulated
                if policy["provider"] == "twilio":
                    live_owner = db.execute("""SELECT 1 FROM users u JOIN user_roles r ON r.user_id=u.id
                        WHERE u.id=? AND u.enabled=1 AND r.role_id='owner'""", (policy["authorized_by"],)).fetchone()
                    if not self.twilio or not live_owner:
                        return
                    provider = self.twilio
                notices = self.collect(db, policy, at)
                claimed = self.claim(db, policy, notices, at)
            if claimed is None:
                return
            item, protected, store = claimed
            try:
                phone = dpapi(protected, protect=False).decode("ascii") if item["provider"] == "twilio" else None
            except (ValueError, OSError):
                result = Outcome("failed", reason="Recipient number could not be unlocked")
            else:
                try:
                    result = provider.send(phone, LABELS[item["category"]], store)
                except Exception:
                    result = Outcome("delivery_unknown", reason="Provider outcome could not be established")
            at = int(time.time())
            with self.storage.transaction() as db:
                if result.status == "retry":
                    delay = max(20 * 2 ** item["attempts"], result.retry_after)
                    retry = item["attempts"] + 1 < MAX_ATTEMPTS and at + delay < item["expires_at"]
                    state(db, item["id"], "queued" if retry else "failed", at,
                          result.reason if retry else "Provider rate-limit retry budget exhausted", delay=delay if retry else 0)
                else:
                    state(db, item["id"], result.status, at, result.reason, sid=result.sid)
        finally:
            self.guard.release()

    async def loop(self, stopped):
        while not stopped.is_set():
            try:
                await asyncio.to_thread(self.tick)
            except Exception as exc:
                log.warning("whatsapp.worker_deferred kind=%s", type(exc).__name__)
            try:
                await asyncio.wait_for(stopped.wait(), 4)
            except TimeoutError:
                continue


def safe_recipient(entry):
    if not entry:
        return None
    return {**{key: entry[key] for key in ("user_id", "revision", "suffix", "consent_at", "verified_at",
                                          "enabled", "min_severity", "preferred_severity")},
            **{key: json.loads(entry[key]) for key in ("stores", "categories", "preferences")}}


def notifications_router(storage, worker):
    router = APIRouter(prefix="/api/whatsapp")

    @router.get("")
    def overview(request: Request, store: StoreId | None = None):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require("notifications.read", store)
            own = "owner" in actor.roles
            policy = one(db, "SELECT enabled,provider,stopped,cooldown,daily_limit FROM whatsapp_policy")
            history = rows(db.execute("""SELECT o.id,o.user_id,u.username,s.name AS store,o.category,o.severity,
                o.provider,o.status,o.attempts,o.next_retry,o.created_at,o.reason,o.provider_sid
                FROM whatsapp_outbox o JOIN stores s ON s.id=o.store_id JOIN users u ON u.id=o.user_id
                WHERE (? IS NULL OR o.store_id=?) AND (? OR (o.user_id=? AND EXISTS(SELECT 1 FROM user_stores x
                  WHERE x.user_id=? AND x.store_id=o.store_id))) ORDER BY o.rowid DESC LIMIT 100""",
                (store, store, own, actor.id, actor.id)))
            users = rows(db.execute("""SELECT u.id,u.username FROM users u JOIN user_roles r ON r.user_id=u.id
                                     WHERE u.enabled=1 AND r.role_id IN ('owner','manager') ORDER BY u.username""")) if own else []
            stores = rows(db.execute("""SELECT s.id,s.name FROM stores s WHERE s.active=1 AND
                (? OR EXISTS(SELECT 1 FROM user_stores x WHERE x.user_id=? AND x.store_id=s.id)) ORDER BY s.name""",
                                     (own, actor.id)))
            account = safe_recipient(one(db, "SELECT * FROM whatsapp_recipients WHERE user_id=?", (actor.id,)))
            recipients = [safe_recipient(row) for row in rows(db.execute("SELECT * FROM whatsapp_recipients"))] if own else []
            return {"policy": policy, "ready_for_live": worker.twilio is not None if own else None, "history": history,
                    "accounts": users, "recipient": account, "recipients": recipients, "stores": stores}

    @router.put("/preferences")
    def preferences(data: Preferences, request: Request):
        at = int(time.time())
        with storage.transaction() as db:
            actor = principal(db, request)
            actor.require("notifications.read")
            previous = one(db, "SELECT * FROM whatsapp_recipients WHERE user_id=?", (actor.id,))
            if data.phone is None and not previous:
                raise HTTPException(422, "Enter a phone number first")
            changed = data.phone is not None and (not previous or data.phone != dpapi(previous["phone"], False).decode("ascii"))
            if changed:
                protected = dpapi(data.phone.encode("ascii"), protect=True)
                db.execute("""INSERT INTO whatsapp_recipients(user_id,phone,suffix,revision) VALUES (?,?,?,?)
                    ON CONFLICT(user_id) DO UPDATE SET phone=excluded.phone,suffix=excluded.suffix,
                    revision=excluded.revision,consent_at=NULL,verified_at=NULL,verified_by=NULL""",
                           (actor.id, protected, data.phone[-4:], uuid4().hex))
            db.execute("""UPDATE whatsapp_recipients SET consent_at=CASE WHEN ? THEN coalesce(consent_at,?) END,
                       preferences=?,preferred_severity=? WHERE user_id=?""",
                       (data.consent, at, json.dumps(sorted(set(data.categories))), data.min_severity, actor.id))
            audit(db, "whatsapp.opted_in" if data.consent else "whatsapp.opted_out", actor.id, actor.id)
            if changed or not data.consent:
                for identifier, in db.execute("SELECT id FROM whatsapp_outbox WHERE user_id=? AND status='queued'",
                                              (actor.id,)).fetchall():
                    state(db, identifier, "cancelled", at, "Recipient number changed or consent was withdrawn")
        return {"status": "saved"}

    @router.put("/recipients/{user}")
    def route(user: StoreId, data: Routing, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if not authorized(db, user) or any(not authorized(db, user, store) or not db.execute(
                "SELECT 1 FROM stores WHERE id=? AND active=1", (store,)).fetchone() for store in data.stores):
                raise HTTPException(403, "Choose a recipient and Stores authorized for that account")
            if not db.execute("""UPDATE whatsapp_recipients SET enabled=?,stores=?,categories=?,min_severity=?
                               WHERE user_id=?""",
                              (data.enabled, json.dumps(sorted(set(data.stores))), json.dumps(sorted(set(data.categories))),
                               data.min_severity, user)).rowcount:
                raise HTTPException(409, "The user must enter their number and preferences first")
            audit(db, "whatsapp.routing_set", actor.id, user)
        return {"status": "saved"}

    @router.post("/recipients/{user}/verify")
    def verify(user: StoreId, data: Verification, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            current = db.execute("""SELECT phone FROM whatsapp_recipients
                WHERE user_id=? AND revision=? AND consent_at IS NOT NULL""", (user, data.recipient_revision)).fetchone()
            if not authorized(db, user) or not current or dpapi(current[0], protect=False).decode("ascii") != data.verified_phone:
                raise HTTPException(409, "Verify the current opted-in recipient independently")
            db.execute("UPDATE whatsapp_recipients SET verified_at=?,verified_by=? WHERE user_id=?",
                       (int(time.time()), actor.id, user))
            audit(db, "whatsapp.verified_" + data.method, actor.id, user)
        return {"status": "verified"}

    @router.put("/policy")
    def configure(data: Policy, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if data.enabled and data.provider == "twilio" and (not worker.twilio or not data.authorize_live):
                raise HTTPException(409, "Protected provider configuration and explicit live authorization are required")
            db.execute("""UPDATE whatsapp_policy SET enabled=?,provider=?,stopped=?,cooldown=?,daily_limit=?,authorized_by=?""",
                       (data.enabled, data.provider, data.stopped, data.cooldown, data.daily_limit,
                        actor.id if data.enabled and data.provider == "twilio" else None))
            audit(db, "whatsapp.policy_changed", actor.id)
        return {"status": "saved"}

    @router.post("/stop")
    def stop(request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            db.execute("UPDATE whatsapp_policy SET stopped=1,enabled=0,authorized_by=NULL")
            for identifier, in db.execute("SELECT id FROM whatsapp_outbox WHERE status='queued'").fetchall():
                state(db, identifier, "cancelled", int(time.time()), "Emergency stop")
            audit(db, "whatsapp.emergency_stop", actor.id)
        return {"status": "stopped"}

    @router.post("/simulate")
    def sample(data: Sample, request: Request):
        at = int(time.time())
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if not db.execute("SELECT 1 FROM stores WHERE id=? AND active=1", (data.store_id,)).fetchone():
                raise HTTPException(404, "Choose an active Store")
            org = organization(db)
            event_key = f"sample:{data.store_id}:{at // 60}"
            previous = one(db, """SELECT id FROM whatsapp_outbox WHERE organization_id=? AND event_key=?
                                AND user_id=? AND provider='simulate'""", (org, event_key, actor.id))
            if previous:
                return {**previous, "status": "simulated"}
            identifier = uuid4().hex
            db.execute("""INSERT INTO whatsapp_outbox(id,event_key,source_id,organization_id,user_id,store_id,
                          category,severity,recipient_revision,provider,status,created_at,expires_at,next_retry)
                          VALUES (?,?,?,?,?,?,'sample',1,'sample','simulate','simulated',?,?,?)""",
                       (identifier, event_key, event_key, org, actor.id, data.store_id, at, at + 60, at))
            state(db, identifier, "simulated", at, "Owner simulation only")
            audit(db, "whatsapp.test_simulated", actor.id, identifier)
        return {"id": identifier, "status": "simulated"}

    @router.get("/{identifier}")
    def detail(identifier: StoreId, request: Request):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require("notifications.read")
            item = one(db, "SELECT user_id,store_id FROM whatsapp_outbox WHERE id=?", (identifier,))
            if not item or ("owner" not in actor.roles
                            and (actor.id != item["user_id"] or not authorized(db, actor.id, item["store_id"]))):
                raise HTTPException(404, "Notification not found")
            return rows(db.execute("SELECT at,status,reason FROM whatsapp_history WHERE notification_id=? ORDER BY id",
                                   (identifier,)))

    @router.post("/{identifier}/reconcile")
    def reconcile(identifier: StoreId, request: Request):
        with storage.read() as db:
            actor = principal(db, request)
            owner(actor)
            item = one(db, """SELECT provider_sid FROM whatsapp_outbox WHERE id=? AND provider='twilio'
                            AND status IN ('provider_accepted','delivery_unknown')""", (identifier,))
        if not item or not item["provider_sid"] or not worker.twilio:
            raise HTTPException(409, "No provider message identifier is available for this notification")
        result = worker.twilio.lookup(item["provider_sid"])
        if result.status == "delivery_unknown":
            raise HTTPException(503, "Provider status remains unavailable")
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if db.execute("""SELECT 1 FROM whatsapp_outbox WHERE id=? AND status IN
                           ('provider_accepted','delivery_unknown') AND provider_sid=?""",
                          (identifier, item["provider_sid"])).fetchone():
                state(db, identifier, result.status, int(time.time()), result.reason)
                audit(db, "whatsapp.reconciled", actor.id, identifier)
        return {"status": result.status}

    return router
