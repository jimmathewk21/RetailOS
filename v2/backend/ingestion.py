import json
from hashlib import sha256
from collections import defaultdict
from datetime import date, datetime, timezone
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from .accounts import NewStore, StoreId
from .auth import audit, principal
from .catalog import Customer, Product, create_customer, create_product, owner, rows
from .import_format import Dataset, MAX_BYTES, SCHEMAS, csv_rows, normalize
from .inventory import StockChange, active_record, record_stock_change
from .orders import Item, Order, post


def stable_request(dataset, reference):
    return uuid5(NAMESPACE_URL, f"retailos:v2:import:{dataset}:{reference}").hex


def store_id(db, code):
    row = db.execute("SELECT id FROM stores WHERE code=?", (code,)).fetchone()
    if not row:
        raise HTTPException(422, f"Unknown store code: {code}")
    return row[0]


def product_id(db, sku):
    row = db.execute("SELECT id FROM products WHERE sku=?", (sku,)).fetchone()
    if not row:
        raise HTTPException(422, f"Unknown SKU: {sku}")
    return row[0]


def shipment_date(value, field):
    try:
        parsed = date.fromisoformat(value)
        if parsed.isoformat() != value or parsed.year < 2000:
            raise ValueError
        return parsed
    except ValueError:
        raise HTTPException(422, f"{field} must be YYYY-MM-DD, year 2000 or later") from None


def apply_record(db, actor, dataset, key, group):
    data = group[0]
    if dataset == "products":
        product = Product(**data)
        if db.execute("SELECT 1 FROM products WHERE sku=?", (product.sku,)).fetchone():
            raise HTTPException(409, "SKU already exists; imports do not overwrite products")
        pid = create_product(db, product)
        audit(db, "product.created", actor.id, pid)
        return pid
    if dataset == "stores":
        store = NewStore(**data)
        if db.execute("SELECT 1 FROM stores WHERE code=?", (store.code,)).fetchone():
            raise HTTPException(409, "Store code already exists; imports do not overwrite stores")
        sid = uuid4().hex
        db.execute("INSERT INTO stores(id,code,name,city,region,active) VALUES (?,?,?,?,?,?)",
                   (sid, store.code, store.name, store.city, store.region, store.active))
        audit(db, "store.created", actor.id, sid)
        return sid
    if dataset == "customers":
        cid = create_customer(db, Customer(name=data["name"], contact=data["contact"], active=data["active"]))
        audit(db, "customer.created", actor.id, cid)
        return cid
    sid = store_id(db, data["store_code"])
    if dataset == "inventory":
        stock = StockChange(product_id=product_id(db, data["sku"]), request_id=stable_request(dataset, key),
                            kind=data["kind"], quantity=data["quantity"], reason=data["reason"], reference=key)
        return record_stock_change(db, sid, actor, stock)["id"]
    if dataset == "sales":
        customer_ref = data["customer_ref"]
        if any(line["store_code"] != data["store_code"] or line["customer_ref"] != customer_ref for line in group):
            raise HTTPException(422, "All lines for an order must use the same store and customer")
        cid = None
        if customer_ref:
            receipt = db.execute("""SELECT entity_id FROM import_receipts
                                    WHERE dataset='customers' AND source_key=?""", (customer_ref,)).fetchone()
            if receipt is None:
                raise HTTPException(422, f"Unknown imported customer reference: {customer_ref}")
            cid = receipt[0]
        return post(db, sid, actor, Order(
            request_id=stable_request(dataset, key), customer_id=cid,
            items=[Item(product_id=product_id(db, line["sku"]), quantity=line["quantity"]) for line in group],
        ))
    return record_shipment(db, actor, sid, data)


def record_shipment(db, actor, sid, data, *, identifier=None):
    active_record(db, "stores", sid, "Store")
    shipped = shipment_date(data["shipped_date"], "shipped_date")
    promised = shipment_date(data["promised_date"], "promised_date")
    delivered = shipment_date(data["delivered_date"], "delivered_date") if data["delivered_date"] else None
    today = datetime.now(timezone.utc).date()
    if not shipped <= promised or shipped > today or (delivered and not shipped <= delivered <= today):
        raise HTTPException(422, "Shipment dates are inconsistent or actual dates are in the future")
    if promised.year > 2100:
        raise HTTPException(422, "promised_date must be year 2100 or earlier")
    shipment = identifier or uuid4().hex
    db.execute("INSERT INTO shipments VALUES (?, ?, ?, ?, ?)",
               (shipment, sid, shipped.isoformat(), promised.isoformat(), delivered.isoformat() if delivered else None))
    audit(db, "shipment.imported", actor.id, shipment)
    return shipment


