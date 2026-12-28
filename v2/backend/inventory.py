from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import Field

from .accounts import Input, StoreId
from .auth import audit, principal
from .catalog import Offset, PAGE_SIZE, Search, Text, read_permission, rows


class StockChange(Input):
    product_id: StoreId
    request_id: StoreId
    kind: Literal["opening", "receipt", "adjustment"]
    quantity: Annotated[int, Field(ge=-1_000_000, le=1_000_000)]
    reason: Text
    reference: Text


class Threshold(Input):
    threshold: Annotated[int, Field(ge=0, le=1_000_000_000)]


def active_record(db, table, identifier, label):
    # Table names are fixed by the calling service, never supplied by requests.
    row = db.execute(f"SELECT active FROM {table} WHERE id=?", (identifier,)).fetchone()
    if row is None:
        raise HTTPException(404, f"{label} not found")
    if not row[0]:
        raise HTTPException(409, f"{label} is inactive")


def event(db, kind, store, *, order=None, movement=None, recorded_at=None, identifier=None):
    eid = identifier or uuid4().hex
    db.execute("""INSERT INTO retail_events(id,kind,version,store_id,order_id,movement_id,recorded_at)
                  VALUES (?, ?, 1, ?, ?, ?, coalesce(?, CURRENT_TIMESTAMP))""",
               (eid, kind, store, order, movement, recorded_at))
    return eid


def movement(db, store, product, quantity, kind, reason, reference, actor, *,
             order=None, request_id=None, recorded_at=None, unit_cost_minor=None, identifier=None):
    db.execute("INSERT INTO inventory(store_id, product_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
               (store, product))
    result = db.execute("""UPDATE inventory SET quantity=quantity+?
                           WHERE store_id=? AND product_id=? AND quantity+? BETWEEN 0 AND 1000000000
                           RETURNING quantity""", (quantity, store, product, quantity)).fetchone()
    if result is None:
        raise HTTPException(409, "Insufficient stock" if quantity < 0 else "Inventory quantity exceeds the supported limit")
    mid = identifier or uuid4().hex
    cost = unit_cost_minor if unit_cost_minor is not None else db.execute(
        "SELECT cost_minor FROM products WHERE id=?", (product,)
    ).fetchone()[0]
    db.execute("""INSERT INTO inventory_movements
                  (id,store_id,product_id,quantity,balance_after,kind,reason,reference,actor_id,order_id,request_id,
                   recorded_at,unit_cost_minor)
                  VALUES (?,?,?,?,?,?,?,?,?,?,?,coalesce(?,CURRENT_TIMESTAMP),?)""",
               (mid, store, product, quantity, result[0], kind, reason, reference, actor, order, request_id,
                recorded_at, cost))
    return mid, result[0]


def record_stock_change(db, store_id, actor, data, *, recorded_at=None):
    actor.require("inventory.write", store_id)
    prior = db.execute("""SELECT id,balance_after,product_id,quantity,kind,reason,reference
                          FROM inventory_movements WHERE store_id=? AND request_id=?""",
                       (store_id, data.request_id)).fetchone()
    if prior:
        if prior[2:] != (data.product_id, data.quantity, data.kind, data.reason, data.reference):
            raise HTTPException(409, "This request ID was already used for a different stock movement")
        return {"id": prior[0], "balance_after": prior[1]}
    active_record(db, "stores", store_id, "Store")
    active_record(db, "products", data.product_id, "Product")
    if data.quantity == 0 or (data.kind != "adjustment" and data.quantity < 0):
        raise HTTPException(422, "Opening stock and receipts require a positive quantity. Adjustments cannot be zero.")
    if data.kind == "opening" and db.execute(
        "SELECT 1 FROM inventory_movements WHERE store_id=? AND product_id=?", (store_id, data.product_id)
    ).fetchone():
        raise HTTPException(409, "Opening stock is only available before the first movement")
    mid, balance = movement(db, store_id, data.product_id, data.quantity, data.kind, data.reason,
                            data.reference, actor.id, request_id=data.request_id, recorded_at=recorded_at)
    audit(db, "inventory." + data.kind, actor.id, mid)
    event(db, "inventory.changed", store_id, movement=mid, recorded_at=recorded_at)
    return {"id": mid, "balance_after": balance}


