import json
import math
import random
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import Field, model_validator

from .accounts import Input, NewStore
from .auth import Principal, add_user, audit
from .catalog import Customer, Product, create_customer, create_product
from .ingestion import record_shipment
from .inventory import StockChange, record_stock_change
from .orders import Cancel, Item, Order, post, reverse
from .synthetic_workspace import SYNTHETIC_SOURCE


VERSION = 1
MAX_VISITS = 18_000
ISO_DATE = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
ASSORTMENT = (
    ("Pantry", ("Basmati rice", "Red lentils", "Rolled oats", "Wheat flour", "Chickpeas"), 7500, 41000),
    ("Fresh", ("Bananas", "Tomatoes", "Baby spinach", "Carrots", "Apples"), 2500, 19000),
    ("Dairy", ("Toned milk", "Plain curd", "Paneer", "Salted butter", "Yogurt"), 4500, 26000),
    ("Beverages", ("Assam tea", "Ground coffee", "Lime soda", "Mango juice", "Mineral water"), 1800, 34000),
    ("Snacks", ("Jeera crackers", "Roasted peanuts", "Potato chips", "Sesame bites", "Rusk"), 2200, 14500),
    ("Household", ("Laundry powder", "Dish soap", "Floor cleaner", "Hand wash", "Paper towels"), 4500, 39000),
)
# Pantry/fresh and beverages/snacks are frequent complements. Household shares a basket with pantry.
COMPLEMENTS = (1, 2, 1, 4, 3, 0)
CITIES = ("Pune", "Kolkata", "Jaipur", "Kochi", "Lucknow")


class Simulation(Input):
    seed: Annotated[int, Field(ge=0, le=2_147_483_647)]
    stores: Annotated[int, Field(ge=1, le=5)]
    products: Annotated[int, Field(ge=6, le=150)]
    customers: Annotated[int, Field(ge=1, le=1000)]
    start: ISO_DATE
    end: ISO_DATE
    orders_per_store_day: Annotated[int, Field(ge=1, le=25)]
    scenario: Literal["balanced", "disruption"] = "balanced"

    @property
    def days(self):
        return (date.fromisoformat(self.end) - date.fromisoformat(self.start)).days + 1

    @property
    def opportunities(self):
        return self.days * self.stores * self.orders_per_store_day

    @model_validator(mode="after")
    def limit_volume(self):
        if (date.fromisoformat(self.start).year < 2000 or not 7 <= self.days <= 180
                or date.fromisoformat(self.end) >= datetime.now(timezone.utc).date()):
            raise ValueError("Choose 7–180 complete UTC days from 2000 through yesterday.")
        if self.opportunities * 2 > MAX_VISITS:
            raise ValueError("Reduce stores, days or order intensity to at most 9,000 baseline visits.")
        return self

    def estimate(self):
        return {"days": self.days, "baseline_visits": self.opportunities, "maximum_visits": self.opportunities * 2,
                "maximum_sale_lines": self.opportunities * 8, "truth_rows": self.days * self.stores * self.products}


