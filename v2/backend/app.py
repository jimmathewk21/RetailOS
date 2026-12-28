import asyncio
import json
import logging
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import Settings
from .accounts import accounts_router
from .analytics import analytics_router
from .analytics_demo import analytics_demo_router
from .catalog import catalog_router
from .demo import demo_router
from .decision_automation import DecisionAutomation, automation_router
from .decision_intelligence import intelligence_router
from .decisions import decision_router
from .inventory import inventory_router
from .network_admin import master_admin, store_admin
from .network_api import Master
from .network_client import StoreClient
from .network_runtime import Runtime
from .network_transport import NetworkListener
from .notifications import Notifications, notifications_router
from .ingestion import ingestion_router
from .orders import orders_router
from .pos import pos_router
from .predictive import Trainer, predictive_router
from .predictive_demo import predictive_demo_router
from .procurement import procurement_router
from .recovery import Recovery
from .storage import Storage
from .sync_store import StoreSync
from .synthetic_jobs import SyntheticJobs
from .synthetic_workspace import SYNTHETIC_SOURCE, Workspace
from .warehouse import Warehouse, warehouse_router


log = logging.getLogger("retailos")
UI = Path(__file__).resolve().parents[1] / "ui" / "dist"


def event(name, **fields):
    log.info(json.dumps({"time": datetime.now(timezone.utc).isoformat(), "event": name, **fields}))


def error(status, code, message, headers=None):
    return JSONResponse({"error": {"code": code, "message": message}},
                        status_code=status, headers=headers)


def create_app(settings: Settings, workspace=None):
    workspace = workspace or Workspace(settings.data_dir)
    sandbox = workspace.mode == "synthetic"
    storage = Storage(workspace.directory)
    runtime = Runtime(settings.mode, storage)
    standalone = settings.mode == "standalone"
    master = Master(storage) if settings.mode == "master" else None
    listener = NetworkListener.from_env(master) if master else None
    store = StoreClient(storage) if settings.mode == "store" else None
    store_sync = StoreSync(storage, store) if store else None
    warehouse = Warehouse(storage, network=master is not None)
    dates = {key: workspace.marker["config"][key] for key in ("start", "end")} if sandbox else None
    trainer = Trainer(storage, network=master is not None, synthetic_end=dates["end"] if dates else None)
    automation = DecisionAutomation(storage, network=master is not None)
    recovery = Recovery(storage)
    notifications = Notifications(storage, network=master is not None) if (standalone and not sandbox) or master else None
    synthetic = SyntheticJobs(workspace)
    desktop_key = os.environ.get("RETAILOS_DESKTOP_KEY", "")

    @asynccontextmanager
    async def lifespan(app):
        runtime.validate()
        storage.open(runtime.initialize)
        try:
            with storage.read() as db:
                source_id = db.execute("SELECT id FROM analytical_source").fetchone()[0]
                if (sandbox and source_id != SYNTHETIC_SOURCE + workspace.marker["run_id"]
                        or not sandbox and source_id.startswith(SYNTHETIC_SOURCE)):
                    raise ValueError("Database identity does not match the selected workspace")
            warehouse.initialize()
            stopped = asyncio.Event()
            tasks = []
            try:
                if standalone:
                    if not sandbox:
                        recovery.apply(warehouse)
                        automation.initialize()
                    trainer.initialize()
                    synthetic.recover()
                    tasks.append(asyncio.create_task(warehouse.refresh_loop(stopped)))
                    if not sandbox:
                        tasks.append(asyncio.create_task(automation.loop(stopped)))
                if listener:
                    listener.start()
                    await listener.ready()
                if master:
                    trainer.initialize()
                    automation.initialize()
                    tasks.append(asyncio.create_task(warehouse.refresh_loop(stopped)))
                    tasks.append(asyncio.create_task(automation.loop(stopped)))
                if store_sync:
                    tasks.append(asyncio.create_task(store_sync.loop(stopped)))
                if notifications:
                    notifications.initialize()
                    tasks.append(asyncio.create_task(notifications.loop(stopped)))
                event("backend.ready")
                yield
            finally:
                stopped.set()
                await asyncio.gather(*tasks)
                if standalone or master:
                    await asyncio.to_thread(trainer.close)
                if standalone:
                    await asyncio.to_thread(synthetic.close)
                if listener:
                    await asyncio.to_thread(listener.close)
        finally:
            storage.close()
            event("backend.stopped")

    app = FastAPI(title="RetailOS", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.state.storage = storage
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
    app.include_router(accounts_router(storage, workspace.mode, dates, settings.mode, store))
    if notifications:
        app.include_router(notifications_router(storage, notifications))
    if master:
        for router in (master_admin(storage, master, listener, warehouse), catalog_router(storage, mode="master"),
                       warehouse_router(storage, warehouse), analytics_router(storage, network=True),
                       predictive_router(storage, trainer), intelligence_router(storage, automation, network=True)):
            app.include_router(router)
    elif store:
        for router in (store_admin(storage, store, store_sync), catalog_router(storage, mode="store"),
                       inventory_router(storage, store_sync), orders_router(storage, store_sync),
                       pos_router(storage, store_sync)):
            app.include_router(router)
    elif standalone:
        for router in (catalog_router(storage), inventory_router(storage), orders_router(storage), pos_router(storage),
                       demo_router(storage), warehouse_router(storage, warehouse), analytics_router(storage),
                       analytics_demo_router(storage), predictive_router(storage, trainer),
                       predictive_demo_router(storage), synthetic.router(storage)):
            app.include_router(router)
        if not sandbox:
            app.include_router(ingestion_router(storage))
            app.include_router(decision_router(storage))
            app.include_router(procurement_router(storage))
            app.include_router(automation_router(storage, automation))
            app.include_router(intelligence_router(storage, automation))
            app.include_router(recovery.router())

    @app.middleware("http")
    async def response_headers(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/") and path not in {"/api/health", "/api/ready"}:
            supplied = request.headers.get("x-retailos-desktop", "").encode("latin-1")
            origin = request.headers.get("origin")
            expected_origin = f"http://{request.url.netloc}"
            if len(desktop_key) < 32 or not secrets.compare_digest(supplied, desktop_key.encode()):
                response = error(403, "desktop_required", "Open this workspace in RetailOS")
            elif request.method not in {"GET", "HEAD"} and origin != expected_origin:
                response = error(403, "origin_rejected", "Request origin does not match this workspace")
            else:
                response = await call_next(request)
        else:
            response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; connect-src 'self'; script-src 'self'; style-src 'self'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return error(exc.status_code, f"http_{exc.status_code}", str(exc.detail), exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return error(422, "invalid_request", "Invalid request parameters")

    @app.exception_handler(Exception)
    async def internal_error(request, exc):
        event("request.failed", kind=type(exc).__name__)
        return error(500, "internal_error", "The request could not be completed")

    @app.get("/api/health")
    def health():
        return {"status": "alive"}

    @app.get("/api/ready")
    def readiness():
        try:
            version = storage.check()
        except Exception as exc:
            event("storage.unavailable", kind=type(exc).__name__)
            return error(503, "storage_unavailable", "Local storage is unavailable")
        return {"status": "ready", "schema_version": version}

    @app.get("/")
    def index():
        if not (UI / "index.html").is_file():
            return error(503, "ui_missing", "Build the RetailOS frontend before launch")
        return FileResponse(UI / "index.html")

    app.mount("/assets", StaticFiles(directory=UI / "assets", check_dir=False), name="assets")
    return app
