import asyncio
import json
import ssl
import threading
import time

from fastapi import HTTPException, Request

from .auth import audit, principal
from .catalog import create_product, rows
from .inventory import event, movement
from .network_client import RemoteError
from .sync_contract import BATCH, MAX_CATALOG_RESPONSE, Catalog, canonical, payload_digest, stable_id, utc_stamp


def queue(db, event_id, kind, transaction_id, occurred_at, payload, revision=None):
    if db.execute("SELECT 1 FROM sync_outbox WHERE event_id=?", (event_id,)).fetchone():
        return
    org, store, device = db.execute("SELECT organization_id,store_id,device_id FROM network_assignment").fetchone()
    sequence = db.execute("SELECT coalesce(max(sequence),0)+1 FROM sync_outbox").fetchone()[0]
    revision = revision or db.execute("SELECT catalog_revision FROM sync_state").fetchone()[0]
    envelope = {
        "protocol_version": 1, "schema_version": 1, "event_id": event_id, "organization_id": org,
        "store_id": store, "device_id": device, "device_sequence": sequence, "event_type": kind,
        "transaction_id": transaction_id, "occurred_at": occurred_at, "catalog_revision": revision,
        "payload": payload, "payload_sha256": payload_digest(payload),
    }
    db.execute("INSERT INTO sync_outbox(sequence,event_id,envelope) VALUES (?,?,?)",
               (sequence, event_id, canonical(envelope)))


def queue_sale(db, identifier):
    eid, stamp = db.execute("SELECT id,recorded_at FROM retail_events WHERE order_id=? AND kind='order.posted'",
                            (identifier,)).fetchone()
    payment = rows(db.execute("SELECT method,tendered_minor,reference,amount_minor FROM order_payments WHERE order_id=?",
                              (identifier,)))[0]
    total = payment.pop("amount_minor")
    payment["externally_confirmed"] = payment["method"] != "cash"
    items = rows(db.execute("""SELECT product_id,quantity,price_minor,cost_minor FROM order_items
                               WHERE order_id=? ORDER BY product_id""", (identifier,)))
    queue(db, eid, "order.posted", identifier, stamp, {"items": items, "payment": payment, "total_minor": total})


def queue_reversal(db, identifier):
    eid, reversal, stamp, reason = db.execute("""SELECT e.id,r.id,r.reversed_at,r.reason FROM order_reversals r
        JOIN retail_events e ON e.order_id=r.order_id AND e.kind='order.reversed' WHERE r.order_id=?""",
                                              (identifier,)).fetchone()
    queue(db, eid, "order.reversed", reversal, stamp, {"order_id": identifier, "reason": reason})


def queue_movement(db, identifier):
    eid, stamp = db.execute("SELECT id,recorded_at FROM retail_events WHERE movement_id=?", (identifier,)).fetchone()
    payload = rows(db.execute("""SELECT product_id,quantity,kind,reason,reference,unit_cost_minor
                                 FROM inventory_movements WHERE id=?""", (identifier,)))[0]
    queue(db, eid, "inventory.changed", identifier, stamp, payload)


def register_actor(db, device):
    # A fixed disabled audit principal represents machine-installed stock and mirrored operations.
    identifier = stable_id("actor", device)
    db.execute("""INSERT INTO users(id,username,password_hash,enabled)
                  VALUES (?,?,?,0) ON CONFLICT(id) DO NOTHING""", (identifier, "Network device " + device, "!"))
    return identifier


def install_catalog(db, catalog):
    previous = db.execute("SELECT catalog_revision FROM sync_state").fetchone()[0]
    if catalog.revision <= previous:
        return
    org, store, device = db.execute("SELECT organization_id,store_id,device_id FROM network_assignment").fetchone()
    if (catalog.organization_id, catalog.store_id) != (org, store) or catalog.revision != previous + 1:
        raise ValueError("Catalog scope or revision does not match the Store")
    actor = register_actor(db, device)
    stamp = utc_stamp()
    for product in catalog.products:
        exists = db.execute("SELECT sku FROM products WHERE id=?", (product.id,)).fetchone()
        if exists:
            if exists[0] != product.sku:
                raise ValueError("An assigned SKU cannot be renamed")
            db.execute("UPDATE products SET name=?,category=?,cost_minor=?,price_minor=?,active=? WHERE id=?",
                       (product.name, product.category, product.cost_minor, product.price_minor, product.active, product.id))
        else:
            create_product(db, product, identifier=product.id)
        if product.opening:
            if previous:
                raise ValueError("Opening stock is permitted only in revision one")
            mid, _ = movement(db, store, product.id, product.opening, "opening", "Authorized network opening",
                              "Catalog revision 1", actor, recorded_at=stamp, unit_cost_minor=product.cost_minor,
                              identifier=stable_id("opening", store, product.id))
            event(db, "inventory.changed", store, movement=mid, recorded_at=stamp,
                  identifier=stable_id("opening event", store, product.id))
        db.execute("""INSERT INTO inventory(store_id,product_id,threshold) VALUES (?,?,?)
                      ON CONFLICT(store_id,product_id) DO UPDATE SET threshold=excluded.threshold""",
                   (store, product.id, product.threshold))
    installed = stable_id("catalog", store, catalog.revision)
    queue(db, installed, "catalog.applied", installed, stamp, {}, catalog.revision)
    audit(db, "network.catalog_applied", actor, installed)
    db.execute("UPDATE sync_state SET catalog_revision=?", (catalog.revision,))


