import calendar
from datetime import date, datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request

from .accounts import StoreId
from .analytics_demo import shift_month
from .auth import principal
from .catalog import Search


SALES = """count(*) AS event_lines, coalesce(sum(revenue_minor),0) AS revenue_minor,
    coalesce(sum(extended_cost_minor),0) AS cost_minor,
    coalesce(sum(revenue_minor-extended_cost_minor),0) AS profit_minor,
    coalesce(sum(quantity),0) AS units,
    count(DISTINCT order_id) FILTER(WHERE kind='order.posted') AS orders,
    count(DISTINCT order_id) FILTER(WHERE kind='order.reversed') AS reversed_orders,
    coalesce(sum(revenue_minor) FILTER(WHERE kind='order.posted'),0) AS posted_minor"""
ZERO_SALES = dict.fromkeys(("event_lines", "revenue_minor", "cost_minor", "profit_minor", "units",
                            "orders", "reversed_orders", "posted_minor"), 0)


def ratio(numerator, denominator):
    return round(numerator / denominator, 6) if denominator > 0 else None


def decorate(row):
    return {**row, "margin": ratio(row["profit_minor"], row["revenue_minor"]),
            "average_order_minor": ratio(row["posted_minor"], row["orders"])}


def calendar_rows(first, last, rows, monthly=False):
    observed = {row["period"]: row for row in rows}
    period = first.replace(day=1) if monthly else first
    result = []
    while period <= last:
        row = decorate({"period": period, **observed.get(period, ZERO_SALES)})
        if monthly:
            end = period.replace(day=calendar.monthrange(period.year, period.month)[1])
            row["complete"] = first <= period and end <= last
            base = result[-1] if result and row["complete"] and result[-1]["complete"] else None
            row["growth"] = ratio(row["revenue_minor"] - base["revenue_minor"], base["revenue_minor"]) if base else None
            period = shift_month(period, 1)
        else:
            period += timedelta(days=1)
        result.append(row)
    return result


def records(target, sql, args):
    cursor = target.execute(sql, args)
    keys = [column[0] for column in cursor.description]
    return [dict(zip(keys, row)) for row in cursor.fetchall()]


