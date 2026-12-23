import json
import sqlite3
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, StringConstraints

from .accounts import Input, StoreId
from .auth import audit, principal
from .catalog import Text, owner, rows
from .decision_rules import Confirm, Review, access, notice, now, one, scoped
from .inventory import active_record, event, movement


class Supplier(Input):
    code: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,32}$")]
    name: Text
    active: bool = True


class Goods(Confirm):
    quantity: Annotated[int, Field(ge=1, le=1_000_000)]
    reference: Text


class CancelPurchase(Confirm, Review):
    pass


def purchase_state(db, po, actor, status, reason, at, result=None):
    db.execute("INSERT INTO purchase_history VALUES (?,?,?,?,?,?,?)",
               (uuid4().hex, po["id"], actor, status, reason, at, json.dumps(result) if result else None))
    audit(db, "purchase." + status, actor, po["id"])


def execute_purchase(db, decision, actor, at):
    pid = uuid4().hex
    db.execute("""INSERT INTO purchase_orders VALUES (?,?,?,?,?,?,?,'open',?,?)""",
               (pid, decision["id"], decision["store_id"], decision["product_id"], decision["supplier_id"],
                decision["quantity"], decision["unit_minor"], actor, at))
    purchase_state(db, {"id": pid}, actor, "open", "Internal purchase order created", at)
    notice(db, "awaiting:" + pid, "awaiting_receipt", decision["store_id"], decision["product_id"],
           "Purchase order awaiting receipt", "Inventory changes only after goods receipt.",
           at, decision=decision["id"])
    return {"purchase_id": pid, "quantity": decision["quantity"], "unit_minor": decision["unit_minor"],
            "total_minor": decision["quantity"] * decision["unit_minor"], "inventory_delta": 0}


def procurement_router(storage):
    router = APIRouter(prefix="/api/decisions")

    @router.post("/suppliers", status_code=201)
    def add_supplier(data: Supplier, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            sid = uuid4().hex
            try:
                db.execute("INSERT INTO suppliers VALUES (?,?,?,?)", (sid, data.code, data.name, data.active))
            except sqlite3.IntegrityError:
                raise HTTPException(409, "Supplier code already exists") from None
            audit(db, "supplier.created", actor.id, sid)
        return {"id": sid}

    @router.put("/suppliers/{supplier_id}")
    def edit_supplier(supplier_id: StoreId, data: Supplier, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            try:
                changed = db.execute("UPDATE suppliers SET code=?,name=?,active=? WHERE id=?",
                                     (data.code, data.name, data.active, supplier_id)).rowcount
            except sqlite3.IntegrityError:
                raise HTTPException(409, "Supplier code already exists") from None
            if not changed:
                raise HTTPException(404, "Supplier not found")
            audit(db, "supplier.updated", actor.id, supplier_id)
        return {"id": supplier_id}

    @router.get("/purchases")
    def purchases(request: Request):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require("decisions.read")
            scope, args = scoped(actor, "p.store_id")
            return rows(db.execute("""SELECT p.*, s.name AS store, i.name AS product, v.name AS supplier
                                      FROM purchase_orders p JOIN stores s ON s.id=p.store_id
                                      JOIN products i ON i.id=p.product_id JOIN suppliers v ON v.id=p.supplier_id
                                      WHERE 1=1""" + scope + " ORDER BY p.created_at DESC,p.rowid DESC LIMIT 100", args))

    def find_purchase(db, actor, purchase, *, write=False):
        po = one(db, "SELECT * FROM purchase_orders WHERE id=?", (purchase,))
        if not po:
            raise HTTPException(404, "Purchase order not found")
        access(actor, po["store_id"], write=write)
        return po

    @router.get("/purchases/{purchase}")
    def detail(purchase: StoreId, request: Request):
        with storage.read() as db:
            po = find_purchase(db, principal(db, request), purchase)
            history = rows(db.execute("""SELECT h.*,u.username FROM purchase_history h
                                         JOIN users u ON u.id=h.actor_id WHERE purchase_id=? ORDER BY h.rowid""",
                                      (purchase,)))
            for item in history:
                item["result"] = json.loads(item["result"]) if item["result"] else None
            return {**po, "history": history}

    @router.post("/purchases/{purchase}/receive")
    def receive(purchase: StoreId, data: Goods, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            po = find_purchase(db, actor, purchase, write=True)
            if data.quantity != po["quantity"]:
                raise HTTPException(422, "Receive exactly the authorized whole-order quantity")
            if po["status"] == "received":
                prior = one(db, "SELECT result FROM purchase_history WHERE purchase_id=? AND status='received'", (purchase,))
                return json.loads(prior["result"])
            if po["status"] != "open":
                raise HTTPException(409, "Only an open purchase order can be received")
            active_record(db, "stores", po["store_id"], "Store")
            active_record(db, "products", po["product_id"], "Product")
            at = now()
            mid, balance = movement(db, po["store_id"], po["product_id"], po["quantity"], "receipt",
                                    "Goods receipt: " + data.reference, purchase, actor.id,
                                    unit_cost_minor=po["unit_minor"])
            eid = event(db, "inventory.changed", po["store_id"], movement=mid)
            db.execute("UPDATE purchase_orders SET status='received' WHERE id=?", (purchase,))
            result = {"purchase_id": purchase, "receipt_id": mid, "movement_id": mid, "event_id": eid,
                      "quantity": po["quantity"], "balance_after": balance, "actor_id": actor.id,
                      "recorded_at": at, "total_minor": po["quantity"] * po["unit_minor"], "reference": data.reference}
            purchase_state(db, po, actor.id, "received", data.reference, at, result)
            return result

    @router.post("/purchases/{purchase}/cancel")
    def cancel(purchase: StoreId, data: CancelPurchase, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            po = find_purchase(db, actor, purchase, write=True)
            if po["status"] != "open":
                raise HTTPException(409, "Only an unreceived purchase order can be cancelled")
            db.execute("UPDATE purchase_orders SET status='cancelled' WHERE id=?", (purchase,))
            purchase_state(db, po, actor.id, "cancelled", data.reason, now())
        return {"status": "cancelled"}

    return router
