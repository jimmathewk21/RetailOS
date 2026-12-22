import csv
import io
import re
from typing import Literal

from fastapi import HTTPException


Dataset = Literal["products", "stores", "customers", "inventory", "sales", "shipments"]
MAX_BYTES = 512 * 1024
MAX_ROWS = 1000
SCHEMAS = {
    "products": (("sku", "name", "category", "cost_minor", "price_minor"), ("active",)),
    "stores": (("code", "name", "city", "region"), ("active",)),
    "customers": (("customer_ref", "name"), ("contact", "active")),
    "inventory": (("movement_ref", "store_code", "sku", "kind", "quantity", "reason"), ()),
    "sales": (("order_ref", "store_code", "sku", "quantity"), ("customer_ref",)),
    "shipments": (("shipment_ref", "store_code", "shipped_date", "promised_date"), ("delivered_date",)),
}
KEYS = {
    "products": "sku", "stores": "code", "customers": "customer_ref",
    "inventory": "movement_ref", "sales": "order_ref", "shipments": "shipment_ref",
}
IDENTIFIERS = {"sku", "code", "store_code", "customer_ref", "movement_ref", "order_ref", "shipment_ref"}
INTEGERS = {"cost_minor", "price_minor", "quantity"}


def csv_rows(dataset, body):
    required, optional = SCHEMAS[dataset]
    try:
        stream = io.StringIO(body.decode("utf-8-sig"), newline="")
        reader = csv.reader(stream, strict=True)
        header = [field.strip() for field in next(reader, [])]
        if len(set(header)) != len(header) or not set(required) <= set(header) <= set(required + optional):
            raise HTTPException(422, f"Expected CSV header: {', '.join(required)}. Optional: {', '.join(optional) or 'none'}.")
        result = []
        for cells in reader:
            if not cells or (len(cells) == len(header) and not any(field.strip() for field in cells)):
                continue
            if len(result) >= MAX_ROWS:
                raise HTTPException(413, f"Files are limited to {MAX_ROWS} data rows")
            data = {name: cell.strip()[:512] for name, cell in zip(header, cells)}
            reason = ""
            if len(cells) != len(header):
                reason = "Wrong number of CSV columns"
            elif any(len(cell) > 512 or "\x00" in cell for cell in cells):
                reason = "A field contains unsupported characters or exceeds 512 characters"
            result.append((len(result) + 2, data.get(KEYS[dataset], "").lower(), data, reason))
        return result
    except (UnicodeError, csv.Error) as exc:
        raise HTTPException(422, "The file is not valid UTF-8 CSV or has malformed quoting") from exc


def normalize(dataset, data):
    required, optional = SCHEMAS[dataset]
    result = {}
    for field in required + optional:
        value = data.get(field, "")
        if field in required and not value:
            raise HTTPException(422, f"{field} is required")
        if field in IDENTIFIERS:
            if value and not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", value):
                raise HTTPException(422, f"{field} must be a supported identifier of up to 64 characters")
            result[field] = value.lower()
        elif field in INTEGERS:
            if not re.fullmatch(r"-?[0-9]{1,10}", value):
                raise HTTPException(422, f"{field} must be an integer")
            result[field] = int(value)
        elif field == "active":
            value = value.lower() or "true"
            if value not in {"true", "false"}:
                raise HTTPException(422, "active must be true or false")
            result[field] = value == "true"
        else:
            result[field] = value
    return result
