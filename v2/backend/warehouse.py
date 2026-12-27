import asyncio
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from .auth import principal
from .catalog import owner


log = logging.getLogger("retailos")

# The projection contracts specify destination columns in exactly the source query order.
PROJECTIONS = (
    ("dim_product", "id VARCHAR PRIMARY KEY, sku VARCHAR, name VARCHAR, category VARCHAR, cost_minor BIGINT, price_minor BIGINT, active BOOLEAN",
     "SELECT id, sku, name, category, cost_minor, price_minor, active FROM products"),
    ("dim_store", "id VARCHAR PRIMARY KEY, code VARCHAR, name VARCHAR, city VARCHAR, region VARCHAR, active BOOLEAN",
     "SELECT id, code, name, city, region, active FROM stores"),
    ("dim_customer", "id VARCHAR PRIMARY KEY, registered_at TIMESTAMP, active BOOLEAN",
     "SELECT id, registered_at, active FROM customers"),
    ("fact_sales", """event_id VARCHAR, order_id VARCHAR, product_id VARCHAR, store_id VARCHAR, customer_id VARCHAR,
       occurred_at TIMESTAMP, business_date DATE, kind VARCHAR, quantity BIGINT, price_minor BIGINT, cost_minor BIGINT,
       revenue_minor BIGINT, extended_cost_minor BIGINT, sku_at_sale VARCHAR, name_at_sale VARCHAR,
       PRIMARY KEY(event_id, product_id)""",
     """SELECT e.id, o.id, i.product_id, o.store_id, o.customer_id,
       CASE WHEN e.kind='order.posted' THEN o.posted_at ELSE r.reversed_at END,
       date(CASE WHEN e.kind='order.posted' THEN o.posted_at ELSE r.reversed_at END),
       e.kind, (CASE WHEN e.kind='order.posted' THEN 1 ELSE -1 END)*i.quantity,
       i.price_minor, i.cost_minor,
       (CASE WHEN e.kind='order.posted' THEN 1 ELSE -1 END)*i.quantity*i.price_minor,
       (CASE WHEN e.kind='order.posted' THEN 1 ELSE -1 END)*i.quantity*i.cost_minor,
       i.sku, i.name
       FROM retail_events e JOIN orders o ON o.id=e.order_id JOIN order_items i ON i.order_id=o.id
       LEFT JOIN order_reversals r ON r.order_id=o.id WHERE e.kind IN ('order.posted','order.reversed')"""),
    ("fact_inventory", """store_id VARCHAR, product_id VARCHAR, quantity BIGINT, threshold BIGINT,
       PRIMARY KEY(store_id, product_id)""",
     "SELECT store_id, product_id, quantity, threshold FROM inventory"),
    ("fact_inventory_movements", """id VARCHAR PRIMARY KEY, store_id VARCHAR, product_id VARCHAR, order_id VARCHAR,
       kind VARCHAR, quantity BIGINT, balance_after BIGINT, occurred_at TIMESTAMP, business_date DATE,
       movement_sequence BIGINT, unit_cost_minor BIGINT""",
     """SELECT id, store_id, product_id, order_id, kind, quantity, balance_after, recorded_at, date(recorded_at),
       rowid, unit_cost_minor FROM inventory_movements"""),
    ("fact_shipments", """id VARCHAR PRIMARY KEY, store_id VARCHAR, shipped_date DATE, promised_date DATE, delivered_date DATE""",
     "SELECT id, store_id, shipped_date, promised_date, delivered_date FROM shipments"),
)
CATALOG_PROJECTION = (
    "fact_catalog_assignment", "store_id VARCHAR, product_id VARCHAR, active BOOLEAN, PRIMARY KEY(store_id,product_id)",
    """SELECT d.store_id,json_extract(item.value,'$.id'),json_extract(item.value,'$.active')
       FROM sync_device_progress p JOIN network_devices d ON d.id=p.device_id
       JOIN sync_catalogs c ON c.store_id=d.store_id AND c.revision=p.catalog_revision
       CROSS JOIN json_each(c.catalog,'$.products') item""",
)
HISTORIES = {
    "dim_product": ("sku", "name", "category", "cost_minor", "price_minor", "active"),
    "dim_customer": ("registered_at", "active"),
}
DATE_LIMITS = """SELECT min(d), max(d) FROM (
    SELECT business_date AS d FROM fact_sales UNION ALL
    SELECT business_date FROM fact_inventory_movements UNION ALL
    SELECT CAST(registered_at AS DATE) FROM dim_customer UNION ALL
    SELECT shipped_date FROM fact_shipments UNION ALL SELECT promised_date FROM fact_shipments UNION ALL
    SELECT delivered_date FROM fact_shipments UNION ALL SELECT CAST(? AS DATE)
)"""


