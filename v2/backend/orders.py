import json
from datetime import date
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field

from .accounts import Input, StoreId
from .auth import audit, principal
from .catalog import Offset, PAGE_SIZE, Search, Text, can_view_cost, read_permission, rows
from .inventory import active_record, event, movement


class Item(Input):
    product_id: StoreId
    quantity: Annotated[int, Field(ge=1, le=10_000)]


class Order(Input):
    request_id: StoreId
    customer_id: StoreId | None = None
    items: Annotated[list[Item], Field(min_length=1, max_length=100)]


class Cancel(Input):
    reason: Text


SUMMARY = """
SELECT o.id, o.store_id, o.customer_id, o.customer_name, o.total_minor, o.posted_at,
       u.username, r.id AS reversal_id, r.reason AS reversal_reason, r.reversed_at, p.method AS payment_method
FROM orders o JOIN users u ON u.id=o.actor_id
LEFT JOIN order_reversals r ON r.order_id=o.id
LEFT JOIN order_payments p ON p.order_id=o.id
"""


def ordered_items(items):
    ordered = sorted((item.product_id, item.quantity) for item in items)
    if len({pid for pid, _ in ordered}) != len(ordered):
        raise HTTPException(422, "Use a single line per product")
    return ordered


def price_lines(db, store, ordered, *, verify_stock=False):
    lines = []
    for pid, qty in ordered:
        product = db.execute("""SELECT p.sku,p.name,p.price_minor,p.cost_minor,p.active,coalesce(i.quantity,0)
                                FROM products p LEFT JOIN inventory i ON i.product_id=p.id AND i.store_id=?
                                WHERE p.id=?""", (store, pid)).fetchone()
        if product is None or not product[4]:
            raise HTTPException(409, "An order product is missing or inactive")
        sku, name, price, cost, _, available = product
        if verify_stock and qty > available:
            raise HTTPException(409, f"Insufficient stock for {name}. {available} available.")
        lines.append((pid, sku, name, qty, price, cost))
    return lines


def post(db, store, actor, data, *, recorded_at=None, identifier=None):
    actor.require("retail.write", store)
    ordered = ordered_items(data.items)
    payload = json.dumps([data.customer_id, ordered], separators=(",", ":"))
    prior = db.execute("""SELECT o.id,o.request_payload,p.order_id FROM orders o
                          LEFT JOIN order_payments p ON p.order_id=o.id WHERE o.store_id=? AND o.request_id=?""",
                       (store, data.request_id)).fetchone()
    if prior:
        if prior[1] != payload or prior[2] is not None:
            raise HTTPException(409, "This request ID was already used for a different order")
        return prior[0]
    active_record(db, "stores", store, "Store")
    customer_name = None
    if data.customer_id is not None:
        active_record(db, "customers", data.customer_id, "Customer")
        customer_name = db.execute("SELECT name FROM customers WHERE id=?", (data.customer_id,)).fetchone()[0]
    lines = price_lines(db, store, ordered)
    oid = identifier or uuid4().hex
    total = sum(quantity * price for _, _, _, quantity, price, _ in lines)
    db.execute("""INSERT INTO orders(id,store_id,customer_id,customer_name,actor_id,request_id,request_payload,total_minor,posted_at)
                  VALUES (?,?,?,?,?,?,?,?,coalesce(?,CURRENT_TIMESTAMP))""",
               (oid, store, data.customer_id, customer_name, actor.id, data.request_id, payload, total, recorded_at))
    db.executemany("""INSERT INTO order_items(order_id,product_id,sku,name,quantity,price_minor,cost_minor)
                      VALUES (?,?,?,?,?,?,?)""", ((oid, *line) for line in lines))
    for pid, _, _, qty, _, _ in lines:
        movement(db, store, pid, -qty, "sale", "Order posted", oid, actor.id, order=oid, recorded_at=recorded_at)
    audit(db, "order.posted", actor.id, oid)
    event(db, "order.posted", store, order=oid, recorded_at=recorded_at)
    return oid


