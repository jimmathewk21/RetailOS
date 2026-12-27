import time

from fastapi import HTTPException

from .catalog import rows


def contact_state(last_contact, now):
    if last_contact is None:
        return "unknown"
    age = now - last_contact
    if age <= 10:
        return "online"
    return "recent" if age <= 120 else "stale"


def master_operations(db):
    now = int(time.time())
    stores = rows(db.execute("""WITH catalog AS (
        SELECT store_id,max(revision) AS published_revision FROM sync_catalogs GROUP BY store_id
    ), sales AS (
        SELECT o.store_id,count(*) AS posted_orders,count(r.id) AS reversals,
               coalesce(sum(o.total_minor) FILTER(WHERE r.id IS NULL),0) AS revenue_minor
        FROM orders o LEFT JOIN order_reversals r ON r.order_id=o.id GROUP BY o.store_id
    ), stock AS (
        SELECT store_id,count(*) AS balances,sum(quantity) AS units,
               count(*) FILTER(WHERE quantity<=threshold) AS at_or_below_threshold
        FROM inventory GROUP BY store_id
    )
    SELECT s.id,s.name,s.code,s.city,s.active,d.id AS device_id,d.revoked_at,d.last_contact,
           p.last_sync,p.pending,p.error AS blocked_reason,p.blocked_event,
           coalesce(c.published_revision,0) AS published_revision,
           coalesce(p.catalog_revision,0) AS applied_revision,
           coalesce(sales.posted_orders,0) AS posted_orders,coalesce(sales.reversals,0) AS reversals,
           coalesce(sales.revenue_minor,0) AS revenue_minor,
           coalesce(stock.balances,0) AS balances,coalesce(stock.units,0) AS units,
           coalesce(stock.at_or_below_threshold,0) AS at_or_below_threshold
    FROM stores s LEFT JOIN network_devices d ON d.store_id=s.id
    LEFT JOIN sync_device_progress p ON p.device_id=d.id LEFT JOIN catalog c ON c.store_id=s.id
    LEFT JOIN sales ON sales.store_id=s.id LEFT JOIN stock ON stock.store_id=s.id ORDER BY s.name,s.code"""))
    for store in stores:
        store["contact_state"] = ("revoked" if store["revoked_at"] else "inactive" if not store["active"]
                                  else contact_state(store["last_contact"], now))
    enrolled = sum(store["device_id"] is not None and store["revoked_at"] is None for store in stores)
    return {
        "checked_at": now,
        "counts": {"stores": len(stores), "enrolled": enrolled,
                   "revoked": sum(store["revoked_at"] is not None for store in stores),
                   "blocked": sum(store["blocked_reason"] is not None for store in stores)},
        "stores": stores,
    }


def store_summary(db, store):
    if not db.execute("SELECT 1 FROM stores WHERE id=?", (store,)).fetchone():
        raise HTTPException(404, "Store not found")
    return {
        "inventory": rows(db.execute("""SELECT i.product_id,p.sku,p.name,i.quantity,i.threshold
            FROM inventory i JOIN products p ON p.id=i.product_id WHERE i.store_id=? ORDER BY p.sku""", (store,))),
        "payments": rows(db.execute("""SELECT p.method,count(*) AS posted_count,
            sum(p.amount_minor) AS posted_minor,
            coalesce(sum(p.amount_minor) FILTER(WHERE r.id IS NULL),0) AS net_minor
            FROM order_payments p JOIN orders o ON o.id=p.order_id LEFT JOIN order_reversals r ON r.order_id=o.id
            WHERE o.store_id=? GROUP BY p.method ORDER BY p.method""", (store,))),
    }
