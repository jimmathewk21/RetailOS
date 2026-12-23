import json
import math
import time
from datetime import datetime
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field

from .accounts import Input, StoreId
from .auth import audit
from .catalog import Text, owner, rows


ACTIVE = ("pending", "approved", "failed")
ACTIVE_SQL = "('pending','approved','failed')"
Status = Literal["pending", "approved", "rejected", "expired", "executed", "failed", "superseded", "cancelled"]


class Policy(Input):
    cost_threshold_minor: Annotated[int, Field(ge=0, le=100_000_000_000_000)]
    max_quantity: Annotated[int, Field(ge=1, le=1_000_000)]
    expires_hours: Annotated[int, Field(ge=1, le=168)]
    max_age_hours: Annotated[int, Field(ge=1, le=168)]
    source_reserve: Annotated[int, Field(ge=0, le=1_000_000_000)]
    enabled: bool
    interval_seconds: Annotated[int, Field(ge=30, le=86400)]


class Proposal(Input):
    recommendation_id: StoreId
    kind: Literal["replenishment", "transfer"]
    supplier_id: StoreId | None = None
    source_store_id: StoreId | None = None
    justification: Text


class Review(Input):
    reason: Text


class Confirm(Input):
    confirm: Literal[True]


def now():
    return int(time.time())


def one(db, sql, args=()):
    result = rows(db.execute(sql, args))
    return result[0] if result else None


def settings(db):
    return one(db, "SELECT * FROM decision_policy")


def stock(db, store, product):
    return db.execute("SELECT quantity,threshold FROM inventory WHERE store_id=? AND product_id=?",
                      (store, product)).fetchone() or (0, 0)


def inbound(db, store, product):
    return db.execute("""SELECT coalesce(sum(quantity),0) FROM purchase_orders
                        WHERE store_id=? AND product_id=? AND status='open'""", (store, product)).fetchone()[0]


def scoped(actor, destination, source=None):
    if "owner" in actor.roles:
        return "", []
    sql = f" AND EXISTS(SELECT 1 FROM user_stores u WHERE u.user_id=? AND u.store_id={destination})"
    if source:
        sql += f" AND ({source} IS NULL OR EXISTS(SELECT 1 FROM user_stores u WHERE u.user_id=? AND u.store_id={source}))"
    return sql, [actor.id] * (2 if source else 1)


def access(actor, store, source=None, write=False):
    permission = "decisions.manage" if write else "decisions.read"
    actor.require(permission, store)
    if source:
        actor.require(permission, source)
        if write:
            owner(actor)


RECOMMENDATIONS = """SELECT a.id,a.store_id,a.product_id,a.advice,p.artifact,r.id AS run_id,
                          r.algorithm,r.source_id,r.source_revision,r.published_at,r.finished_at
                   FROM reorder_advice a JOIN predictive_active active ON active.run_id=a.run_id
                   JOIN predictive_runs r ON r.id=a.run_id
                   JOIN predictive_series p ON p.run_id=a.run_id AND p.store_id=a.store_id AND p.product_id=a.product_id"""


def fresh(record, db, policy, at):
    source = db.execute("SELECT id FROM analytical_source").fetchone()[0]
    published = datetime.fromisoformat(record["published_at"]).timestamp()
    age = (at - published) / 3600
    if record["source_id"] != source or age > policy["max_age_hours"]:
        raise HTTPException(409, "Recommendation is stale for this warehouse. Publish and train again.")
    return round(max(0, age), 2)


def snapshot(db, store, product, source, supplier):
    item = one(db, "SELECT cost_minor,active FROM products WHERE id=?", (product,))
    target = one(db, "SELECT active FROM stores WHERE id=?", (store,))
    origin = one(db, "SELECT active FROM stores WHERE id=?", (source,)) if source else None
    vendor = one(db, "SELECT active FROM suppliers WHERE id=?", (supplier,)) if supplier else None
    if not item or not item["active"] or not target or not target["active"] or (
        source and (not origin or not origin["active"])
    ) or (supplier and (not vendor or not vendor["active"])):
        raise HTTPException(409, "The product, stores and supplier must remain active")
    on_hand, threshold = stock(db, store, product)
    source_stock, source_threshold = stock(db, source, product) if source else (None, None)
    return {"stock": on_hand, "threshold": threshold, "inbound": inbound(db, store, product),
            "cost": item["cost_minor"], "source_stock": source_stock, "source_threshold": source_threshold}


def available_quantity(state, advice, policy):
    shortage = min(policy["max_quantity"], math.ceil(advice["target_units"]) - state["stock"] - state["inbound"])
    if state["source_stock"] is not None:
        reserve = max(policy["source_reserve"], state["source_threshold"])
        shortage = min(shortage, state["source_stock"] - reserve)
    return max(0, shortage)