def reverse(db, store, order, actor, data, *, recorded_at=None, identifier=None, historical_cost=False):
    actor.require("orders.reverse", store)
    if db.execute("SELECT 1 FROM orders WHERE id=? AND store_id=?", (order, store)).fetchone() is None:
        raise HTTPException(404, "Order not found")
    prior = db.execute("SELECT id, reason FROM order_reversals WHERE order_id=?", (order,)).fetchone()
    if prior:
        if prior[1] != data.reason:
            raise HTTPException(409, "The order was already reversed")
        return prior[0]
    rid = identifier or uuid4().hex
    db.execute("""INSERT INTO order_reversals(id,order_id,actor_id,reason,reversed_at)
                  VALUES (?,?,?,?,coalesce(?,CURRENT_TIMESTAMP))""", (rid, order, actor.id, data.reason, recorded_at))
    for pid, qty, cost in db.execute("SELECT product_id,quantity,cost_minor FROM order_items WHERE order_id=?", (order,)).fetchall():
        movement(db, store, pid, qty, "reversal", data.reason, rid, actor.id, order=order,
                 recorded_at=recorded_at, unit_cost_minor=cost if historical_cost else None)
    audit(db, "order.reversed", actor.id, order)
    event(db, "order.reversed", store, order=order, recorded_at=recorded_at)
    return rid


def detail(db, actor, store, order):
    header = rows(db.execute(SUMMARY + " WHERE o.store_id=? AND o.id=?", (store, order)))
    if not header:
        raise HTTPException(404, "Order not found")
    cost = ", cost_minor" if can_view_cost(actor) else ""
    items = rows(db.execute(f"""SELECT product_id, sku, name, quantity, price_minor,
                                       quantity*price_minor AS total_minor {cost}
                                FROM order_items WHERE order_id=? ORDER BY sku, product_id""", (order,)))
    return {**header[0], "items": items}


def orders_router(storage, store_sync=None):
    router = APIRouter(prefix="/api/stores/{store_id}/orders",
                       dependencies=[Depends(store_sync.require_ready)] if store_sync else [])

    @router.get("")
    def history(store_id: StoreId, request: Request, q: Search = "", reversed: bool | None = None,
                offset: Offset = 0, start: date | None = None, end: date | None = None, customer: Search = "",
                payment: Literal["cash", "upi", "card", "unrecorded"] | None = None):
        if start and end and start > end:
            raise HTTPException(422, "Start date must be on or before end date")
        if offset > 2**63 - 1:
            raise HTTPException(422, "Order history offset is too large")
        first = str(start) + " 00:00:00" if start else ""
        last = str(end) + " 24:00:00" if end else ""
        with storage.read() as db:
            actor = principal(db, request)
            actor.require(read_permission(actor, "retail.read"), store_id)
            return rows(db.execute(SUMMARY + """ WHERE o.store_id=? AND (? IS NULL OR (r.id IS NOT NULL)=?)
                                                 AND (instr(o.id,?)>0 OR instr(lower(coalesce(o.customer_name,'')),lower(?))>0)
                                                 AND (?='' OR o.posted_at>=?) AND (?='' OR o.posted_at<?)
                                                 AND instr(lower(coalesce(o.customer_name,'')),lower(?))>0
                                                 AND (? IS NULL OR coalesce(p.method,'unrecorded')=?)
                                                 ORDER BY posted_at DESC, o.id DESC LIMIT ? OFFSET ?""",
                                   (store_id, reversed, reversed, q, q, first, first, last, last, customer,
                                    payment, payment, PAGE_SIZE, offset)))

    @router.get("/{order_id}")
    def get_order(store_id: StoreId, order_id: StoreId, request: Request):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require(read_permission(actor, "retail.read"), store_id)
            return detail(db, actor, store_id, order_id)

    @router.post("", status_code=201)
    def post_order(store_id: StoreId, data: Order, request: Request):
        if store_sync:
            raise HTTPException(403, "Use paid POS checkout on the Store")
        with storage.transaction() as db:
            actor = principal(db, request)
            result = detail(db, actor, store_id, post(db, store_id, actor, data))
        return result

    @router.post("/{order_id}/reverse")
    def cancel(store_id: StoreId, order_id: StoreId, data: Cancel, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            reverse(db, store_id, order_id, actor, data, historical_cost=store_sync is not None)
            if store_sync:
                from .sync_store import queue_reversal

                queue_reversal(db, order_id)
            result = detail(db, actor, store_id, order_id)
        return result

    return router
