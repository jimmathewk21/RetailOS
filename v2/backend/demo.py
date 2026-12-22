from uuid import uuid4

from fastapi import APIRouter, Request

from .auth import audit, principal
from .catalog import Customer, Product, create_customer, create_product, owner
from .inventory import event, movement


def demo_router(storage):
    router = APIRouter(prefix="/api")

    @router.post("/demo")
    def install(request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if db.execute("SELECT 1 FROM demo_installation").fetchone():
                return {"created": False}
            store = uuid4().hex
            suffix = store[:12].upper()
            db.execute("""INSERT INTO stores(id,code,name,city,region) VALUES (?,?,?,?,?)""",
                       (store, "DEMO-" + suffix, "Demo Market", "Pune", "West"))
            audit(db, "store.created", actor.id, store)
            for code, name, category, cost, price, quantity in (
                ("TEA", "Demo Assam Tea", "Grocery", 6500, 10125, 10),
                ("SOAP", "Demo Bar Soap", "Home", 3250, 5500, 8),
                ("BAG", "Demo Cotton Bag", "Accessories", 7500, 12000, 12),
            ):
                pid = create_product(db, Product(sku=f"DEMO-{code}-{suffix}", name=name, category=category,
                                                 cost_minor=cost, price_minor=price))
                audit(db, "product.created", actor.id, pid)
                mid, _ = movement(db, store, pid, quantity, "opening", "Synthetic demonstration stock",
                                  "Demo " + suffix, actor.id)
                db.execute("UPDATE inventory SET threshold=2 WHERE store_id=? AND product_id=?", (store, pid))
                audit(db, "inventory.opening", actor.id, mid)
                event(db, "inventory.changed", store, movement=mid)
            customer = create_customer(db, Customer(name="Demo Customer"))
            audit(db, "customer.created", actor.id, customer)
            db.execute("INSERT INTO demo_installation(singleton) VALUES (1)")
            audit(db, "demo.installed", actor.id, store)
        return {"created": True}

    return router
