from fastapi import APIRouter, HTTPException, Request, Response

from .accounts import Input, StoreId
from .auth import principal
from .catalog import owner
from .network_api import Token
from .sync_contract import CatalogRequest
from .sync_master import catalog_snapshot, configure_catalog


class StoreEnrollment(Input):
    code: Token


def master_admin(storage, master, listener):
    router = APIRouter(prefix="/api/network")

    @router.get("")
    def status(request: Request):
        with storage.read() as db:
            owner(principal(db, request))
            return {**master.overview(db), "listener": (
                {"address": listener.address, "port": listener.port} if listener else None)}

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
        require_owner(request)
        return details()

    def details():
        with storage.read() as db:
            state = sync.status(db)
        return {**client.status(), "bootstrap": "ready" if state["catalog_revision"] else "pending", "sync": state}

    @router.post("/enroll")
    def enroll(data: StoreEnrollment, request: Request):
        client.contact(require_owner(request), data.code)
        return {**details(), "connected": True}

    @router.post("/check")
    def check(request: Request):
        client.contact(require_owner(request))
        return {**details(), "connected": True}

    @router.post("/sync")
    def synchronize(request: Request):
        require_owner(request)
        sync.tick(force=True)
        return details()

    return router
