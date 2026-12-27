import asyncio
import re
import secrets
import time
from hashlib import sha256
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import StringConstraints, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from .accounts import Input, StoreId
from .auth import AttemptLimit, audit
from .catalog import rows


VERSION = 1
PREFIX = "/network/v1"
LIFETIME = 600
TOKEN_PATTERN = r"[A-Za-z0-9_-]{43}"
Token = Annotated[str, StringConstraints(pattern=f"^{TOKEN_PATTERN}$")]


def verifier(token):
    return sha256(token.encode("ascii")).hexdigest()


class Enrollment(Input):
    enrollment_code: Token
    device_key: Token
    runtime_id: StoreId


class Master:
    def __init__(self, storage):
        self.storage = storage

    def identity(self, db):
        return rows(db.execute("""SELECT id AS master_id,organization_id,organization_name
                                  FROM network_runtime WHERE mode='master'"""))[0]

    def overview(self, db):
        return {
            **self.identity(db),
            "enrollments": rows(db.execute("""SELECT e.id,store_id,s.name AS store,issued_at,expires_at,
                                                    redeemed_at,cancelled_at FROM network_enrollments e
                                             JOIN stores s ON s.id=e.store_id ORDER BY e.rowid DESC LIMIT 100""")),
            "devices": rows(db.execute("""SELECT d.id,store_id,s.name AS store,s.active AS store_active,
                                                enrolled_at,last_contact,revoked_at FROM network_devices d
                                         JOIN stores s ON s.id=d.store_id ORDER BY s.name,d.id""")),
        }

    def issue(self, db, actor, store):
        if not db.execute("SELECT 1 FROM stores WHERE id=? AND active=1", (store,)).fetchone():
            raise HTTPException(404, "Choose an active store")
        if db.execute("SELECT 1 FROM network_devices WHERE store_id=?", (store,)).fetchone():
            raise HTTPException(409, "This store already has a device record. Replacement is deferred.")
        now = int(time.time())
        db.execute("""UPDATE network_enrollments SET cancelled_at=?
                      WHERE store_id=? AND redeemed_at IS NULL AND cancelled_at IS NULL AND expires_at>?""",
                   (now, store, now))
        code, identifier = secrets.token_urlsafe(32), uuid4().hex
        db.execute("""INSERT INTO network_enrollments(id,store_id,digest,issued_at,expires_at)
                      VALUES (?,?,?,?,?)""", (identifier, store, verifier(code), now, now + LIFETIME))
        audit(db, "network.enrollment_issued", actor.id, identifier)
        return {"id": identifier, "code": code, "expires_at": now + LIFETIME}

    def revoke(self, db, actor, identifier, *, device):
        now = int(time.time())
        if device:
            changed = db.execute("UPDATE network_devices SET revoked_at=? WHERE id=? AND revoked_at IS NULL",
                                 (now, identifier)).rowcount
        else:
            changed = db.execute("""UPDATE network_enrollments SET cancelled_at=? WHERE id=?
                                    AND cancelled_at IS NULL AND redeemed_at IS NULL""", (now, identifier)).rowcount
        if not changed:
            raise HTTPException(409, "This record cannot be revoked")
        audit(db, "network.device_revoked" if device else "network.enrollment_cancelled", actor.id, identifier)

    def redeem(self, data):
        now = int(time.time())
        enrollment_digest = verifier(data.enrollment_code)
        device_digest = verifier(data.device_key)
        if enrollment_digest == device_digest:
            raise HTTPException(400, "Enrollment request rejected")
        with self.storage.transaction() as db:
            entry = db.execute("""SELECT e.id,e.store_id FROM network_enrollments e JOIN stores s ON s.id=e.store_id
                                  WHERE e.digest=? AND e.expires_at>? AND s.active=1 AND e.redeemed_at IS NULL
                                  AND e.cancelled_at IS NULL""", (enrollment_digest, now)).fetchone()
            if not entry or db.execute("""SELECT 1 FROM network_devices
                                          WHERE store_id=? OR runtime_id=? OR digest=?""",
                                       (entry[1] if entry else "", data.runtime_id, device_digest)).fetchone():
                raise HTTPException(403, "Enrollment was rejected")
            device = uuid4().hex
            db.execute("INSERT INTO network_devices VALUES (?,?,?,?,?,?,NULL)",
                       (device, entry[1], data.runtime_id, device_digest, now, now))
            db.execute("UPDATE network_enrollments SET redeemed_at=? WHERE id=?", (now, entry[0]))
            audit(db, "network.device_enrolled", entity=device)
            return self.scope(db, device)

    def scope(self, db, device):
        store = rows(db.execute("""SELECT s.id AS store_id,s.name AS store_name,s.code AS store_code,s.city,s.region,
                                          d.runtime_id,d.id AS device_id
                                   FROM network_devices d JOIN stores s ON s.id=d.store_id WHERE d.id=?""",
                                (device,)))[0]
        return {**self.identity(db), **store, "protocol_version": VERSION, "bootstrap": "pending"}

    def authenticate(self, authorization, organization=None, store=None):
        with self.storage.transaction() as db:
            return self.authenticate_in(db, authorization, organization, store)

    def authenticate_in(self, db, authorization, organization=None, store=None):
        match = re.fullmatch(f"Bearer ({TOKEN_PATTERN})", authorization)
        if not match:
            raise HTTPException(401, "Device authentication required")
        device = db.execute("""SELECT d.id FROM network_devices d JOIN stores s ON s.id=d.store_id
                               WHERE d.digest=? AND d.revoked_at IS NULL AND s.active=1""",
                            (verifier(match[1]),)).fetchone()
        if not device:
            raise HTTPException(401, "Device authentication failed")
        scope = self.scope(db, device[0])
        if organization is not None and (organization != scope["organization_id"] or store != scope["store_id"]):
            raise HTTPException(403, "Device scope does not match")
        db.execute("UPDATE network_devices SET last_contact=? WHERE id=?", (int(time.time()), device[0]))
        return scope