class Warehouse:
    def __init__(self, storage, *, network=False):
        self.storage = storage
        self.projections = (*PROJECTIONS, CATALOG_PROJECTION) if network else PROJECTIONS
        self.projection_version = 2 if network else 1
        self.last_failure = None

    def initialize(self):
        with self.storage.publication() as target:
            for name, ddl, _ in self.projections:
                target.execute(f"CREATE TABLE IF NOT EXISTS {name} ({ddl})")
            target.execute("ALTER TABLE fact_inventory_movements ADD COLUMN IF NOT EXISTS unit_cost_minor BIGINT")
            target.execute("""CREATE TABLE IF NOT EXISTS dim_date (
                              date DATE PRIMARY KEY, year INTEGER, month INTEGER, day INTEGER, iso_weekday INTEGER)""")
            target.execute("""CREATE TABLE IF NOT EXISTS publication_checkpoint (
                              singleton INTEGER PRIMARY KEY CHECK(singleton=1), source_id VARCHAR,
                              source_revision BIGINT, event_sequence BIGINT, published_at VARCHAR)""")
            target.execute("ALTER TABLE publication_checkpoint ADD COLUMN IF NOT EXISTS projection_version INTEGER DEFAULT 1")
            for name in HISTORIES:
                target.execute(f"""CREATE TABLE IF NOT EXISTS {name}_history AS
                                   SELECT *, 0::BIGINT AS source_revision, NULL::TIMESTAMP AS observed_at
                                   FROM {name} WHERE FALSE""")
                target.execute(f"""CREATE UNIQUE INDEX IF NOT EXISTS {name}_history_key
                                   ON {name}_history(id, source_revision)""")

    def status(self):
        # Status and publication take database locks in the same order.
        with self.storage.analytical_read() as target, self.storage.read() as source:
            source_id, revision = source.execute("SELECT id,revision FROM analytical_source").fetchone()
            checkpoint = target.execute("""SELECT source_id,source_revision,event_sequence,published_at,projection_version
                                           FROM publication_checkpoint""").fetchone()
            return {
                "source_revision": revision,
                "published_revision": checkpoint[1] if checkpoint else None,
                "event_sequence": checkpoint[2] if checkpoint else None,
                "published_at": checkpoint[3] if checkpoint else None,
                "pending": not checkpoint or checkpoint[:2] != (source_id, revision) or checkpoint[4] != self.projection_version,
                "last_failure": self.last_failure,
            }

    def publish(self):
        try:
            updated = self.refresh_snapshot()
        except Exception as exc:
            self.last_failure = datetime.now(timezone.utc).isoformat()
            log.warning("warehouse.publication_failed kind=%s", type(exc).__name__)
            raise
        self.last_failure = None
        return updated

    def refresh_snapshot(self):
        # Acquire the single writer before taking the SQLite snapshot so successive jobs
        # cannot publish an older snapshot over a newer one.
        with self.storage.publication() as target, self.storage.read() as source:
            source_id, revision = source.execute("SELECT id,revision FROM analytical_source").fetchone()
            checkpoint = target.execute("SELECT source_id,source_revision,projection_version FROM publication_checkpoint").fetchone()
            if checkpoint == (source_id, revision, self.projection_version):
                return False
            started_at = datetime.now(timezone.utc)
            max_event, unknown = source.execute("""SELECT coalesce(max(sequence),0),
                                                  count(CASE WHEN version<>1 THEN 1 END) FROM retail_events""").fetchone()
            if unknown:
                raise RuntimeError("Unsupported retail event version")
            if checkpoint and (checkpoint[0] != source_id or checkpoint[1] > revision):
                for name in HISTORIES:
                    target.execute(f"DELETE FROM {name}_history")
            for name, _, sql in self.projections:
                target.execute(f"DELETE FROM {name}")
                cursor = source.execute(sql)
                columns = len(cursor.description)
                placeholders = "(" + ",".join(["?"] * columns) + ")"
                while batch := cursor.fetchmany(250):
                    values = ",".join([placeholders] * len(batch))
                    target.execute(f"INSERT INTO {name} VALUES {values}", [value for row in batch for value in row])
            for name, fields in HISTORIES.items():
                changed = " OR ".join(f"p.{column} IS DISTINCT FROM d.{column}" for column in fields)
                target.execute(f"""INSERT INTO {name}_history
                                   SELECT d.*, ?, ? FROM {name} d LEFT JOIN (
                                       SELECT * FROM {name}_history QUALIFY row_number() OVER
                                           (PARTITION BY id ORDER BY source_revision DESC)=1
                                   ) p ON p.id=d.id WHERE p.id IS NULL OR {changed}""",
                               [revision, started_at.replace(tzinfo=None)])
            self.reconcile(source, target)
            first, last = target.execute(DATE_LIMITS, [started_at.date()]).fetchone()
            target.execute("DELETE FROM dim_date")
            target.execute("""INSERT INTO dim_date SELECT CAST(d AS DATE), year(d), month(d), day(d), isodow(d)
                              FROM generate_series(CAST(? AS DATE), CAST(? AS DATE), INTERVAL 1 DAY) AS t(d)""",
                           [first, last])
            target.execute("DELETE FROM publication_checkpoint")
            target.execute("INSERT INTO publication_checkpoint VALUES (1, ?, ?, ?, ?, ?)",
                           [source_id, revision, max_event, started_at.isoformat(), self.projection_version])
        return True

    @staticmethod
    def reconcile(source, target):
        expected = source.execute("""SELECT count(*), count(r.id), coalesce(sum(o.total_minor),0),
                                     coalesce(sum(CASE WHEN r.id IS NOT NULL THEN o.total_minor ELSE 0 END),0)
                                     FROM orders o LEFT JOIN order_reversals r ON r.order_id=o.id""").fetchone()
        actual = target.execute("""SELECT count(DISTINCT CASE WHEN kind='order.posted' THEN order_id END),
                                   count(DISTINCT CASE WHEN kind='order.reversed' THEN order_id END),
                                   coalesce(sum(revenue_minor) FILTER(WHERE kind='order.posted'),0),
                                   -coalesce(sum(revenue_minor) FILTER(WHERE kind='order.reversed'),0)
                                   FROM fact_sales""").fetchone()
        stock_mismatches = target.execute("""SELECT count(*) FROM fact_inventory b FULL JOIN (
                                               SELECT store_id,product_id,sum(quantity) AS qty
                                               FROM fact_inventory_movements GROUP BY store_id,product_id
                                             ) m USING(store_id,product_id)
                                             WHERE b.store_id IS NULL OR b.quantity<>coalesce(m.qty,0)""").fetchone()[0]
        expected_units = source.execute("""SELECT count(*),
                                           coalesce(sum(i.quantity),0),
                                           count(r.id), coalesce(sum(CASE WHEN r.id IS NOT NULL THEN i.quantity END),0)
                                           FROM order_items i LEFT JOIN order_reversals r ON r.order_id=i.order_id""").fetchone()
        actual_units = target.execute("""SELECT count(*) FILTER(WHERE kind='order.posted'),
                                         coalesce(sum(quantity) FILTER(WHERE kind='order.posted'),0),
                                         count(*) FILTER(WHERE kind='order.reversed'),
                                         -coalesce(sum(quantity) FILTER(WHERE kind='order.reversed'),0)
                                         FROM fact_sales""").fetchone()
        if actual != expected or actual_units != expected_units or stock_mismatches:
            raise RuntimeError("Warehouse reconciliation failed")

    async def refresh_loop(self, stopped, interval=60):
        while True:
            try:
                await asyncio.wait_for(stopped.wait(), interval)
                return
            except TimeoutError:
                try:
                    await asyncio.to_thread(self.publish)
                except Exception:
                    # Operational records and the last published snapshot remain available.
                    continue


def warehouse_router(storage, warehouse):
    router = APIRouter(prefix="/api/data/warehouse")

    @router.get("")
    def status(request: Request):
        with storage.read() as db:
            owner(principal(db, request))
        return warehouse.status()

    @router.post("/publish")
    def publish(request: Request):
        with storage.read() as db:
            owner(principal(db, request))
        try:
            updated = warehouse.publish()
        except Exception:
            raise HTTPException(503, "Publication failed. The last successful warehouse is unchanged.") from None
        return {**warehouse.status(), "updated": updated}

    return router
