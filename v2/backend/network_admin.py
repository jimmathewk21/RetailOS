import time

from fastapi import APIRouter, HTTPException, Request, Response

from .accounts import Input, StoreId
from .auth import principal
from .catalog import owner
from .network_api import Token
from .network_reporting import contact_state, master_operations, store_summary
from .sync_contract import CatalogRequest
from .sync_master import catalog_snapshot, configure_catalog


class StoreEnrollment(Input):
    code: Token


def master_admin(storage, master, listener, warehouse):
    router = APIRouter(prefix="/api/network")

    @router.get("")
    def status(request: Request):
        with storage.read() as db:
            owner(principal(db, request))
            overview = {**master.overview(db), **master_operations(db)}
        return {**overview, "warehouse": warehouse.status(), "listener": (
            {"address": listener.address, "port": listener.port} if listener else None)}

    @router.get("/stores/{store}/summary")
    def summary(store: StoreId, request: Request):
        with storage.read() as db:
            owner(principal(db, request))
            return store_summary(db, store)

    @router.get("/stores/{store}/catalog")
    def catalog(store: StoreId, request: Request):
        with storage.read() as db:
            owner(principal(db, request))
            if not db.execute("SELECT 1 FROM stores WHERE id=?", (store,)).fetchone():
                raise HTTPException(404, "Store not found")
            revision = db.execute("SELECT max(revision) FROM sync_catalogs WHERE store_id=?", (store,)).fetchone()[0]
            return {"catalog": catalog_snapshot(db, store, revision) if revision else None}

    @router.put("/stores/{store}/catalog")
    def publish_catalog(store: StoreId, data: CatalogRequest, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if not db.execute("SELECT 1 FROM stores WHERE id=? AND active=1", (store,)).fetchone():
                raise HTTPException(404, "Choose an active store")
            return configure_catalog(db, {**master.identity(db), "store_id": store}, actor, data.items)

    @router.post("/stores/{store}/enrollments", status_code=201)
    def create(store: StoreId, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if listener is None:
                raise HTTPException(409, "Enable the Master TLS listener before issuing enrollment codes")
            return master.issue(db, actor, store)

    @router.delete("/enrollments/{identifier}", status_code=204)
    def cancel(identifier: StoreId, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            master.revoke(db, actor, identifier, device=False)
        return Response(status_code=204)

    @router.delete("/devices/{identifier}", status_code=204)
    def revoke(identifier: StoreId, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            master.revoke(db, actor, identifier, device=True)
        return Response(status_code=204)

    return router


def store_admin(storage, client, sync):
    router = APIRouter(prefix="/api/network")

    def require_owner(request):
        with storage.read() as db:
            actor = principal(db, request)
            owner(actor)
            return actor

    @router.get("")
    def status(request: Request):
        with storage.read() as db:
            actor = principal(db, request)
        return details(include_trust="owner" in actor.roles)

    def details(*, include_trust=True):
        with storage.read() as db:
            state = sync.status(db)
        state["contact_state"] = contact_state(state["last_contact"], int(time.time()))
        connection = client.status()
        if not include_trust:
            connection = {"assignment": connection["assignment"]}
        return {**connection, "bootstrap": "ready" if state["catalog_revision"] else "pending", "sync": state}

    @router.post("/enroll")
    def enroll(data: StoreEnrollment, request: Request):
        client.contact(require_owner(request), data.code)
        record_contact()
        return {**details(), "connected": True}

    @router.post("/check")
    def check(request: Request):
        client.contact(require_owner(request))
        record_contact()
        return {**details(), "connected": True}

    def record_contact():
        with storage.transaction() as db:
            db.execute("UPDATE sync_state SET last_contact=?", (int(time.time()),))

    @router.post("/sync")
    def synchronize(request: Request):
        with storage.read() as db:
            actor = principal(db, request)
            assigned = db.execute("SELECT store_id FROM network_assignment").fetchone()
            if "owner" not in actor.roles:
                if not assigned:
                    raise HTTPException(409, "Enroll this Store before synchronization")
                actor.require("retail.write", assigned[0])
        sync.tick(force=True)
        return details(include_trust="owner" in actor.roles)

    return router