def inventory_router(storage, store_sync=None):
    router = APIRouter(prefix="/api/stores/{store_id}/inventory",
                       dependencies=[Depends(store_sync.require_ready)] if store_sync else [])

    @router.get("/workspace")
    def workspace(
        store_id: StoreId, request: Request, q: Search = "", category: Search = "",
        status: Literal["all", "in", "low", "out"] = "all",
        sort: Literal["sku", "name", "quantity_asc", "quantity_desc"] = "sku",
        offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
    ):
        order = {
            "sku": "sku COLLATE NOCASE", "name": "name COLLATE NOCASE",
            "quantity_asc": "quantity", "quantity_desc": "quantity DESC",
        }[sort]
        with storage.read() as db:
            actor = principal(db, request)
            actor.require(read_permission(actor, "inventory.read"), store_id)
            source = """SELECT i.product_id,p.sku,p.name,p.category,p.active,i.quantity,i.threshold,
                              CASE WHEN i.quantity=0 THEN 'out' WHEN i.quantity<=i.threshold THEN 'low'
                                   ELSE 'in' END AS stock_status
                       FROM inventory i JOIN products p ON p.id=i.product_id WHERE i.store_id=?"""
            summary = rows(db.execute(f"""SELECT count(*) AS balances,coalesce(sum(quantity),0) AS units,
                                        count(*) FILTER(WHERE stock_status='low') AS low,
                                        count(*) FILTER(WHERE stock_status='out') AS out_of_stock,
                                        CURRENT_TIMESTAMP AS checked_at FROM ({source})""", (store_id,)))[0]
            categories = [row[0] for row in db.execute(
                f"SELECT DISTINCT category FROM ({source}) ORDER BY category COLLATE NOCASE,category", (store_id,)
            )]
            filtered = f"""FROM ({source}) WHERE (?='' OR category=?) AND (?='all' OR stock_status=?)
                           AND (instr(lower(sku),lower(?))>0 OR instr(lower(name),lower(?))>0)"""
            args = (store_id, category, category, status, status, q, q)
            total = db.execute(f"SELECT count(*) {filtered}", args).fetchone()[0]
            balances = rows(db.execute(
                f"SELECT * {filtered} ORDER BY {order},product_id LIMIT ? OFFSET ?", (*args, limit, offset)
            ))
            return {"summary": summary, "categories": categories, "total": total, "balances": balances}

    @router.get("/workspace/{product_id}")
    def detail(store_id: StoreId, product_id: StoreId, request: Request):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require(read_permission(actor, "inventory.read"), store_id)
            result = rows(db.execute("""SELECT i.product_id,p.sku,p.name,p.category,p.active,i.quantity,i.threshold,
                                               count(m.id) AS movement_count,coalesce(sum(m.quantity),0) AS ledger_quantity,
                                               max(m.recorded_at) AS last_movement_at
                                        FROM inventory i JOIN products p ON p.id=i.product_id
                                        LEFT JOIN inventory_movements m USING(store_id,product_id)
                                        WHERE i.store_id=? AND i.product_id=? GROUP BY i.store_id,i.product_id""",
                                     (store_id, product_id)))
            if not result:
                raise HTTPException(404, "No stock balance found for this product at this store")
            return result[0]

    @router.get("")
    def inventory(store_id: StoreId, request: Request, q: Search = "", low: bool = False, offset: Offset = 0):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require(read_permission(actor, "inventory.read"), store_id)
            return rows(db.execute("""SELECT i.product_id, p.sku, p.name, p.active, i.quantity, i.threshold
                                      FROM inventory i JOIN products p ON p.id=i.product_id
                                      WHERE i.store_id=? AND (?=0 OR i.quantity<=i.threshold)
                                        AND (instr(lower(p.sku),lower(?))>0 OR instr(lower(p.name),lower(?))>0)
                                      ORDER BY p.sku LIMIT ? OFFSET ?""",
                                   (store_id, low, q, q, PAGE_SIZE, offset)))

    @router.get("/movements")
    def history(store_id: StoreId, request: Request, product_id: StoreId | None = None, offset: Offset = 0):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require(read_permission(actor, "inventory.read"), store_id)
            return rows(db.execute("""SELECT m.id, m.product_id, p.sku, p.name, m.quantity, m.balance_after,
                                             m.kind, m.reason, m.reference, m.order_id, m.actor_id, u.username, m.recorded_at
                                      FROM inventory_movements m JOIN products p ON p.id=m.product_id
                                      JOIN users u ON u.id=m.actor_id
                                      WHERE m.store_id=? AND (? IS NULL OR m.product_id=?)
                                      ORDER BY m.recorded_at DESC, m.rowid DESC LIMIT ? OFFSET ?""",
                                   (store_id, product_id, product_id, PAGE_SIZE, offset)))

    @router.post("/movements", status_code=201)
    def change(store_id: StoreId, data: StockChange, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            if store_sync and data.kind == "opening":
                raise HTTPException(403, "Opening stock is installed from the Master catalog")
            result = record_stock_change(db, store_id, actor, data)
            if store_sync:
                from .sync_store import queue_movement

                queue_movement(db, result["id"])
        return result

    @router.put("/{product_id}/threshold")
    def set_threshold(store_id: StoreId, product_id: StoreId, data: Threshold, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            actor.require("inventory.write", store_id)
            if store_sync:
                raise HTTPException(403, "Thresholds are managed by the Master catalog")
            active_record(db, "stores", store_id, "Store")
            active_record(db, "products", product_id, "Product")
            db.execute("""INSERT INTO inventory(store_id, product_id, threshold) VALUES (?, ?, ?)
                          ON CONFLICT(store_id, product_id) DO UPDATE SET threshold=excluded.threshold""",
                       (store_id, product_id, data.threshold))
            audit(db, "inventory.threshold_changed", actor.id, product_id)
        return {"threshold": data.threshold}

    return router
