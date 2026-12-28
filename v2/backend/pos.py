import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field, StringConstraints, model_validator

from .accounts import Input, StoreId
from .auth import audit, principal
from .catalog import Money, Search, read_permission, rows
from .inventory import active_record
from .orders import Item, Order, ordered_items, post, price_lines


class Quote(Input):
    items: Annotated[list[Item], Field(min_length=1, max_length=100)]


class CheckoutItem(Item):
    expected_price_minor: Money


class Payment(Input):
    method: Literal["cash", "upi", "card"]
    tendered_minor: Annotated[int, Field(ge=0, le=100_000_000_000_000)] | None = None
    reference: Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_-]{1,23}$")] | None = None
    externally_confirmed: bool = False

    @model_validator(mode="after")
    def validate_method(self):
        if self.method == "cash":
            if self.tendered_minor is None or self.reference is not None or self.externally_confirmed:
                raise ValueError("Cash requires a tendered amount")
        elif (not self.externally_confirmed or self.tendered_minor is not None
              or (self.reference and sum(char.isdigit() for char in self.reference) > 8)):
            raise ValueError("External payment needs cashier confirmation and an optional short register reference")
        return self


class Checkout(Input):
    request_id: StoreId
    customer_id: StoreId | None = None
    items: Annotated[list[CheckoutItem], Field(min_length=1, max_length=100)]
    payment: Payment


def quote(db, store, items):
    active_record(db, "stores", store, "Store")
    lines = price_lines(db, store, ordered_items(items), verify_stock=True)
    return {"items": [
        {"product_id": pid, "sku": sku, "name": name, "quantity": qty, "price_minor": price, "total_minor": price * qty}
        for pid, sku, name, qty, price, _ in lines
    ], "total_minor": sum(line[3] * line[4] for line in lines)}


def checkout(db, store, actor, data):
    actor.require("retail.write", store)
    payment = data.payment
    normalized = sorted((line.product_id, line.quantity, line.expected_price_minor) for line in data.items)
    signature = json.dumps([data.customer_id, normalized, payment.model_dump()], separators=(",", ":"))
    prior = db.execute("""SELECT o.id,o.actor_id,p.checkout_payload FROM orders o
                          LEFT JOIN order_payments p ON p.order_id=o.id
                          WHERE o.store_id=? AND o.request_id=?""", (store, data.request_id)).fetchone()
    if prior:
        if prior[1:] != (actor.id, signature):
            raise HTTPException(409, "This checkout ID was already used for a different sale")
        return prior[0]
    current = quote(db, store, data.items)
    if normalized != [(line["product_id"], line["quantity"], line["price_minor"]) for line in current["items"]]:
        raise HTTPException(409, "A product price changed. Review the updated totals before checkout.")
    amount = current["total_minor"]
    tender = payment.tendered_minor
    if tender is not None and tender < amount:
        raise HTTPException(422, "Cash tendered must cover the payable amount")
    order_data = Order(request_id=data.request_id, customer_id=data.customer_id,
                       items=[Item(product_id=line.product_id, quantity=line.quantity) for line in data.items])
    order_id = post(db, store, actor, order_data)
    name, code = db.execute("SELECT name,code FROM stores WHERE id=?", (store,)).fetchone()
    db.execute("""INSERT INTO order_payments(order_id,method,amount_minor,tendered_minor,change_minor,
                                             reference,store_name,store_code,cashier_name,checkout_payload)
                  VALUES (?,?,?,?,?,?,?,?,?,?)""",
               (order_id, payment.method, amount, tender, tender - amount if tender is not None else None,
                payment.reference, name, code, actor.username, signature))
    audit(db, "order.payment_recorded", actor.id, order_id)
    return order_id


def receipt(db, store, identifier):
    result = rows(db.execute("""SELECT o.id,o.posted_at,o.total_minor,r.id AS reversal_id,r.reversed_at,
                                       coalesce(p.store_name,s.name) AS store_name,
                                       coalesce(p.store_code,s.code) AS store_code,coalesce(p.cashier_name,u.username) AS cashier,
                                       p.method,p.amount_minor,p.tendered_minor,p.change_minor,p.reference
                                FROM orders o JOIN stores s ON s.id=o.store_id JOIN users u ON u.id=o.actor_id
                                LEFT JOIN order_reversals r ON r.order_id=o.id
                                LEFT JOIN order_payments p ON p.order_id=o.id
                                WHERE o.store_id=? AND o.id=?""", (store, identifier)))
    if not result:
        raise HTTPException(404, "Receipt not found")
    result = result[0]
    payment = {field: result.pop(field) for field in ("method", "amount_minor", "tendered_minor", "change_minor", "reference")}
    return {**result, "payment": payment if payment["method"] else None, "items": rows(db.execute(
        """SELECT product_id,sku,name,quantity,price_minor,quantity*price_minor AS total_minor
           FROM order_items WHERE order_id=? ORDER BY sku,product_id""", (identifier,)))}


def pos_router(storage, store_sync=None):
    router = APIRouter(prefix="/api/stores/{store_id}/pos",
                       dependencies=[Depends(store_sync.require_ready)] if store_sync else [])

    @router.get("/products")
    def products(store_id: StoreId, request: Request, q: Search = "", category: Search = "",
                 exact: bool = False, offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0):
        with storage.read() as db:
            principal(db, request).require("retail.write", store_id)
            active_record(db, "stores", store_id, "Store")
            filters = """FROM products p LEFT JOIN inventory i ON i.product_id=p.id AND i.store_id=?
                         WHERE p.active=1 AND (?='' OR p.category=? COLLATE NOCASE)
                           AND ((?=1 AND p.sku=? COLLATE NOCASE)
                                OR (?=0 AND (instr(lower(p.sku),lower(?))>0 OR instr(lower(p.name),lower(?))>0)))"""
            params = (store_id, category, category, exact, q, exact, q, q)
            items = rows(db.execute(f"""SELECT p.id,p.sku,p.name,p.category,p.price_minor,
                                               coalesce(i.quantity,0) AS available,coalesce(i.threshold,0) AS threshold
                                        {filters} ORDER BY (p.sku=? COLLATE NOCASE) DESC,p.name COLLATE NOCASE,p.id
                                        LIMIT 24 OFFSET ?""", (*params, q, offset)))
            total = db.execute(f"SELECT count(*) {filters}", params).fetchone()[0]
            categories = [row[0] for row in db.execute("SELECT DISTINCT category FROM products WHERE active=1 ORDER BY category")]
            return {"items": items, "total": total, "categories": categories}

    @router.post("/quote")
    def preview(store_id: StoreId, data: Quote, request: Request):
        with storage.read() as db:
            principal(db, request).require("retail.write", store_id)
            return quote(db, store_id, data.items)

    @router.post("/checkout", status_code=201)
    def commit(store_id: StoreId, data: Checkout, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            if store_sync and data.customer_id:
                actor.require("retail.write", store_id)
                raise HTTPException(422, "Network checkout supports guest sales")
            order_id = checkout(db, store_id, actor, data)
            if store_sync:
                from .sync_store import queue_sale

                queue_sale(db, order_id)
            return receipt(db, store_id, order_id)

    @router.get("/receipts/{order_id}")
    def get_receipt(store_id: StoreId, order_id: StoreId, request: Request):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require(read_permission(actor, "retail.read"), store_id)
            return receipt(db, store_id, order_id)

    return router
