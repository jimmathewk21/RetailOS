import sqlite3
import time

from fastapi import HTTPException

from .auth import audit
from .catalog import rows
from .inventory import event, movement
from .sync_contract import (Catalog, CatalogProduct, Movement, Reversal, Sale, canonical,
                            payload_digest, stable_id)
from .sync_store import register_actor


def catalog_snapshot(db, store, revision):
    row = db.execute("SELECT catalog FROM sync_catalogs WHERE store_id=? AND revision=?", (store, revision)).fetchone()
    return Catalog.model_validate_json(row[0]) if row else None


def configure_catalog(db, scope, actor, choices):
    store = scope["store_id"]
    previous = db.execute("SELECT coalesce(max(revision),0) FROM sync_catalogs WHERE store_id=?", (store,)).fetchone()[0]
    if len({item.product_id for item in choices}) != len(choices):
        raise HTTPException(422, "Use one row per assigned product")
    products = []
    for item in sorted(choices, key=lambda entry: entry.product_id):
        found = rows(db.execute("SELECT * FROM products WHERE id=?", (item.product_id,)))
        if not found:
            raise HTTPException(422, "Catalog contains an unknown product")
        row = found[0]
        products.append(CatalogProduct(**{**row, "active": bool(row["active"])},
                                       opening=item.opening, threshold=item.threshold))
    if previous:
        old = catalog_snapshot(db, store, previous)
        new_skus = {entry.id: entry.sku for entry in products}
        if any(new_skus.get(entry.id) != entry.sku for entry in old.products) or any(p.opening for p in products):
            raise HTTPException(409, "Keep assigned SKU identities and set opening quantities to zero on updates")
    catalog = Catalog(organization_id=scope["organization_id"], store_id=store, revision=previous + 1, products=products)
    db.execute("INSERT INTO sync_catalogs VALUES (?,?,?)", (store, catalog.revision, catalog.model_dump_json()))
    audit(db, "network.catalog_published", actor.id, store)
    return catalog.model_dump()


def apply_catalog(db, envelope, catalog, actor, previous):
    if (envelope.payload or catalog.revision != previous + 1
            or envelope.event_id != stable_id("catalog", catalog.store_id, catalog.revision)
            or envelope.transaction_id != envelope.event_id):
        raise ValueError("Invalid catalog event")
    for product in catalog.products:
        if product.opening:
            mid, _ = movement(db, catalog.store_id, product.id, product.opening, "opening",
                              "Authorized network opening", "Catalog revision 1", actor,
                              recorded_at=envelope.occurred_at, unit_cost_minor=product.cost_minor,
                              identifier=stable_id("opening", catalog.store_id, product.id))
            event(db, "inventory.changed", catalog.store_id, movement=mid, recorded_at=envelope.occurred_at,
                  identifier=stable_id("opening event", catalog.store_id, product.id))
        db.execute("""INSERT INTO inventory(store_id,product_id,threshold) VALUES (?,?,?)
                      ON CONFLICT(store_id,product_id) DO UPDATE SET threshold=excluded.threshold""",
                   (catalog.store_id, product.id, product.threshold))
    db.execute("UPDATE sync_device_progress SET catalog_revision=? WHERE device_id=?",
               (catalog.revision, envelope.device_id))
    audit(db, "network.catalog_received", actor, catalog.store_id)


def apply_sale(db, envelope, scope, actor, products):
    sale = Sale.model_validate(envelope.payload)
    store, identifier, stamp = envelope.store_id, envelope.transaction_id, envelope.occurred_at
    if len({item.product_id for item in sale.items}) != len(sale.items):
        raise ValueError("Product lines must be distinct")
    total = 0
    lines = []
    for line in sale.items:
        product = products.get(line.product_id)
        if (product is None or not product.active
                or (line.price_minor, line.cost_minor) != (product.price_minor, product.cost_minor)):
            raise ValueError("Sale line disagrees with the issued catalog")
        total += line.quantity * line.price_minor
        lines.append((identifier, product.id, product.sku, product.name, line.quantity, line.price_minor, line.cost_minor))
    payment = sale.payment
    cash = payment.tendered_minor
    if total != sale.total_minor or (cash is not None and cash < total):
        raise ValueError("Invalid order or payment amounts")
    db.execute("""INSERT INTO orders(id,store_id,actor_id,request_id,request_payload,total_minor,posted_at)
                  VALUES (?,?,?,?,?,?,?)""", (identifier, store, actor, identifier, envelope.payload_sha256, total, stamp))
    db.executemany("""INSERT INTO order_items(order_id,product_id,sku,name,quantity,price_minor,cost_minor)
                      VALUES (?,?,?,?,?,?,?)""", lines)
    db.execute("""INSERT INTO order_payments(order_id,method,amount_minor,tendered_minor,change_minor,reference,
                                             store_name,store_code,cashier_name,checkout_payload)
                  VALUES (?,?,?,?,?,?,?,?,?,?)""",
               (identifier, payment.method, total, cash, cash - total if cash is not None else None, payment.reference,
                scope["store_name"], scope["store_code"], "Store register", envelope.payload_sha256))
    for line in sale.items:
        movement(db, store, line.product_id, -line.quantity, "sale", "Order posted", identifier, actor,
                 order=identifier, recorded_at=stamp, unit_cost_minor=line.cost_minor)
    event(db, "order.posted", store, order=identifier, recorded_at=stamp, identifier=envelope.event_id)
    audit(db, "order.posted", actor, identifier)
    audit(db, "order.payment_recorded", actor, identifier)


