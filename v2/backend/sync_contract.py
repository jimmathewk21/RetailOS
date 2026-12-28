import json
from datetime import datetime, timezone
from hashlib import sha256
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import Field, StringConstraints, field_validator

from .accounts import Input, StoreId
from .catalog import Money, Product, Text
from .orders import Item
from .pos import Payment


MAX_CATALOG = 300
BATCH = 8
MAX_BODY = 192 * 1024
MAX_CATALOG_RESPONSE = 384 * 1024
Revision = Annotated[int, Field(ge=1, le=2**31 - 1)]
Sequence = Annotated[int, Field(ge=1, le=2**53 - 1)]
StockQuantity = Annotated[int, Field(ge=0, le=1_000_000)]
Threshold = Annotated[int, Field(ge=0, le=1_000_000_000)]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


def canonical(data):
    return json.dumps(data, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def payload_digest(data):
    return sha256(canonical(data).encode("ascii")).hexdigest()


def stable_id(*parts):
    return uuid5(NAMESPACE_URL, "retailos:n2:" + ":".join(str(part) for part in parts)).hex


def utc_stamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


class CatalogChoice(Input):
    product_id: StoreId
    opening: StockQuantity = 0
    threshold: Threshold = 0


class CatalogRequest(Input):
    items: Annotated[list[CatalogChoice], Field(min_length=1, max_length=MAX_CATALOG)]


class CatalogProduct(Product):
    id: StoreId
    opening: StockQuantity
    threshold: Threshold


class Catalog(Input):
    organization_id: StoreId
    store_id: StoreId
    revision: Revision
    products: Annotated[list[CatalogProduct], Field(min_length=1, max_length=MAX_CATALOG)]


class SaleLine(Item):
    price_minor: Money
    cost_minor: Money


class Sale(Input):
    items: Annotated[list[SaleLine], Field(min_length=1, max_length=100)]
    payment: Payment
    total_minor: Annotated[int, Field(ge=0, le=100_000_000_000_000)]


class Reversal(Input):
    order_id: StoreId
    reason: Text


class Movement(Input):
    product_id: StoreId
    quantity: Annotated[int, Field(ge=-1_000_000, le=1_000_000)]
    kind: Literal["receipt", "adjustment"]
    reason: Text
    reference: Text
    unit_cost_minor: Money


class Envelope(Input):
    protocol_version: Revision
    schema_version: Revision
    event_id: StoreId
    organization_id: StoreId
    store_id: StoreId
    device_id: StoreId
    event_type: Literal["catalog.applied", "order.posted", "order.reversed", "inventory.changed"]
    transaction_id: StoreId
    device_sequence: Sequence
    occurred_at: Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")]
    catalog_revision: Revision
    payload: dict
    payload_sha256: Digest

    @field_validator("occurred_at")
    @classmethod
    def valid_utc(cls, value):
        timestamp = datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp()
        if timestamp < 946684800 or timestamp > datetime.now(timezone.utc).timestamp() + 300:
            raise ValueError("Business timestamp is outside the accepted UTC range")
        return value


class Delivery(Input):
    events: Annotated[list[Envelope], Field(max_length=BATCH)]
    pending: Annotated[int, Field(ge=0, le=2**53 - 1)]
