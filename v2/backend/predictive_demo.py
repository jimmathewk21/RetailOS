from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request

from .auth import audit, principal
from .catalog import Product, create_product, owner
from .ingestion import stable_request
from .inventory import event, movement
from .orders import Item, Order, post


def seed_predictive(db, actor, today):
    if db.execute("SELECT 1 FROM predictive_demo_stores LIMIT 1").fetchone():
        return {"created": False}
    sku = "ML-DEMO-TEA"
    codes = ("ML-DEMO-COAST", "ML-DEMO-HILL")
    if db.execute("SELECT 1 FROM products WHERE sku=?", (sku,)).fetchone() or db.execute(
        "SELECT 1 FROM stores WHERE code IN (?,?)", codes
    ).fetchone():
        raise HTTPException(409, "A catalog record uses a reserved ML-DEMO code")
    pid = create_product(db, Product(sku=sku, name="ML Demo Tea", category="Synthetic demand",
                                     cost_minor=6500, price_minor=10500))
    audit(db, "product.created", actor.id, pid)
    length = 175
    start = today - timedelta(days=length)
    for index, (code, location, refill) in enumerate(zip(codes, ("Coast", "Hill"), (72, 22))):
        store = uuid4().hex
        db.execute("INSERT INTO stores(id,code,name,city,region) VALUES (?,?,?,?,?)",
                   (store, code, "ML Demo " + location, location, "Synthetic"))
        audit(db, "store.created", actor.id, store)
        db.execute("INSERT INTO predictive_demo_stores VALUES (?)", (store,))
        stock = 0
        for offset in range(length):
            day = start + timedelta(days=offset)
            week = offset // 7
            if offset % 7 == 0:
                qty = max(0, refill + (week % 3) - stock)
                if qty:
                    kind = "opening" if offset == 0 else "receipt"
                    when = f"{day} 08:00:00"
                    mid, stock = movement(db, store, pid, qty, kind, "Synthetic weekly replenishment",
                                          f"{code}-{day}", actor.id, recorded_at=when)
                    audit(db, "inventory." + kind, actor.id, mid)
                    event(db, "inventory.changed", store, movement=mid, recorded_at=when)
            # Keep the weekly demand phase relative to replenishment stable across install dates.
            seasonal_day = (offset + 1) % 7
            demand = (2 + (seasonal_day >= 4) * 3 + (week % 6 >= 3)
                      + ((offset * 17 + index) % 7 == 0))
            if index == 0 and offset in (length - 10, length - 3):
                demand += 20
            if index == 0 and offset % 19 == 4:
                demand = 0
            sold = min(stock, demand)
            if sold:
                post(db, store, actor, Order(request_id=stable_request("ml-demo", f"{code}-{day}"),
                                             items=[Item(product_id=pid, quantity=sold)]),
                     recorded_at=f"{day} 15:00:00")
                stock -= sold
        db.execute("UPDATE inventory SET threshold=4 WHERE store_id=? AND product_id=?", (store, pid))
    audit(db, "predictive_demo.installed", actor.id)
    return {"created": True}


def predictive_demo_router(storage):
    router = APIRouter(prefix="/api/predictive")

    @router.post("/demo")
    def install(request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            return seed_predictive(db, actor, datetime.now(timezone.utc).date())

    return router