def apply_reversal(db, envelope, actor):
    reversal = Reversal.model_validate(envelope.payload)
    store, stamp = envelope.store_id, envelope.occurred_at
    order = db.execute("SELECT posted_at FROM orders WHERE id=? AND store_id=?", (reversal.order_id, store)).fetchone()
    if not order or stamp < order[0]:
        raise ValueError("The original order has not been accepted")
    db.execute("INSERT INTO order_reversals VALUES (?,?,?,?,?)",
               (envelope.transaction_id, reversal.order_id, actor, reversal.reason, stamp))
    for product, quantity, cost in db.execute("SELECT product_id,quantity,cost_minor FROM order_items WHERE order_id=?",
                                              (reversal.order_id,)).fetchall():
        movement(db, store, product, quantity, "reversal", reversal.reason, envelope.transaction_id, actor,
                 order=reversal.order_id, recorded_at=stamp, unit_cost_minor=cost)
    event(db, "order.reversed", store, order=reversal.order_id, recorded_at=stamp, identifier=envelope.event_id)
    audit(db, "order.reversed", actor, reversal.order_id)


def apply_movement(db, envelope, actor, products):
    item = Movement.model_validate(envelope.payload)
    product = products.get(item.product_id)
    if (product is None or not product.active or item.unit_cost_minor != product.cost_minor
            or item.quantity == 0 or (item.kind == "receipt" and item.quantity < 0)):
        raise ValueError("Invalid stock movement")
    mid, _ = movement(db, envelope.store_id, item.product_id, item.quantity, item.kind, item.reason,
                      item.reference, actor, recorded_at=envelope.occurred_at, unit_cost_minor=item.unit_cost_minor,
                      identifier=envelope.transaction_id)
    event(db, "inventory.changed", envelope.store_id, movement=mid, recorded_at=envelope.occurred_at,
          identifier=envelope.event_id)
    audit(db, "inventory." + item.kind, actor, mid)


def apply_event(db, scope, envelope, actor):
    if payload_digest(envelope.payload) != envelope.payload_sha256:
        raise ValueError("Payload digest mismatch")
    previous = db.execute("SELECT catalog_revision FROM sync_device_progress WHERE device_id=?",
                          (envelope.device_id,)).fetchone()[0]
    catalog = catalog_snapshot(db, envelope.store_id, envelope.catalog_revision)
    if not catalog:
        raise ValueError("Unknown catalog")
    if envelope.event_type == "catalog.applied":
        apply_catalog(db, envelope, catalog, actor, previous)
        return
    if envelope.catalog_revision != previous:
        raise ValueError("Apply catalog revisions before their business events")
    products = {item.id: item for item in catalog.products}
    if envelope.event_type == "order.posted":
        apply_sale(db, envelope, scope, actor, products)
    elif envelope.event_type == "order.reversed":
        apply_reversal(db, envelope, actor)
    else:
        apply_movement(db, envelope, actor, products)


def ingest(db, scope, delivery):
    device = scope["device_id"]
    if any((item.organization_id, item.store_id, item.device_id)
           != (scope["organization_id"], scope["store_id"], device) for item in delivery.events):
        raise HTTPException(403, "The event scope does not match the authenticated device")
    now = int(time.time())
    db.execute("""INSERT INTO sync_device_progress(device_id,pending,last_contact) VALUES (?,?,?)
                  ON CONFLICT(device_id) DO UPDATE SET pending=excluded.pending,last_contact=excluded.last_contact""",
               (device, delivery.pending, now))
    high = db.execute("SELECT coalesce(max(sequence),0) FROM sync_inbox WHERE device_id=?", (device,)).fetchone()[0]
    actor = register_actor(db, device)
    acknowledgments = []
    blocked = None
    for item in delivery.events:
        encoded = canonical(item.model_dump())
        prior = db.execute("SELECT envelope FROM sync_inbox WHERE event_id=?", (item.event_id,)).fetchone()
        code = None
        if prior:
            if prior[0] != encoded:
                code = "conflict"
        elif item.device_sequence != high + 1:
            code = "conflict" if item.device_sequence <= high else "gap"
        elif item.protocol_version != 1 or item.schema_version != 1:
            code = "unsupported"
        else:
            db.execute("SAVEPOINT sync_event")
            try:
                apply_event(db, scope, item, actor)
                db.execute("INSERT INTO sync_inbox VALUES (?,?,?,?,?)",
                           (device, item.device_sequence, item.event_id, encoded, now))
                high = item.device_sequence
            except (HTTPException, ValueError, sqlite3.IntegrityError, KeyError):
                db.execute("ROLLBACK TO sync_event")
                code = "invalid"
            finally:
                db.execute("RELEASE sync_event")
        if code:
            blocked = {"event_id": item.event_id, "code": code, "expected_sequence": high + 1}
            break
        acknowledgments.append({"event_id": item.event_id, "accepted_sequence": item.device_sequence,
                                "highest_contiguous_sequence": high})
    if blocked:
        db.execute("UPDATE sync_device_progress SET blocked_event=?,error=? WHERE device_id=?",
                   (blocked["event_id"], blocked["code"], device))
    elif delivery.events or delivery.pending == 0:
        db.execute("UPDATE sync_device_progress SET blocked_event=NULL,error=NULL WHERE device_id=?", (device,))
    if acknowledgments or (not blocked and delivery.pending == 0):
        db.execute("UPDATE sync_device_progress SET last_sync=? WHERE device_id=?", (now, device))
    db.execute("UPDATE sync_device_progress SET pending=max(0,?-?) WHERE device_id=?",
               (delivery.pending, len(acknowledgments), device))
    return {"acknowledgments": acknowledgments, "blocked": blocked}