def priority(state, advice, artifact, age, quantity, policy):
    risk = artifact["risk"]
    score = 30 if state["stock"] == 0 else 15 if state["stock"] <= state["threshold"] else 0
    cover = advice["coverage_days"]
    score += 20 if cover is not None and cover < advice["lead_days"] else 0
    score += min(15, (quantity * 15) // max(1, math.ceil(advice["target_units"])))
    score += 15 if risk["level"] == "high" and risk["method"] == "balanced_logistic" else 7 if risk["level"] == "high" else 0
    score += 10 if advice["forecast_state"] == "evaluated" else 0
    score += 10 if age <= policy["max_age_hours"] / 2 else 0
    score -= 5 if quantity * state["cost"] >= policy["cost_threshold_minor"] else 0
    return max(0, min(score, 100))


def notice(db, dedupe, kind, store, product, title, body, at, *, decision=None, source=None):
    return db.execute("""INSERT OR IGNORE INTO decision_notifications
                        VALUES (?,?,?,?,?,?,?,?,?,?)""",
                      (uuid4().hex, dedupe, kind, store, source, decision, product, title, body, at)).rowcount


def record_state(db, decision, actor, status, reason, at, *, initial=False):
    hid = uuid4().hex
    if not initial:
        db.execute("UPDATE decisions SET status=? WHERE id=?", (status, decision["id"]))
    db.execute("INSERT INTO decision_history VALUES (?,?,?,?,?,?)",
               (hid, decision["id"], actor, status, reason, at))
    audit(db, "decision." + status, actor, decision["id"])
    titles = {
        "pending": "Decision awaiting approval", "approved": "Decision approved", "rejected": "Decision rejected",
        "expired": "Proposal expired", "failed": "Decision execution failed", "superseded": "Proposal needs refresh",
    }
    if status in titles:
        notice(db, "transition:" + hid, status, decision["store_id"], decision["product_id"], titles[status],
               reason, at, decision=decision["id"], source=decision["source_store_id"])


def validate(db, decision, policy, at):
    if at >= decision["expires_at"]:
        raise HTTPException(409, "Proposal expired")
    evidence = json.loads(decision["evidence"])
    age_record = evidence["model"]
    fresh(age_record, db, policy, at)
    current = one(db, RECOMMENDATIONS + " WHERE a.store_id=? AND a.product_id=?",
                  (decision["store_id"], decision["product_id"]))
    if not current:
        raise HTTPException(409, "No current recommendation exists for this store and product")
    fresh(current, db, policy, at)
    current_advice = json.loads(current["advice"])
    old_advice = evidence["advice"]
    if any(current_advice[key] != old_advice[key] for key in
           ("target_units", "lead_days", "safety_days", "method", "forecast_state", "stock")):
        raise HTTPException(409, "The current recommendation changed materially")
    state = snapshot(db, decision["store_id"], decision["product_id"], decision["source_store_id"], decision["supplier_id"])
    if state != evidence["state"]:
        raise HTTPException(409, "Inventory, inbound stock, safety thresholds or unit cost changed")
    if decision["unit_minor"] != state["cost"] or decision["quantity"] > available_quantity(state, current_advice, policy):
        raise HTTPException(409, "The frozen quantity or cost no longer meets policy")


def propose(db, actor, request, policy, at):
    rec = one(db, RECOMMENDATIONS + " WHERE a.id=?", (request.recommendation_id,))
    if not rec:
        raise HTTPException(409, "Only current model recommendations can become proposals")
    store, product = rec["store_id"], rec["product_id"]
    source, supplier = request.source_store_id, request.supplier_id
    access(actor, store, source, write=True)
    if request.kind == "transfer" and (not source or source == store or supplier) or (
        request.kind == "replenishment" and (source or not supplier)
    ):
        raise HTTPException(422, "Choose an active supplier or a different source store for the selected action")
    current = one(db, f"SELECT * FROM decisions WHERE store_id=? AND product_id=? AND status IN {ACTIVE_SQL}", (store, product))
    if current:
        access(actor, current["store_id"], current["source_store_id"], write=True)
        try:
            validate(db, current, policy, at)
        except HTTPException as exc:
            status = "expired" if at >= current["expires_at"] else "superseded"
            record_state(db, current, actor.id, status, exc.detail, at)
        else:
            if (current["recommendation_id"], current["kind"], current["source_store_id"], current["supplier_id"]) == (
                rec["id"], request.kind, source, supplier
            ):
                return current["id"], False
            raise HTTPException(409, "An active proposal already covers this store and product")
    if db.execute("SELECT 1 FROM decisions WHERE recommendation_id=? AND status='executed'", (rec["id"],)).fetchone():
        raise HTTPException(409, "This recommendation was executed. Publish and refresh predictions for a new proposal.")
    age = fresh(rec, db, policy, at)
    advice = json.loads(rec["advice"])
    artifact = json.loads(rec["artifact"])
    state = snapshot(db, store, product, source, supplier)
    if state["stock"] != advice["stock"] or state["cost"] != artifact["cost_minor"]:
        raise HTTPException(409, "Stock or cost changed since training. Publish and train again.")
    quantity = available_quantity(state, advice, policy)
    if not quantity:
        raise HTTPException(409, "No unmet need or transferable quantity above the safety reserve")
    score = priority(state, advice, artifact, age, quantity, policy)
    model = {k: rec[k] for k in ("run_id", "algorithm", "source_id", "source_revision", "published_at", "finished_at")}
    evidence = {"model": model, "advice": advice, "state": state, "policy": policy, "age_hours": age,
                "risk_method": artifact["risk"]["method"], "risk_level": artifact["risk"]["level"],
                "synthetic": artifact["synthetic"], "usable_days": artifact["usable_days"]}
    identifier = uuid4().hex
    db.execute("""INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending')""",
               (identifier, rec["id"], request.kind, store, source, product, supplier, quantity, state["cost"],
                score, request.justification, json.dumps(evidence), actor.id, at, at + policy["expires_hours"] * 3600))
    record_state(db, {"id": identifier, "store_id": store, "source_store_id": source, "product_id": product},
                 actor.id, "pending", request.justification, at, initial=True)
    return identifier, True