class StoreSync:
    def __init__(self, storage, client):
        self.storage = storage
        self.client = client
        self.lock = threading.Lock()

    def require_ready(self, request: Request):
        with self.storage.read() as db:
            principal(db, request)
            assigned = db.execute("SELECT store_id FROM network_assignment").fetchone()
            target = request.path_params.get("store_id")
            if assigned and target and target != assigned[0]:
                raise HTTPException(403, "This runtime only serves its assigned Store")
            if not assigned or not db.execute("SELECT catalog_revision FROM sync_state").fetchone()[0]:
                raise HTTPException(409, "Install the Master catalog and opening stock before Store operations")

    def status(self, db):
        value = rows(db.execute("SELECT catalog_revision,last_contact,last_success,error,retry_at FROM sync_state"))[0]
        pending, acknowledged = db.execute("""SELECT count(*) FILTER(WHERE acknowledged_at IS NULL),
                                                     count(*) FILTER(WHERE acknowledged_at IS NOT NULL) FROM sync_outbox""").fetchone()
        return {**value, "pending": pending, "acknowledged": acknowledged}

    def tick(self, *, force=False):
        if not self.lock.acquire(blocking=False):
            return
        try:
            with self.storage.read() as db:
                assignment = db.execute("SELECT organization_id,store_id FROM network_assignment").fetchone()
                state = self.status(db)
            if not assignment or (not force and state["retry_at"] > time.time()):
                return
            token = self.client.device_token()
            latest = self.client.master.request("GET", f"/catalog/{state['catalog_revision']}", token=token,
                                                max_response=MAX_CATALOG_RESPONSE)
            with self.storage.transaction() as db:
                now = int(time.time())
                db.execute("UPDATE sync_state SET last_contact=?", (now,))
                if latest["catalog"] is not None:
                    catalog = Catalog.model_validate(latest["catalog"])
                    install_catalog(db, catalog)
                envelopes = db.execute("""SELECT envelope FROM sync_outbox WHERE acknowledged_at IS NULL
                                          ORDER BY sequence LIMIT ?""", (BATCH,)).fetchall()
                pending = self.status(db)["pending"]
            batch = [json.loads(row[0]) for row in envelopes]
            response = self.client.master.request("POST", "/events", token=token,
                                                  payload={"events": batch, "pending": pending})
            ack = response["acknowledgments"]
            expected = [{"event_id": entry["event_id"], "accepted_sequence": entry["device_sequence"]}
                        for entry in batch[:len(ack)]]
            if len(expected) != len(ack) or any(
                result.get("event_id") != match["event_id"] or result.get("accepted_sequence") != match["accepted_sequence"]
                or not isinstance(result.get("highest_contiguous_sequence"), int)
                or result["highest_contiguous_sequence"] < match["accepted_sequence"]
                for result, match in zip(ack, expected)
            ) or (not response.get("blocked") and len(ack) != len(batch)):
                raise ValueError("Invalid acknowledgment")
            with self.storage.transaction() as db:
                now = int(time.time())
                db.executemany("UPDATE sync_outbox SET acknowledged_at=? WHERE event_id=?",
                               ((now, result["event_id"]) for result in expected))
                if expected or not response.get("blocked"):
                    db.execute("UPDATE sync_state SET last_success=?", (now,))
                if response.get("blocked"):
                    # Only a bounded protocol code is persisted from the remote response.
                    code = response["blocked"].get("code")
                    self.fail(db, {
                        "scope": "Master rejected this device or event scope",
                        "gap": "Master is waiting for an earlier sequence",
                        "conflict": "Master rejected conflicting event identity",
                        "invalid": "Master rejected event validation",
                        "unsupported": "Master does not support this event version",
                    }.get(code, "Master blocked this batch"))
                else:
                    db.execute("UPDATE sync_state SET error=NULL,failures=0,retry_at=0")
        except Exception as exc:
            message = ("Master certificate validation failed" if isinstance(exc, ssl.SSLCertVerificationError)
                       else "Master rejected device access" if isinstance(exc, RemoteError) and exc.status in (401, 403)
                       else "Master rejected the synchronization request" if isinstance(exc, RemoteError) and exc.status in (400, 413, 415)
                       else "Synchronization unavailable or interrupted")
            with self.storage.transaction() as db:
                self.fail(db, message)
        finally:
            self.lock.release()

    @staticmethod
    def fail(db, message):
        failures = db.execute("SELECT failures FROM sync_state").fetchone()[0]
        delay = min(60, 2 ** min(failures + 1, 6))
        db.execute("UPDATE sync_state SET error=?,failures=?,retry_at=?",
                   (message, failures + 1, int(time.time()) + delay))

    async def loop(self, stopped):
        while not stopped.is_set():
            await asyncio.to_thread(self.tick)
            try:
                await asyncio.wait_for(stopped.wait(), 2)
            except TimeoutError:
                continue