def simulate(storage, config, run_id, username, password_hash, progress):
    """Write bounded daily transactions into an unpublished, isolated SQLite workspace."""
    rng = random.Random(config.seed)
    namespace = uuid5(NAMESPACE_URL, f"retailos:synthetic:{VERSION}:{config.model_dump_json()}")

    def key(kind, *parts):
        return uuid5(namespace, ":".join((kind, *(str(part) for part in parts)))).hex

    first = date.fromisoformat(config.start)
    days = config.days
    stores = [key("store", i) for i in range(config.stores)]
    customers = [key("customer", i) for i in range(config.customers)]
    catalog = []
    category_lines = [[] for _ in ASSORTMENT]
    for i in range(config.products):
        category_index = i % len(ASSORTMENT)
        category, names, low, high = ASSORTMENT[category_index]
        variant = i // len(ASSORTMENT)
        price = rng.randrange(low // 100, high // 100 + 1) * 100
        cost = price * rng.randint(48, 72) // 100
        product = Product(sku=f"SYN-{i + 1:03}", name=f"{names[variant % len(names)]} · pack {1 + variant // len(names)}",
                          category=category, price_minor=price, cost_minor=cost)
        catalog.append((key("product", i), product))
        category_lines[category_index].append(i)

    weights = [[((i + 3) ** -0.72) * (1.55 if i % len(ASSORTMENT) == s % len(ASSORTMENT) else 1)
                for i in range(config.products)] for s in range(config.stores)]
    thresholds = [[max(2, round(w / sum(profile) * config.orders_per_store_day * 7))
                   for w in profile] for profile in weights]
    balances = [[0] * config.products for _ in stores]
    counts = Counter()

    def add_stock(db, s, i, kind, quantity, day, hour):
        ref = f"SYN-{kind}-{s + 1}-{i + 1}-{day}"
        change = StockChange(product_id=catalog[i][0], request_id=key(ref), kind=kind, quantity=quantity,
                             reason=f"Synthetic {kind}", reference=ref)
        result = record_stock_change(db, stores[s], actor, change, recorded_at=f"{day} {hour}:00:00")
        balances[s][i] = result["balance_after"]
        counts[kind] += 1

    with storage.transaction() as db:
        db.execute("UPDATE analytical_source SET id=? WHERE singleton=1", (SYNTHETIC_SOURCE + run_id,))
        actor_id = add_user(db, username, password_hash)
        db.execute("INSERT INTO user_roles VALUES (?,'owner')", (actor_id,))
        db.execute("INSERT INTO owner_enrollment(singleton) VALUES (1)")
        audit(db, "owner.enrolled", actor_id, actor_id)
        actor = Principal(actor_id, username, ("owner",), (), ())
        for s, store_id in enumerate(stores):
            city = CITIES[s]
            store = NewStore(code=f"SYN-{s + 1:02}", name=f"Synthetic {city} Market", city=city, region="Simulation")
            db.execute("INSERT INTO stores(id,code,name,city,region,active) VALUES (?,?,?,?,?,?)",
                       (store_id, store.code, store.name, store.city, store.region, store.active))
            audit(db, "store.created", actor.id, store_id)
        for pid, product in catalog:
            create_product(db, product, identifier=pid)
            audit(db, "product.created", actor.id, pid)
        for i, customer_id in enumerate(customers):
            joined = first + timedelta(days=i * days // config.customers)
            create_customer(db, Customer(name=f"Synthetic Shopper {i + 1:04}"),
                            identifier=customer_id, registered_at=f"{joined} 07:00:00")
            audit(db, "customer.created", actor.id, customer_id)
        for s, store_id in enumerate(stores):
            for i, (pid, _) in enumerate(catalog):
                reserve = thresholds[s][i]
                opening = reserve * rng.randint(3, 6) + rng.randint(0, 5)
                if config.scenario == "disruption" and i == config.products - 1:
                    opening *= 8
                add_stock(db, s, i, "opening", opening, first, "06")
                db.execute("UPDATE inventory SET threshold=? WHERE store_id=? AND product_id=?", (reserve, store_id, pid))

    previous_prices = [product.price_minor for _, product in catalog]
    with (storage.directory / "truth.jsonl").open("x", encoding="utf-8", newline="\n") as truth:
        for d in range(days):
            day = first + timedelta(days=d)
            progress("generating", d, dict(counts))
            promoted = [(d + i * 3) % 28 < 4 for i in range(config.products)]
            prices = [product.price_minor * 85 // 100 if promoted[i] else product.price_minor
                      for i, (_, product) in enumerate(catalog)]
            eligible = min(config.customers, ((d + 1) * config.customers + days - 1) // days)
            weekend = day.weekday() >= 5
            season = 1 + (0.16 * math.sin(day.timetuple().tm_yday * math.tau / 365)
                          if days >= 60 else 0)
            shock = "normal"
            if d == days // 3:
                shock = "spike"
            elif d == 2 * days // 3:
                shock = "drop"
            disrupted = config.scenario == "disruption" and days // 3 <= d < days // 3 + max(3, days // 12)
            with storage.transaction() as db:
                for i, price in enumerate(prices):
                    if price != previous_prices[i]:
                        pid, _ = catalog[i]
                        db.execute("UPDATE products SET price_minor=? WHERE id=?", (price, pid))
                        audit(db, "product.price_changed", actor.id, pid)
                for s, store_id in enumerate(stores):
                    opening = balances[s].copy()
                    demand, sold, returned = Counter(), Counter(), Counter()
                    profile = [w * (1.65 if promoted[i] else 1) for i, w in enumerate(weights[s])]
                    for i, reserve in enumerate(thresholds[s]):
                        if balances[s][i] <= reserve and (d + i + s) % 3 == 0 and not (disrupted and i < 3):
                            add_stock(db, s, i, "receipt", reserve * rng.randint(3, 5) + rng.randint(0, 5), day, "08")
                    if d % 7 == s % 7 and d + 3 < days:
                        delivered = day + timedelta(days=rng.choice((1, 2, 2, 3, 4, 6)))
                        record_shipment(db, actor, store_id, {
                            "shipped_date": str(day), "promised_date": str(day + timedelta(days=3)),
                            "delivered_date": str(delivered) if delivered <= date.fromisoformat(config.end) else "",
                        }, identifier=key("shipment", s, d))
                        counts["shipments"] += 1
                    intensity = config.orders_per_store_day
                    variation = {"spike": 1.65, "drop": 0.48, "normal": 1}[shock]
                    visits = min(2 * intensity, max(1, round(intensity * season * variation *
                                                            (1.27 if weekend else 0.91) * rng.uniform(0.78, 1.22))))
                    returns = []
                    for visit in range(visits):
                        counts["visits"] += 1
                        anchor = rng.choices(range(config.products), weights=profile, k=1)[0]
                        basket = {anchor}
                        if rng.random() < 0.76:
                            complement = category_lines[COMPLEMENTS[anchor % len(ASSORTMENT)]]
                            basket.add(rng.choices(complement, weights=[profile[i] for i in complement], k=1)[0])
                        basket.update(rng.choices(range(config.products), weights=profile, k=rng.choice((0, 1, 1, 2))))
                        lines = []
                        for i in sorted(basket):
                            requested = rng.choices((1, 2, 3), weights=(76, 20, 4), k=1)[0]
                            demand[i] += requested
                            quantity = min(requested, balances[s][i])
                            if quantity:
                                lines.append(Item(product_id=catalog[i][0], quantity=quantity))
                                sold[i] += quantity
                                balances[s][i] -= quantity
                        if not lines:
                            continue
                        shopper = None
                        if rng.random() >= 0.22:
                            index = (rng.randrange(eligible) if rng.random() < 0.36
                                     else min(rng.randrange(eligible), rng.randrange(eligible)))
                            shopper = customers[index]
                        order_id = key("order", s, d, visit)
                        at = f"{day} {9 + visit // 6:02}:{(visit % 6) * 10:02}:00"
                        post(db, store_id, actor, Order(request_id=order_id, customer_id=shopper, items=lines),
                             recorded_at=at, identifier=order_id)
                        counts["orders"] += 1
                        counts["lines"] += len(lines)
                        if rng.random() < 0.026 or (d == 1 and s == 0 and visit == 0):
                            returns.append((order_id, lines))
                    index_by_id = {pid: i for i, (pid, _) in enumerate(catalog)}
                    for index, (order_id, lines) in enumerate(returns):
                        reverse(db, store_id, order_id, actor, Cancel(reason="Synthetic whole-order return"),
                                recorded_at=f"{day} 21:{index:02}:00", identifier=key("return", order_id))
                        for line in lines:
                            i = index_by_id[line.product_id]
                            returned[i] += line.quantity
                            balances[s][i] += line.quantity
                        counts["reversals"] += 1
                    for i, (pid, product) in enumerate(catalog):
                        unfilled = demand[i] - sold[i]
                        counts["unfulfilled_units"] += unfilled
                        truth.write(json.dumps({
                            "date": str(day), "store": store_id, "product": pid,
                            "requested": demand[i], "sold": sold[i], "unfulfilled": unfilled, "returned": returned[i],
                            "opening": opening[i], "closing": balances[s][i], "price_minor": prices[i],
                            "cost_minor": product.cost_minor, "promotion": promoted[i],
                            "demand_event": shock, "supply_disruption": disrupted and i < 3,
                        }, separators=(",", ":")) + "\n")
            previous_prices = prices
    progress("reconciling", days, dict(counts))
    return reconcile(storage, config, counts)


def reconcile(storage, config, counts):
    with storage.read() as db:
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Generated references failed validation")
        checks = (
            ("""SELECT count(*) FROM inventory i LEFT JOIN (
                    SELECT store_id, product_id, sum(quantity) AS total FROM inventory_movements
                    GROUP BY store_id, product_id) m USING(store_id, product_id)
                 WHERE i.quantity<>coalesce(m.total,0) OR i.quantity<0""", ()),
            ("""SELECT count(*) FROM (
                    SELECT recorded_at,balance_after,sum(quantity) OVER (
                        PARTITION BY store_id,product_id ORDER BY recorded_at,rowid ROWS UNBOUNDED PRECEDING) AS running
                    FROM inventory_movements)
                 WHERE running<>balance_after OR running<0 OR date(recorded_at) NOT BETWEEN ? AND ?""",
             (config.start, config.end)),
            ("""SELECT count(*) FROM orders o LEFT JOIN customers c ON c.id=o.customer_id
                 WHERE date(o.posted_at) NOT BETWEEN ? AND ? OR c.registered_at>o.posted_at
                 OR o.total_minor<>coalesce((SELECT sum(i.quantity*i.price_minor) FROM order_items i WHERE i.order_id=o.id),-1)""",
             (config.start, config.end)),
            ("""SELECT count(*) FROM shipments WHERE shipped_date<? OR promised_date>?
                 OR shipped_date>promised_date OR delivered_date<shipped_date OR delivered_date>?""",
             (config.start, config.end, config.end)),
            ("""SELECT count(*) FROM order_items i JOIN orders o ON o.id=i.order_id
                 LEFT JOIN order_reversals r ON r.order_id=o.id
                 LEFT JOIN inventory_movements s ON s.order_id=o.id AND s.product_id=i.product_id AND s.kind='sale'
                 LEFT JOIN inventory_movements m ON m.order_id=o.id AND m.product_id=i.product_id AND m.kind='reversal'
                 WHERE s.id IS NULL OR s.quantity<>-i.quantity OR s.unit_cost_minor<>i.cost_minor OR s.recorded_at<>o.posted_at
                 OR (r.id IS NOT NULL AND (m.id IS NULL OR m.quantity<>i.quantity OR r.reversed_at<o.posted_at
                     OR m.recorded_at<>r.reversed_at OR date(r.reversed_at) NOT BETWEEN ? AND ?))""", (config.start, config.end)),
        )
        if any(db.execute(sql, args).fetchone()[0] for sql, args in checks):
            raise RuntimeError("Generated inventory or order totals did not reconcile")
        movements = db.execute("SELECT count(*) FROM inventory_movements").fetchone()[0]
        net, gross_profit = db.execute("""SELECT coalesce(sum((CASE WHEN r.id IS NULL THEN 1 ELSE 0 END)
                                              * i.quantity*i.price_minor),0),
                                           coalesce(sum((CASE WHEN r.id IS NULL THEN 1 ELSE 0 END)
                                              * i.quantity*(i.price_minor-i.cost_minor)),0)
                                      FROM order_items i LEFT JOIN order_reversals r ON r.order_id=i.order_id""").fetchone()
    return {**counts, "stores": config.stores, "products": config.products, "customers": config.customers,
            "movements": movements, "stock_balances": config.stores * config.products,
            "net_revenue_minor": net, "gross_profit_minor": gross_profit, "reconciled": True}
