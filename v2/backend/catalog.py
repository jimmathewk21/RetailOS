import sqlite3
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import Field, StringConstraints

from .accounts import Input, StoreId
from .auth import audit, principal


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Money = Annotated[int, Field(ge=0, le=100_000_000)]
Search = Annotated[str, Query(max_length=100)]
Offset = Annotated[int, Query(ge=0)]
PAGE_SIZE = 100


class Product(Input):
    sku: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{1,48}$")]
    name: Text
    category: Text
    cost_minor: Money
    price_minor: Money
    active: bool = True


class Customer(Input):
    name: Text
    contact: Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)] = ""
    active: bool = True


def rows(cursor):
    keys = [column[0] for column in cursor.description]
    return [dict(zip(keys, row)) for row in cursor]


def owner(actor):
    if "owner" not in actor.roles:
        raise HTTPException(403, "An owner account is required")


def can_view_cost(actor):
    return any(role in actor.roles for role in ("owner", "manager"))


def read_permission(actor, permission):
    return permission if permission in actor.permissions or "owner" in actor.roles else "analytics.read"


def create_product(db, data, *, identifier=None):
    pid = identifier or uuid4().hex
    db.execute("""INSERT INTO products(id, sku, name, category, cost_minor, price_minor, active)
                  VALUES (?, ?, ?, ?, ?, ?, ?)""",
               (pid, data.sku, data.name, data.category, data.cost_minor, data.price_minor, data.active))
    return pid


def create_customer(db, data, *, registered_at=None, identifier=None):
    cid = identifier or uuid4().hex
    db.execute("INSERT INTO customers(id,name,contact,active,registered_at) VALUES (?,?,?,?,coalesce(?,CURRENT_TIMESTAMP))",
               (cid, data.name, data.contact, data.active, registered_at))
    return cid


def catalog_router(storage, *, mode="standalone"):
    router = APIRouter(prefix="/api")

    @router.get("/products")
    def products(request: Request, q: Search = "", category: Search = "", active: bool | None = None,
                 offset: Offset = 0):
        with storage.read() as db:
            actor = principal(db, request)
            if mode == "master":
                owner(actor)
            actor.require(read_permission(actor, "retail.read"))
            fields = "id, sku, name, category, price_minor, active"
            if can_view_cost(actor):
                fields += ", cost_minor"
            return rows(db.execute(f"""SELECT {fields} FROM products
                                       WHERE (instr(lower(sku), lower(?)) > 0 OR instr(lower(name), lower(?)) > 0)
                                         AND (? = '' OR category = ? COLLATE NOCASE)
                                         AND (? IS NULL OR active = ?)
                                       ORDER BY sku COLLATE NOCASE LIMIT ? OFFSET ?""",
                                   (q, q, category, category, active, active, PAGE_SIZE, offset)))

    @router.post("/products", status_code=201)
    def add_product(data: Product, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if mode == "store":
                raise HTTPException(403, "Products are managed by the Master catalog")
            try:
                pid = create_product(db, data)
            except sqlite3.IntegrityError:
                raise HTTPException(409, "This SKU is already in use") from None
            audit(db, "product.created", actor.id, pid)
        return {"id": pid}

    @router.put("/products/{product_id}")
    def edit_product(product_id: StoreId, data: Product, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if mode == "store":
                raise HTTPException(403, "Products are managed by the Master catalog")
            if mode == "master" and db.execute("SELECT sku FROM products WHERE id=?", (product_id,)).fetchone() not in (None, (data.sku,)):
                raise HTTPException(409, "Master SKU identifiers cannot be renamed")
            try:
                changed = db.execute("""UPDATE products SET sku=?, name=?, category=?, cost_minor=?,
                                         price_minor=?, active=? WHERE id=?""",
                                     (data.sku, data.name, data.category, data.cost_minor, data.price_minor,
                                      data.active, product_id)).rowcount
            except sqlite3.IntegrityError:
                raise HTTPException(409, "This SKU is already in use") from None
            if not changed:
                raise HTTPException(404, "Product not found")
            audit(db, "product.updated", actor.id, product_id)
        return {"id": product_id}

    @router.get("/customers")
    def customers(request: Request, q: Search = "", active: bool | None = None, offset: Offset = 0):
        with storage.read() as db:
            actor = principal(db, request)
            scope = actor.store_scope("retail.read")
            if scope == ():
                return []
            if scope is None:
                return rows(db.execute("""SELECT id, name, contact, active, registered_at FROM customers
                                          WHERE (? IS NULL OR active = ?)
                                            AND (instr(lower(name), lower(?)) > 0 OR instr(id, ?) > 0
                                                 OR instr(lower(contact), lower(?)) > 0)
                                          ORDER BY name COLLATE NOCASE, id LIMIT ? OFFSET ?""",
                                       (active, active, q, q, q, PAGE_SIZE, offset)))
            return rows(db.execute("""SELECT id, name, active FROM customers
                                      WHERE active=1 AND (instr(lower(name), lower(?)) > 0 OR instr(id, ?) > 0)
                                      ORDER BY name COLLATE NOCASE, id LIMIT ? OFFSET ?""",
                                   (q, q, PAGE_SIZE, offset)))

    @router.post("/customers", status_code=201)
    def add_customer(data: Customer, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if mode != "standalone":
                raise HTTPException(403, "Network sales use guest checkout")
            cid = create_customer(db, data)
            audit(db, "customer.created", actor.id, cid)
        return {"id": cid}

    @router.put("/customers/{customer_id}")
    def edit_customer(customer_id: StoreId, data: Customer, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if mode != "standalone":
                raise HTTPException(403, "Network sales use guest checkout")
            changed = db.execute("UPDATE customers SET name=?, contact=?, active=? WHERE id=?",
                                 (data.name, data.contact, data.active, customer_id)).rowcount
            if not changed:
                raise HTTPException(404, "Customer not found")
            audit(db, "customer.updated", actor.id, customer_id)
        return {"id": customer_id}

    return router
