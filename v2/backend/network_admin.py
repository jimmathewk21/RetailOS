from fastapi import APIRouter, HTTPException, Request, Response

from .accounts import Input, StoreId
from .auth import principal
from .catalog import owner
from .network_api import Token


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


def store_admin(storage, client):
    router = APIRouter(prefix="/api/network")

    def require_owner(request):
        with storage.read() as db:
            actor = principal(db, request)
            owner(actor)
            return actor

    @router.get("")
    def status(request: Request):
        require_owner(request)
        return client.status()

    @router.post("/enroll")
    def enroll(data: StoreEnrollment, request: Request):
        return client.contact(require_owner(request), data.code)

    @router.post("/check")
    def check(request: Request):
        return client.contact(require_owner(request))

    return router