def metrics(target, scope, start, end, store, city, product, category, limit, *, network=False):
    # All analytical facts are joined to these authorized stores before any business aggregation.
    cte = """WITH scoped_stores AS (
        SELECT * FROM dim_store WHERE (? OR list_contains(?::VARCHAR[],id))
         AND (? IS NULL OR id=?) AND (?='' OR city=?)),
      scoped_products AS (
        SELECT * FROM dim_product WHERE (? IS NULL OR id=?) AND (?='' OR category=?)),
      bounds AS (SELECT ?::DATE AS first_day, ?::DATE AS last_day),
      activity AS (
        SELECT f.* FROM fact_sales f JOIN scoped_stores s ON f.store_id=s.id
        CROSS JOIN bounds WHERE f.business_date BETWEEN first_day AND last_day),
      sales AS (SELECT f.* FROM activity f JOIN scoped_products p ON f.product_id=p.id)
      """
    params = [scope is None, list(scope or ()), store, store, city, city, product, product, category, category, start, end]

    def query(sql, *extra):
        return records(target, cte + sql, [*params, *extra])

    summary = decorate(query(f"SELECT {SALES} FROM sales")[0])
    # A single date series drives the daily trend. Monthly counts are recomputed at their own grain.
    daily = calendar_rows(start, end, query(f"SELECT business_date AS period, {SALES} FROM sales GROUP BY period"))
    monthly = calendar_rows(start, end, query(
        f"SELECT date_trunc('month',business_date)::DATE AS period, {SALES} FROM sales GROUP BY period"
    ), monthly=True)
    by_city = query(f"""SELECT coalesce(nullif(s.city,''),'Unspecified') AS city, {SALES}
                         FROM sales f JOIN scoped_stores s ON f.store_id=s.id
                         GROUP BY 1 ORDER BY revenue_minor DESC, city""")
    for row in by_city:
        row["contribution"] = ratio(row["revenue_minor"], summary["revenue_minor"])
    by_store = query(f"""SELECT s.id, s.name, s.city, {SALES}
                          FROM sales f JOIN scoped_stores s ON f.store_id=s.id
                          GROUP BY 1,2,3 ORDER BY revenue_minor DESC,s.id""")
    grouped_products = f"""SELECT p.id,p.sku,p.name,p.category,{SALES}
                          FROM sales f JOIN scoped_products p ON f.product_id=p.id GROUP BY 1,2,3,4"""
    products_revenue = query(grouped_products + " ORDER BY revenue_minor DESC,p.id LIMIT ?", limit)
    products_units = query(grouped_products + " ORDER BY units DESC,p.id LIMIT ?", limit)
    categories = query(f"""SELECT p.category,{SALES} FROM sales f JOIN scoped_products p ON f.product_id=p.id
                            GROUP BY 1 ORDER BY revenue_minor DESC,p.category""")

    assignment = ("LEFT JOIN fact_catalog_assignment a ON i.store_id=a.store_id AND i.product_id=a.product_id"
                  if network else "")
    active_product = "coalesce(a.active,p.active)" if network else "p.active"
    current = query(f"""SELECT count(*) AS balances, coalesce(sum(i.quantity),0) AS units,
                       count(*) FILTER (WHERE i.quantity>0 AND i.quantity<=i.threshold) AS low,
                       count(*) FILTER (WHERE i.quantity=0) AS out_of_stock
                       FROM fact_inventory i JOIN scoped_stores s ON i.store_id=s.id
                       JOIN scoped_products p ON i.product_id=p.id {assignment} WHERE s.active AND {active_product}""")[0]
    # Last evidenced daily closing value of each store/product, carried forward after its
    # first movement. Calculate a chain daily total before averaging over calendar days.
    valuation = query(""", moves AS (
        SELECT m.* FROM fact_inventory_movements m JOIN scoped_stores s ON m.store_id=s.id
        JOIN scoped_products p ON m.product_id=p.id CROSS JOIN bounds WHERE m.business_date<=last_day
        QUALIFY row_number() OVER (PARTITION BY store_id,product_id,business_date
                                   ORDER BY occurred_at DESC,movement_sequence DESC)=1),
      pairs AS (SELECT DISTINCT store_id,product_id FROM moves
                UNION SELECT DISTINCT store_id,product_id FROM sales),
      days AS (SELECT unnest(generate_series(first_day,last_day,INTERVAL 1 DAY))::DATE AS day FROM bounds),
      close AS (
        SELECT d.day,q.store_id,q.product_id,m.balance_after,
               CASE WHEN m.balance_after=0 THEN 0 ELSE m.balance_after*m.unit_cost_minor END AS value_minor
        FROM (days d CROSS JOIN pairs q) ASOF LEFT JOIN moves m
        ON d.day>=m.business_date AND q.store_id=m.store_id AND q.product_id=m.product_id),
      per_day AS (SELECT day, sum(value_minor) AS value_minor, count(*)=count(value_minor) AS covered
                  FROM close GROUP BY day)
      SELECT count(*) AS observed_days, count(*) FILTER(WHERE covered) AS covered_days,
             CASE WHEN bool_and(covered) THEN avg(value_minor) END AS average_inventory_minor FROM per_day""")[0]
    valuation["turnover"] = (ratio(summary["cost_minor"], valuation["average_inventory_minor"] or 0)
                             if summary["cost_minor"] >= 0 else None)
    current.update(valuation)
    exceptions = query(f"""SELECT s.name AS store,p.sku,p.name,i.quantity,i.threshold
                          FROM fact_inventory i JOIN scoped_stores s ON i.store_id=s.id
                          JOIN scoped_products p ON i.product_id=p.id {assignment}
                          WHERE s.active AND {active_product} AND i.quantity<=i.threshold
                          ORDER BY i.quantity,s.id,p.id LIMIT ?""", limit)

    seasonal_categories = query("""SELECT date_trunc('month',business_date)::DATE AS period,
        p.category,sum(quantity) AS units FROM sales f JOIN scoped_products p ON p.id=f.product_id
        GROUP BY 1,2 ORDER BY 1,2""")
    seasonal_products = query(""", ranked AS (SELECT product_id FROM sales GROUP BY product_id
                                            ORDER BY sum(quantity) DESC,product_id LIMIT ?)
        SELECT date_trunc('month', business_date)::DATE AS period,p.id,p.sku,p.name,sum(f.quantity) AS units
        FROM sales f JOIN ranked r ON r.product_id=f.product_id JOIN scoped_products p ON p.id=f.product_id
        GROUP BY 1,2,3,4 ORDER BY 1,3,2""", limit)

    basket_cte = """, eligible AS (
        SELECT DISTINCT s.order_id FROM sales s WHERE s.kind='order.posted'
        AND NOT EXISTS (SELECT 1 FROM fact_sales r WHERE r.order_id=s.order_id AND r.store_id=s.store_id
                        AND r.kind='order.reversed')),
      items AS (
        SELECT DISTINCT a.order_id,a.product_id FROM activity a JOIN eligible e USING(order_id)
        WHERE a.kind='order.posted'),
      products AS (SELECT product_id,count(*) AS appearances FROM items GROUP BY product_id)
      """
    baskets = query(basket_cte + " SELECT count(*) AS count FROM eligible")[0]["count"]
    pairs = query(basket_cte + """, pairs AS (
        SELECT a.product_id AS a,b.product_id AS b,count(*) AS frequency
        FROM items a JOIN items b ON a.order_id=b.order_id AND a.product_id<b.product_id
        WHERE EXISTS (SELECT 1 FROM scoped_products p WHERE p.id IN (a.product_id,b.product_id))
        GROUP BY 1,2)
      SELECT p.a,p.b,da.name AS a_name,db.name AS b_name,da.sku AS a_sku,db.sku AS b_sku,
             frequency,pa.appearances AS a_orders,pb.appearances AS b_orders
      FROM pairs p JOIN products pa ON pa.product_id=p.a JOIN products pb ON pb.product_id=p.b
      JOIN dim_product da ON da.id=p.a JOIN dim_product db ON db.id=p.b
      ORDER BY frequency DESC,p.a,p.b LIMIT ?""", limit)
    for row in pairs:
        row["support"] = ratio(row["frequency"], baskets)
        row["a_confidence"] = ratio(row["frequency"], row["a_orders"])
        row["b_confidence"] = ratio(row["frequency"], row["b_orders"])
        row["lift"] = ratio(row["frequency"] * baskets, row["a_orders"] * row["b_orders"])

    delivery, acquisition, value = (None, None, None) if network else other_metrics(query, monthly)
    return dict(summary=summary, daily=daily, monthly=monthly, cities=by_city, stores=by_store,
                products_revenue=products_revenue, products_units=products_units, categories=categories,
                inventory=current, stock_exceptions=exceptions, delivery=delivery,
                seasonal_categories=seasonal_categories, seasonal_products=seasonal_products,
                acquisition=acquisition, customer_value=value, basket_orders=baskets, pairs=pairs)


