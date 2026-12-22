import json
import logging
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request

from .accounts import StoreId
from .auth import audit, principal
from .catalog import Offset, rows
from .decision_rules import (ACTIVE, RECOMMENDATIONS, Confirm, Proposal, Review, Status,
                             access, available_quantity, fresh, now, one, propose, record_state,
                             scoped, settings, snapshot, validate)
from .inventory import event, movement
from .procurement import execute_purchase


log = logging.getLogger("retailos")


def execute_transfer(db, d, actor):
    movements = []
    for store, change in ((d["source_store_id"], -d["quantity"]), (d["store_id"], d["quantity"])):
        mid, after = movement(db, store, d["product_id"], change, "adjustment", "Approved immediate internal transfer",
                              d["id"], actor, unit_cost_minor=d["unit_minor"])
        eid = event(db, "inventory.changed", store, movement=mid)
        audit(db, "inventory.transferred", actor, mid)
        movements.append({"store_id": store, "movement_id": mid, "event_id": eid,
                          "delta": change, "balance_after": after})
    return {"quantity": d["quantity"], "inventory_delta": 0, "movements": movements,
            "unit_minor": d["unit_minor"], "stock_value_minor": d["quantity"] * d["unit_minor"],
            "semantics": "Immediate internal bookkeeping transfer"}


def attempt(db, eid, decision, actor, result, reason, at):
    db.execute("INSERT INTO decision_attempts VALUES (?,?,?,?,?,?)", (eid, decision, actor, at, result, reason))