def process(db, actor, job, dataset, records, preview):
    groups = defaultdict(list)
    for number, key, data, reason in records:
        group_id = key if dataset == "sales" and key else number
        groups[group_id].append((number, key, data, reason))
    for group in groups.values():
        number, key, _, _ = group[0]
        db.execute("SAVEPOINT import_unit")
        status, reason = ("valid" if preview else "accepted"), ""
        try:
            invalid = next((f"Row {row}: {error}" for row, _, _, error in group if error), None)
            if invalid:
                raise HTTPException(422, invalid)
            normalized = [normalize(dataset, data) for _, _, data, _ in group]
            if dataset == "sales":
                normalized.sort(key=lambda line: line["sku"])
            canonical = json.dumps(normalized, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            previous = db.execute("SELECT normalized FROM import_receipts WHERE dataset=? AND source_key=?",
                                  (dataset, key)).fetchone()
            if previous:
                if previous[0] != canonical:
                    raise HTTPException(409, "Reference already imported with different values")
                status, reason = "duplicate", "Already imported or repeated in this file"
            else:
                entity = apply_record(db, actor, dataset, key, normalized)
                db.execute("INSERT INTO import_receipts VALUES (?, ?, ?, ?, ?)",
                           (dataset, key, canonical, entity, job))
        except (HTTPException, ValidationError) as exc:
            db.execute("ROLLBACK TO import_unit")
            status = "rejected"
            if isinstance(exc, HTTPException):
                reason = str(exc.detail)
            else:
                item = exc.errors(include_input=False, include_url=False)[0]
                reason = ".".join(map(str, item["loc"])) + ": " + item["msg"]
            if dataset == "sales":
                reason = f"Order starting at row {number}: {reason}"
        finally:
            db.execute("RELEASE import_unit")
        for line, _, _, _ in group:
            yield line, status, reason


JOBS = """SELECT j.id, j.dataset, j.file_name, j.previewed_at, j.applied_at,
                 count(r.row_number) AS total,
                 count(CASE WHEN r.status='valid' THEN 1 END) AS valid,
                 count(CASE WHEN r.status='duplicate' THEN 1 END) AS duplicate,
                 count(CASE WHEN r.status='accepted' THEN 1 END) AS accepted,
                 count(CASE WHEN r.status='rejected' THEN 1 END) AS rejected
          FROM import_jobs j LEFT JOIN import_rows r ON r.job_id=j.id"""


def job_result(db, job, offset=0):
    summary = rows(db.execute(JOBS + " WHERE j.id=? GROUP BY j.id", (job,)))
    if not summary:
        raise HTTPException(404, "Import not found")
    preview = rows(db.execute("""SELECT row_number, data, status, reason FROM import_rows
                                WHERE job_id=? ORDER BY row_number LIMIT 100 OFFSET ?""", (job, offset)))
    for row in preview:
        row["data"] = json.loads(row["data"])
    return {**summary[0], "rows": preview}


def ingestion_router(storage):
    router = APIRouter(prefix="/api/data/imports")

    def assert_owner(request):
        with storage.read() as db:
            owner(principal(db, request))

    def preview_file(request, dataset, name, body):
        content_digest = sha256(body).hexdigest()
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            existing = db.execute("SELECT id FROM import_jobs WHERE dataset=? AND content_digest=?",
                                  (dataset, content_digest)).fetchone()
            if existing:
                return job_result(db, existing[0])
            records = csv_rows(dataset, body)
            job = uuid4().hex
            db.execute("INSERT INTO import_jobs(id,dataset,file_name,content_digest,actor_id) VALUES (?,?,?,?,?)",
                       (job, dataset, name, content_digest, actor.id))
            db.execute("SAVEPOINT preview_import")
            decisions = {line: (status, reason)
                         for line, status, reason in process(db, actor, job, dataset, records, preview=True)}
            db.execute("ROLLBACK TO preview_import")
            db.execute("RELEASE preview_import")
            db.executemany("INSERT INTO import_rows VALUES (?,?,?,?,?,?)", (
                (job, number, key, json.dumps(data, ensure_ascii=False), *decisions[number])
                for number, key, data, _ in records
            ))
            return job_result(db, job)

    @router.post("/preview")
    async def preview(dataset: Dataset, name: str, request: Request):
        await run_in_threadpool(assert_owner, request)
        if len(name) > 160 or "/" in name or "\\" in name or not name.lower().endswith(".csv"):
            raise HTTPException(422, "Choose a CSV file with a file name of up to 160 characters")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "CSV files are limited to 512 KiB")
            body.extend(chunk)
        return await run_in_threadpool(preview_file, request, dataset, name, body)

    @router.get("")
    def history(request: Request):
        with storage.read() as db:
            owner(principal(db, request))
            return rows(db.execute(JOBS + " GROUP BY j.id ORDER BY j.previewed_at DESC, j.rowid DESC LIMIT 100"))

    @router.get("/schemas")
    def schemas(request: Request):
        assert_owner(request)
        return {name: {"required": required, "optional": optional}
                for name, (required, optional) in SCHEMAS.items()}

    @router.get("/{job}")
    def get_job(job: StoreId, request: Request, offset: int = Query(0, ge=0)):
        with storage.read() as db:
            owner(principal(db, request))
            return job_result(db, job, offset)

    @router.post("/{job}/confirm")
    def confirm(job: StoreId, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            info = db.execute("SELECT dataset, applied_at FROM import_jobs WHERE id=?", (job,)).fetchone()
            if not info:
                raise HTTPException(404, "Import not found")
            if info[1] is None:
                dataset = info[0]
                records = [(number, key, json.loads(data), "") for number, key, data in db.execute(
                    "SELECT row_number, source_key, data FROM import_rows WHERE job_id=? AND status='valid' ORDER BY row_number",
                    (job,),
                )]
                for line, status, reason in process(db, actor, job, dataset, records, preview=False):
                    db.execute("UPDATE import_rows SET status=?, reason=? WHERE job_id=? AND row_number=?",
                               (status, reason, job, line))
                db.execute("UPDATE import_jobs SET applied_at=CURRENT_TIMESTAMP, applied_by=? WHERE id=?", (actor.id, job))
                audit(db, "import.confirmed", actor.id, job)
            return job_result(db, job)

    return router