def other_metrics(query, monthly):
    delivery = query("""SELECT count(*) AS shipments,
        count(*) FILTER(WHERE delivered_date<=last_day) AS completed,
        avg(date_diff('day',shipped_date,delivered_date)) FILTER(WHERE delivered_date<=last_day) AS average_days,
        count(*) FILTER(WHERE delivered_date<=last_day AND delivered_date<=promised_date) AS on_time,
        count(*) FILTER(WHERE delivered_date IS NULL OR delivered_date>last_day) AS pending,
        count(*) FILTER(WHERE (delivered_date IS NULL OR delivered_date>last_day) AND promised_date<last_day) AS delayed
        FROM fact_shipments h JOIN scoped_stores s ON h.store_id=s.id
        CROSS JOIN bounds WHERE shipped_date BETWEEN first_day AND last_day""")[0]
    delivery["on_time_rate"] = ratio(delivery["on_time"], delivery["completed"])

    # Scope includes the full history so earlier valid orders establish acquisition.
    customer_cte = """, valid_orders AS (
      SELECT DISTINCT f.order_id,f.business_date,f.customer_id FROM fact_sales f JOIN scoped_stores s ON s.id=f.store_id
      WHERE f.kind='order.posted' AND f.customer_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM fact_sales r WHERE r.order_id=f.order_id AND r.store_id=f.store_id
                        AND r.kind='order.reversed')),
      acquisition AS (SELECT customer_id,min(business_date) AS first_purchase FROM valid_orders GROUP BY customer_id),
      buyers AS (
        SELECT DISTINCT v.order_id,v.customer_id,v.business_date FROM valid_orders v JOIN sales f ON f.order_id=v.order_id
        WHERE f.kind='order.posted')
      """
    acquisition = query(customer_cte + """SELECT date_trunc('month',b.business_date)::DATE AS period,
       count(DISTINCT b.customer_id) FILTER(WHERE a.first_purchase>=greatest(first_day,date_trunc('month',b.business_date))) AS new,
       count(DISTINCT b.customer_id) FILTER(WHERE a.first_purchase<greatest(first_day,date_trunc('month',b.business_date))) AS returning
       FROM buyers b JOIN acquisition a USING(customer_id) CROSS JOIN bounds GROUP BY 1 ORDER BY 1""")
    acquisition_rows = {row["period"]: row for row in acquisition}
    acquisition = [acquisition_rows.get(row["period"], dict(period=row["period"], new=0, returning=0)) for row in monthly]
    value = query(customer_cte + """, counts AS (SELECT customer_id,count(*) AS orders FROM buyers GROUP BY customer_id)
      SELECT (SELECT count(*) FROM counts) AS buyers,
        (SELECT count(*) FROM counts WHERE orders>=2) AS repeat_buyers,
        (SELECT coalesce(sum(orders),0) FROM counts) AS purchases,
        count(DISTINCT customer_id) AS customers_with_activity, coalesce(sum(revenue_minor),0) AS revenue_minor,
        coalesce(sum(revenue_minor-extended_cost_minor),0) AS profit_minor
      FROM sales WHERE customer_id IS NOT NULL""")[0]
    value["average_value_minor"] = ratio(value["revenue_minor"], value["customers_with_activity"])
    value["frequency"] = ratio(value["purchases"], value["buyers"])
    value["repeat_rate"] = ratio(value["repeat_buyers"], value["buyers"])
    return delivery, acquisition, value