async def bounded_json(request, model, limit):
    if request.headers.get("content-type") != "application/json":
        raise HTTPException(415, "JSON is required")
    body = bytearray()
    try:
        async with asyncio.timeout(5):
            async for part in request.stream():
                if len(body) + len(part) > limit:
                    raise HTTPException(413, "Network request is too large")
                body.extend(part)
    except (ClientDisconnect, TimeoutError):
        raise HTTPException(408, "Network request was interrupted") from None
    try:
        return model.model_validate_json(body)
    except ValidationError:
        raise HTTPException(400, "Network request is invalid") from None


def network_app(master, enrollment_limit=None):
    from .sync_contract import MAX_BODY, Delivery
    from .sync_master import catalog_snapshot, ingest

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    limit = enrollment_limit or AttemptLimit(maximum=30, seconds=60)

    @app.middleware("http")
    async def enforce_transport(request, call_next):
        if request.url.scheme != "https":
            return JSONResponse({"detail": "TLS is required"}, status_code=400)
        if request.url.path not in (PREFIX + "/enroll", PREFIX + "/events") and (
            request.headers.get("content-length", "0") != "0" or "transfer-encoding" in request.headers
        ):
            return JSONResponse({"detail": "This endpoint accepts no body"}, status_code=400)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get(PREFIX + "/protocol")
    def protocol():
        return {"protocol_version": VERSION}

    @app.post(PREFIX + "/enroll", status_code=201)
    async def enroll(request: Request):
        limit.reserve()
        form = await bounded_json(request, Enrollment, 2048)
        return await run_in_threadpool(master.redeem, form)

    @app.post(PREFIX + "/heartbeat")
    def heartbeat(request: Request):
        return master.authenticate(request.headers.get("authorization", ""))

    @app.get(PREFIX + "/organizations/{organization}/stores/{store}")
    def configuration(organization: StoreId, store: StoreId, request: Request):
        return master.authenticate(request.headers.get("authorization", ""), organization, store)

    @app.get(PREFIX + "/catalog/{after}")
    def next_catalog(after: int, request: Request):
        if not 0 <= after < 2**31 - 1:
            raise HTTPException(422, "Invalid catalog revision")
        with master.storage.transaction() as db:
            scope = master.authenticate_in(db, request.headers.get("authorization", ""))
            snapshot = catalog_snapshot(db, scope["store_id"], after + 1)
            return {"catalog": snapshot.model_dump() if snapshot else None}

    def receive(authorization, payload):
        with master.storage.transaction() as db:
            scope = master.authenticate_in(db, authorization)
            return ingest(db, scope, payload)

    @app.post(PREFIX + "/events")
    async def events(request: Request):
        payload = await bounded_json(request, Delivery, MAX_BODY)
        return await run_in_threadpool(receive, request.headers.get("authorization", ""), payload)

    # FastAPI's default validation format may echo incoming inputs.
    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _error):
        return JSONResponse({"detail": "Invalid network request"}, status_code=422)

    return app
