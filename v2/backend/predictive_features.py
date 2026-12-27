from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from .analytics import records
from .synthetic_workspace import SYNTHETIC_SOURCE


HISTORY_DAYS = 210
PAIR_LIMIT = 16


def synthetic_stores(source):
    # Opening-ledger provenance survives Store renames in older demonstration workspaces.
    return {row[0] for row in source.execute("""SELECT store_id FROM predictive_demo_stores
        UNION SELECT store_id FROM inventory_movements WHERE kind='opening'
        AND reason IN ('Synthetic demonstration stock','Synthetic BI opening stock')""")}


@dataclass(frozen=True)
class Day:
    date: date
    demand: int | None
    revenue: int | None
    stock: int | None
    stocked_out: bool | None
    replenished: int
    sold: int | None = None
    observed_revenue: int | None = None


def calendar(start, end, opening, sales, movements):
    """Do not impute demand when stock coverage is absent or inventory hit zero."""
    series = []
    stock = opening
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        events = movements.get(day, ())
        known = stock is not None
        hit_zero = stock == 0 or any(balance == 0 for balance, _ in events)
        usable = known and not hit_zero
        units, revenue = sales.get(day, (0, 0))
        if events:
            stock = events[-1][0]
        series.append(Day(day, units if usable else None, revenue if usable else None, stock,
                          hit_zero if known else None, sum(qty for _, qty in events if qty > 0),
                          units if usable or day in sales else None, revenue if day in sales else None))
    return series


def load_snapshot(target, source, *, network=False, synthetic_end=None):
    checkpoint = target.execute("""SELECT source_id,source_revision,published_at
                                   FROM publication_checkpoint WHERE (?=false OR projection_version=2)""",
                                [network]).fetchone()
    current = source.execute("SELECT id,revision FROM analytical_source").fetchone()
    if not checkpoint or checkpoint[:2] != current:
        return None
    end = datetime.fromisoformat(checkpoint[2]).date() - timedelta(days=1)
    if synthetic_end:
        end = min(end, date.fromisoformat(synthetic_end))
    start = end - timedelta(days=HISTORY_DAYS - 1)
    assignment = ("JOIN fact_catalog_assignment c ON c.store_id=i.store_id AND c.product_id=i.product_id"
                  if network else "")
    active = "c.active" if network else "p.active"
    pairs = records(target, f"""SELECT i.store_id,i.product_id,i.quantity AS stock,i.threshold,
                                    p.name AS product,p.cost_minor,s.name AS store, p.category
                             FROM fact_inventory i JOIN dim_product p ON p.id=i.product_id
                             JOIN dim_store s ON s.id=i.store_id
                             LEFT JOIN (
                               SELECT store_id,product_id,count(*) AS activity FROM fact_sales
                               WHERE business_date BETWEEN ? AND ? AND kind='order.posted'
                               GROUP BY store_id,product_id
                             ) a ON a.store_id=i.store_id AND a.product_id=i.product_id
                             {assignment}
                             WHERE {active} AND s.active ORDER BY coalesce(a.activity,0) DESC,i.store_id,i.product_id
                             LIMIT ?""", [start, end, PAIR_LIMIT + 1])
    limited = len(pairs) > PAIR_LIMIT
    demo = synthetic_stores(source)
    for pair in pairs[:PAIR_LIMIT]:
        store, product = pair["store_id"], pair["product_id"]
        history = target.execute("""SELECT business_date,sum(quantity),sum(revenue_minor) FROM fact_sales
                                   WHERE store_id=? AND product_id=? AND business_date BETWEEN ? AND ?
                                     AND kind='order.posted' GROUP BY business_date""",
                                 [store, product, start, end]).fetchall()
        opening = target.execute("""SELECT balance_after FROM fact_inventory_movements
                                   WHERE store_id=? AND product_id=? AND business_date<?
                                   ORDER BY occurred_at DESC,movement_sequence DESC LIMIT 1""",
                                 [store, product, start]).fetchone()
        movements = {}
        for day, balance, replenished in target.execute("""SELECT business_date,balance_after,
                        CASE WHEN kind IN ('opening','receipt') THEN quantity ELSE 0 END
                        FROM fact_inventory_movements WHERE store_id=? AND product_id=? AND business_date BETWEEN ? AND ?
                        ORDER BY occurred_at,movement_sequence""", [store, product, start, end]).fetchall():
            movements.setdefault(day, []).append((balance, replenished))
        pair["days"] = calendar(start, end, opening[0] if opening else None,
                                {day: (int(qty), int(revenue)) for day, qty, revenue in history}, movements)
        receipt = target.execute("""SELECT max(business_date) FROM fact_inventory_movements
                                    WHERE store_id=? AND product_id=? AND kind IN ('receipt','opening')
                                      AND business_date<=?""", [store, product, end]).fetchone()[0]
        pair["days_since_receipt"] = (end - receipt).days if receipt else None
        pair["synthetic"] = current[0].startswith(SYNTHETIC_SOURCE) or store in demo
    return {"source_id": checkpoint[0], "revision": checkpoint[1], "published_at": checkpoint[2],
            "pairs": pairs[:PAIR_LIMIT], "limited": limited}


def age_days(published_at):
    return (datetime.now(timezone.utc).date() - datetime.fromisoformat(published_at).date()).days