def decision_router(storage):
    router = APIRouter(prefix="/api/decisions")

    @router.get("")
    def workspace(request: Request, status: Status | None = None, priority: Literal["urgent", "normal"] | None = None,
                  offset: Offset = 0):
        at = now()
        with storage.read() as db:
            actor = principal(db, request)
            actor.require("decisions.read")
            scope, bindings = scoped(actor, "d.store_id", "d.source_store_id")
            displayed = """CASE WHEN d.expires_at<=? AND d.status IN ('pending','approved','failed')
                                THEN 'expired' ELSE d.status END"""
            proposals = rows(db.execute(f"""SELECT d.id,d.kind,d.quantity,d.unit_minor,d.priority,
                                             {displayed} AS status,d.expires_at,p.name AS product,s.name AS store,
                                             src.name AS source_store
                                      FROM decisions d JOIN products p ON p.id=d.product_id
                                      JOIN stores s ON s.id=d.store_id LEFT JOIN stores src ON src.id=d.source_store_id
                                      WHERE (? IS NULL OR ({displayed})=?)
                                        AND (? IS NULL OR (d.priority>=65)=?) {scope}
                                      ORDER BY d.priority DESC,d.created_at DESC,d.rowid DESC LIMIT 100 OFFSET ?""",
                                       [at, status, at, status, priority, priority == "urgent", *bindings, offset]))
            store_scope, store_args = scoped(actor, "s.id")
            stores = rows(db.execute(f"SELECT s.id,s.name,s.code FROM stores s WHERE s.active=1 {store_scope} ORDER BY s.name",
                                     store_args))
            rec_scope, rec_args = scoped(actor, "a.store_id")
            policy = settings(db)
            eligible = []
            for rec in rows(db.execute(RECOMMENDATIONS + f" WHERE 1=1 {rec_scope} ORDER BY a.store_id,a.product_id", rec_args)):
                if db.execute("SELECT 1 FROM decisions WHERE recommendation_id=? AND status='executed'", (rec["id"],)).fetchone():
                    continue
                advice = json.loads(rec["advice"])
                artifact = json.loads(rec["artifact"])
                try:
                    fresh(rec, db, policy, at)
                    business = snapshot(db, rec["store_id"], rec["product_id"], None, None)
                except HTTPException:
                    continue
                if business["stock"] != advice["stock"] or business["cost"] != artifact["cost_minor"]:
                    continue
                qty = available_quantity(business, advice, policy)
                if qty:
                    eligible.append({"id": rec["id"], "store_id": rec["store_id"], "store": artifact["store"],
                                     "product": artifact["product"], "stock": business["stock"],
                                     "inbound": business["inbound"], "quantity": qty})
            suppliers = rows(db.execute("SELECT * FROM suppliers ORDER BY name,id"))
            return {"decisions": proposals, "stores": stores, "recommendations": eligible,
                    "suppliers": suppliers, "policy": {k: v for k, v in policy.items() if k != "enabled_by"}}

    @router.post("")
    def create(data: Proposal, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            actor.require("decisions.manage")
            identifier, created = propose(db, actor, data, settings(db), now())
        return {"id": identifier, "created": created}

    def find(db, actor, decision, *, write=False):
        result = one(db, "SELECT * FROM decisions WHERE id=?", (decision,))
        if not result:
            raise HTTPException(404, "Decision not found")
        access(actor, result["store_id"], result["source_store_id"], write)
        return result

    @router.get("/proposals/{decision}")
    def detail(decision: StoreId, request: Request):
        at = now()
        with storage.read() as db:
            d = find(db, principal(db, request), decision)
            validation = None
            if d["status"] in ACTIVE:
                try:
                    validate(db, d, settings(db), at)
                except HTTPException as exc:
                    validation = exc.detail
                if at >= d["expires_at"]:
                    d["status"] = "expired"
            d["evidence"] = json.loads(d["evidence"])
            history = rows(db.execute("""SELECT h.*,u.username FROM decision_history h
                                         JOIN users u ON u.id=h.actor_id WHERE decision_id=? ORDER BY h.rowid""", (decision,)))
            attempts = rows(db.execute("""SELECT a.*,u.username FROM decision_attempts a
                                          JOIN users u ON u.id=a.actor_id WHERE decision_id=? ORDER BY a.rowid""", (decision,)))
            receipt = one(db, """SELECT e.*,u.username FROM execution_receipts e JOIN users u ON u.id=e.actor_id
                                 WHERE decision_id=?""", (decision,))
            if receipt:
                receipt["result"] = json.loads(receipt["result"])
            return {**d, "validation": validation, "history": history, "attempts": attempts, "receipt": receipt}

    @router.post("/proposals/{decision}/{action}")
    def review(decision: StoreId, action: Literal["approve", "reject", "cancel"], data: Review, request: Request):
        at = now()
        failure = None
        with storage.transaction() as db:
            actor = principal(db, request)
            d = find(db, actor, decision, write=True)
            allowed = ACTIVE if action == "cancel" else ("pending",)
            if d["status"] not in allowed:
                raise HTTPException(409, "This action is not valid in the current decision state")
            if at >= d["expires_at"]:
                failure = "Proposal expired"
                record_state(db, d, actor.id, "expired", failure, at)
            elif action == "approve":
                try:
                    validate(db, d, settings(db), at)
                except HTTPException as exc:
                    failure = exc.detail
                    record_state(db, d, actor.id, "superseded", failure, at)
                else:
                    record_state(db, d, actor.id, "approved", data.reason, at)
            else:
                record_state(db, d, actor.id, {"reject": "rejected", "cancel": "cancelled"}[action], data.reason, at)
        if failure:
            raise HTTPException(409, failure)
        return {"status": {"approve": "approved", "reject": "rejected", "cancel": "cancelled"}[action]}

    @router.post("/execute/{decision}")
    def execute(decision: StoreId, data: Confirm, request: Request):
        at = now()
        failure = None
        with storage.transaction() as db:
            actor = principal(db, request)
            d = find(db, actor, decision, write=True)
            existing = one(db, "SELECT * FROM execution_receipts WHERE decision_id=?", (decision,))
            if existing:
                return {**existing, "result": json.loads(existing["result"])}
            if d["status"] not in ("approved", "failed"):
                raise HTTPException(409, "An approved decision is required for execution")
            eid = uuid4().hex
            try:
                validate(db, d, settings(db), at)
            except HTTPException as exc:
                failure = exc.detail
                attempt(db, eid, decision, actor.id, "blocked", failure, at)
                record_state(db, d, actor.id, "expired" if at >= d["expires_at"] else "superseded", failure, at)
            else:
                db.execute("SAVEPOINT decision_execution")
                try:
                    result = (execute_purchase(db, d, actor.id, at) if d["kind"] == "replenishment"
                              else execute_transfer(db, d, actor.id))
                    attempt(db, eid, decision, actor.id, "executed", "Business transaction committed", at)
                    db.execute("INSERT INTO execution_receipts VALUES (?,?,?,?,?)",
                               (eid, decision, actor.id, at, json.dumps(result)))
                    record_state(db, d, actor.id, "executed", "Execution committed with receipt " + eid, at)
                except Exception as exc:
                    db.execute("ROLLBACK TO decision_execution")
                    log.warning("Decision execution rolled back: %s", type(exc).__name__)
                    failure = "Execution failed. No business changes were committed."
                    attempt(db, eid, decision, actor.id, "failed", failure, at)
                    record_state(db, d, actor.id, "failed", failure, at)
                finally:
                    db.execute("RELEASE decision_execution")
        if failure:
            raise HTTPException(409, failure)
        return {"id": eid, "decision_id": decision, "actor_id": actor.id, "recorded_at": at, "result": result}

    @router.get("/notifications")
    def notifications(request: Request):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require("decisions.read")
            scope, args = scoped(actor, "n.store_id", "n.source_store_id")
            return rows(db.execute(f"""SELECT n.*, s.name AS store,
                                       EXISTS(SELECT 1 FROM decision_notification_reads r
                                              WHERE r.notification_id=n.id AND r.user_id=?) AS read
                                       FROM decision_notifications n JOIN stores s ON s.id=n.store_id
                                       WHERE 1=1 {scope} ORDER BY n.recorded_at DESC,n.rowid DESC LIMIT 100""",
                                   [actor.id, *args]))

    @router.post("/notifications/{notification}/read")
    def mark_read(notification: StoreId, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            item = one(db, "SELECT store_id,source_store_id FROM decision_notifications WHERE id=?", (notification,))
            if not item:
                raise HTTPException(404, "Notification not found")
            access(actor, item["store_id"], item["source_store_id"])
            db.execute("INSERT OR IGNORE INTO decision_notification_reads VALUES (?,?)", (notification, actor.id))
        return {"read": True}

    return router
