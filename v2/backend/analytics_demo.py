from datetime import date, datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request

from .auth import audit, principal
from .catalog import Customer, Product, create_customer, create_product, owner
from .ingestion import apply_record, stable_request
from .inventory import event, movement
from .orders import Cancel, Item, Order, post, reverse


def shift_month(day, delta):
    year, month = divmod(day.year * 12 + day.month - 1 + delta, 12)
    return date(year, month + 1, 1)


def seed(db, actor, today):
    existing = db.execute("SELECT start_date,end_date FROM analytics_demo_installation").fetchone()
    if existing:
        return {"created": False, "start": existing[0], "end": existing[1]}
    early, middle, latest = (shift_month(today, offset) for offset in (-4, -3, -1))
    end = today.replace(day=1) - timedelta(days=1)
    stores = {}
    for key, city, region in (("east", "Kolkata", "East"), ("west", "Pune", "West")):
        code = "BI-DEMO-" + key.upper()
        if db.execute("SELECT 1 FROM stores WHERE code=?", (code,)).fetchone():
            raise HTTPException(409, "A store already uses a reserved BI-DEMO code")
        sid = uuid4().hex
        db.execute("INSERT INTO stores(id,code,name,city,region) VALUES (?,?,?,?,?)",
                   (sid, code, "BI Demo " + region, city, region))
        audit(db, "store.created", actor.id, sid)
        stores[key] = sid
    products = {}
    for key, name, category, cost, price in (
        ("tea", "BI Demo Tea", "Grocery", 100, 250),
        ("soap", "BI Demo Soap", "Home", 50, 120),
    ):
        sku = "BI-DEMO-" + key.upper()
        if db.execute("SELECT 1 FROM products WHERE sku=?", (sku,)).fetchone():
            raise HTTPException(409, "A product already uses a reserved BI-DEMO SKU")
        pid = create_product(db, Product(sku=sku, name=name, category=category, cost_minor=cost, price_minor=price))
        audit(db, "product.created", actor.id, pid)
        products[key] = pid
    customers = {}
    opening_time = f"{early} 08:00:00"
    for name in ("Asha", "Biren", "Charu"):
        cid = create_customer(db, Customer(name="BI Demo " + name), registered_at=opening_time)
        audit(db, "customer.created", actor.id, cid)
        customers[name] = cid
    for store, product, quantity, threshold in (
        ("east", "tea", 20, 3), ("east", "soap", 10, 8), ("west", "tea", 15, 9), ("west", "soap", 2, 1),
    ):
        sid, pid = stores[store], products[product]
        mid, _ = movement(db, sid, pid, quantity, "opening", "Synthetic BI opening stock",
                          f"BI-DEMO-{store}-{product}", actor.id, recorded_at=opening_time)
        db.execute("UPDATE inventory SET threshold=? WHERE store_id=? AND product_id=?", (threshold, sid, pid))
        audit(db, "inventory.opening", actor.id, mid)
        event(db, "inventory.changed", sid, movement=mid, recorded_at=opening_time)
    orders = {}
    for number, day, hour, store, customer, lines in (
        (1, early.replace(day=2), 10, "east", "Asha", (("tea", 2), ("soap", 1))),
        (2, early.replace(day=2), 12, "east", "Asha", (("tea", 1),)),
        (3, middle.replace(day=5), 10, "west", "Biren", (("tea", 4), ("soap", 2))),
        (4, middle.replace(day=9), 10, "east", "Asha", (("soap", 2),)),
        (5, latest.replace(day=3), 10, "west", "Asha", (("tea", 3),)),
        (6, latest.replace(day=4), 10, "east", "Charu", (("soap", 1),)),
        (7, latest.replace(day=5), 10, "east", None, (("tea", 1),)),
    ):
        data = Order(request_id=stable_request("bi-demo", str(number)), customer_id=customers.get(customer),
                     items=[Item(product_id=products[product], quantity=qty) for product, qty in lines])
        orders[number] = post(db, stores[store], actor, data, recorded_at=f"{day} {hour:02}:00:00")
    reverse(db, stores["east"], orders[4], actor, Cancel(reason="Synthetic BI returned order"),
            recorded_at=f"{latest.replace(day=8)} 11:00:00")
    for key, store, shipped, promised, delivered in (
        ("one", "east", 2, 5, 4), ("two", "west", 3, 6, 9), ("three", "east", 4, 7, None),
    ):
        apply_record(db, actor, "shipments", key, [{
            "store_code": "BI-DEMO-" + store.upper(), "shipped_date": str(latest.replace(day=shipped)),
            "promised_date": str(latest.replace(day=promised)),
            "delivered_date": str(latest.replace(day=delivered)) if delivered else "",
        }])
    db.execute("INSERT INTO analytics_demo_installation VALUES (1,?,?)", (early.isoformat(), end.isoformat()))
    audit(db, "analytics_demo.installed", actor.id)
    return {"created": True, "start": early, "end": end}


def analytics_demo_router(storage):
    router = APIRouter(prefix="/api/analytics")

    @router.post("/demo")
    def install(request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            return seed(db, actor, datetime.now(timezone.utc).date())

    return router