def analytics_router(storage, *, network=False):
    router = APIRouter(prefix="/api/analytics")

    @router.get("")
    def analytics(
        request: Request, start: date | None = None, end: date | None = None,
        store: StoreId | None = None, city: Search = "", product: StoreId | None = None, category: Search = "",
        limit: Annotated[int, Query(ge=1, le=50)] = 10,
    ):
        today = datetime.now(timezone.utc).date()
        end = end or today
        start = start or (end - timedelta(days=119))
        if start.year < 2000 or start > end or end > today or (end - start).days >= 366:
            raise HTTPException(422, "Choose up to 366 days from 2000 through today (UTC)")
        # Same lock order as publication; one checkpoint and one authorization snapshot for all metrics.
        with storage.analytical_read() as target, storage.read() as source:
            actor = principal(source, request)
            scope = actor.store_scope("analytics.read")
            if store:
                actor.require("analytics.read", store)
                if not source.execute("SELECT 1 FROM stores WHERE id=?", (store,)).fetchone():
                    raise HTTPException(422, "Unknown store")
            if product:
                if network and scope is not None:
                    known = target.execute("""SELECT 1 FROM fact_catalog_assignment WHERE product_id=?
                        AND list_contains(?::VARCHAR[],store_id) AND (? IS NULL OR store_id=?) LIMIT 1""",
                                           [product, list(scope), store, store]).fetchone()
                else:
                    known = source.execute("SELECT 1 FROM products WHERE id=?", (product,)).fetchone()
                if not known:
                    raise HTTPException(422, "Unknown product in this scope")
            source_id, revision = source.execute("SELECT id,revision FROM analytical_source").fetchone()
            checkpoint = target.execute("""SELECT source_id,source_revision,event_sequence,published_at,projection_version
                                           FROM publication_checkpoint""").fetchone()
            demo = source.execute("SELECT start_date,end_date FROM analytics_demo_installation").fetchone() if scope is None else None
            response = {
                "scope": "all" if scope is None else "assigned",
                "freshness": {"published_at": checkpoint[3] if checkpoint and checkpoint[0] == source_id else None,
                              "pending": not checkpoint or checkpoint[:2] != (source_id, revision)
                              or (network and checkpoint[4] != 2),
                              "event_sequence": checkpoint[2] if scope is None and checkpoint and checkpoint[0] == source_id else None},
                "demo": {"start": demo[0], "end": demo[1]} if demo else None,
                "options": {"stores": [], "products": [], "categories": []},
                "report": None,
            }
            if not checkpoint or checkpoint[0] != source_id:
                return response
            response["options"]["stores"] = records(
                target, """SELECT id,code,name,city FROM dim_store
                           WHERE ? OR list_contains(?::VARCHAR[],id) ORDER BY name,id""", [scope is None, list(scope or ())])
            if scope != ():
                response["options"]["products"] = records(
                    target, """SELECT id,sku,name,category FROM dim_product WHERE EXISTS (
                        SELECT 1 FROM fact_catalog_assignment WHERE product_id=id AND list_contains(?::VARCHAR[],store_id)
                        AND (? IS NULL OR store_id=?)) ORDER BY name,id""", [list(scope), store, store]
                ) if network and scope is not None else records(
                    target, "SELECT id,sku,name,category FROM dim_product ORDER BY name,id", [])
                response["options"]["categories"] = sorted({p["category"] for p in response["options"]["products"]})
            cutoff = min(end, datetime.fromisoformat(checkpoint[3]).date())
            response["coverage"] = {"start": start, "requested_end": end, "end": cutoff}
            if cutoff >= start:
                response["report"] = metrics(target, scope, start, cutoff, store, city, product, category, limit,
                                             network=network)
            return response

    return router
