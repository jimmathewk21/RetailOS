import logging
import threading
from datetime import datetime, timezone
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request

from .accounts import Input, NewAccount
from .auth import hash_password, principal
from .catalog import owner
from .storage import Storage
from .synthetic import VERSION, Simulation, simulate
from .synthetic_workspace import MARKER, SLOTS, read_json, safe_path, write_json
from .warehouse import Warehouse


log = logging.getLogger("retailos")
RUNNING = {"queued", "generating", "reconciling", "publishing"}


class Start(Input):
    config: Simulation
    account: NewAccount
    confirmation: Literal["GENERATE", "REPLACE"]


class Selection(Input):
    target: Literal["live", "synthetic"]


class Cancelled(Exception):
    pass


class SyntheticJobs:
    def __init__(self, workspace):
        self.workspace = workspace
        self.guard = threading.Lock()
        self.cancelled = threading.Event()
        self.thread = None
        self.progress = {}

    def recover(self):
        if self.workspace.mode == "live":
            try:
                state = self.workspace.state()
                if state.get("job", {}).get("status") in RUNNING:
                    state["job"].update(status="failed", message="Interrupted by shutdown. Start a fresh run.")
                    self.workspace.save(state)
            except (OSError, ValueError):
                log.warning("synthetic.control_unavailable")

    def close(self):
        with self.guard:
            self.cancelled.set()
            thread = self.thread
        if thread:
            thread.join()

    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def state(self):
        try:
            return self.workspace.state()
        except (OSError, ValueError):
            raise HTTPException(409, "Synthetic workspace metadata is unavailable. The primary workspace is still accessible.") from None

    def status(self):
        with self.guard:
            state = self.state()
            current = state.get("current")
            dataset = None
            if current:
                directory = self.workspace.root / current
                try:
                    if safe_path(directory, directory=True):
                        dataset = read_json(directory / MARKER)
                except (OSError, ValueError):
                    raise HTTPException(409, "The synthetic dataset metadata is unavailable.") from None
            return {"mode": self.workspace.mode, "next": state.get("next", "live"),
                    "dataset": dataset if dataset and dataset.get("status") == "ready" else None,
                    "job": state.get("job"), "progress": self.progress, "version": VERSION}

    def start(self, data):
        if self.workspace.mode != "live":
            raise HTTPException(409, "Open the primary workspace to generate or replace a dataset.")
        with self.guard:
            if self.busy():
                raise HTTPException(409, "Generation is already running.")
            state = self.state()
            current = state.get("current")
            if data.confirmation != ("REPLACE" if current else "GENERATE"):
                raise HTTPException(422, "Confirm generation or replacement as indicated in the Data Hub.")
            if state.get("next") == "synthetic":
                raise HTTPException(409, "Schedule the primary workspace for next launch before replacing the dataset.")
            run_id = uuid4().hex
            slot = SLOTS[1] if current == SLOTS[0] else SLOTS[0]
            job = {"run_id": run_id, "version": VERSION, "status": "queued", "config": data.config.model_dump(),
                   "started_at": datetime.now(timezone.utc).isoformat()}
            encoded = hash_password(data.account.password)
            self.workspace.save({**state, "job": job})
            self.cancelled.clear()
            self.progress = {}
            self.thread = threading.Thread(target=self.run, args=(slot, job, data.config, data.account.username, encoded),
                                           name="synthetic-generator", daemon=True)
            self.thread.start()
            return job.copy()

    def report(self, phase, days, counts):
        if self.cancelled.is_set():
            raise Cancelled()
        with self.guard:
            self.progress = {"phase": phase, "days": days, "counts": counts}

    def run(self, slot, job, config, username, encoded):
        started = perf_counter()
        storage = None
        phase = "preparing"
        try:
            directory = self.workspace.prepare(slot, job["run_id"])
            storage = Storage(directory)
            storage.open()
            phase = "generating"
            summary = simulate(storage, config, job["run_id"], username, encoded, self.report)
            generation_seconds = perf_counter() - started
            phase = "publishing"
            self.report(phase, config.days, summary)
            publish_start = perf_counter()
            warehouse = Warehouse(storage)
            warehouse.initialize()
            if not warehouse.publish():
                raise RuntimeError("Initial warehouse publication did not run")
            publication = warehouse.status()
            if publication["pending"] or not publication["published_at"]:
                raise RuntimeError("Synthetic publication is incomplete")
            publish_seconds = perf_counter() - publish_start
            storage.close()
            storage = None
            result = {"summary": summary, "publication": publication, "generation_seconds": round(generation_seconds, 3),
                      "publication_seconds": round(publish_seconds, 3),
                      "sqlite_bytes": (directory / "operations.sqlite3").stat().st_size,
                      "duckdb_bytes": (directory / "analytics.duckdb").stat().st_size,
                      "truth_bytes": (directory / "truth.jsonl").stat().st_size}
            with self.guard:
                if self.cancelled.is_set():
                    raise Cancelled()
                complete = {**job, "status": "ready", **result}
                write_json(directory / MARKER, {"kind": "retailos-synthetic", **complete})
                self.workspace.save({**self.workspace.state(), "current": slot, "job": complete})
        except Cancelled:
            self.finish(job, "cancelled", "Generation cancelled. The previous dataset is still available if one existed.")
        except Exception as exc:
            log.warning("synthetic.generation_failed phase=%s kind=%s", phase, type(exc).__name__)
            message = {
                "preparing": "Could not prepare the managed slot. Check available disk space and workspace permissions.",
                "generating": "The generated records could not be written or reconciled.",
                "publishing": "The generated dataset could not be published or activated. The previous dataset was kept.",
            }
            self.finish(job, "failed", message[phase])
        finally:
            if storage:
                storage.close()

    def finish(self, job, status, message):
        try:
            with self.guard:
                self.workspace.save({**self.workspace.state(), "job": {**job, "status": status, "message": message}})
        except (OSError, ValueError):
            log.warning("synthetic.job_state_unavailable")

    def router(self, storage):
        router = APIRouter(prefix="/api/synthetic")

        def authorize(request):
            with storage.read() as db:
                owner(principal(db, request))

        @router.get("")
        def status(request: Request):
            authorize(request)
            return self.status()

        @router.post("/preview")
        def preview(config: Simulation, request: Request):
            authorize(request)
            if self.workspace.mode != "live":
                raise HTTPException(409, "Configure generation in the primary workspace.")
            return config.estimate()

        @router.post("/runs", status_code=202)
        def start(data: Start, request: Request):
            authorize(request)
            return self.start(data)

        @router.post("/cancel", status_code=202)
        def cancel(request: Request):
            authorize(request)
            with self.guard:
                if self.workspace.mode != "live" or not self.busy() or self.state().get("job", {}).get("status") not in RUNNING:
                    raise HTTPException(409, "There is no generation run to cancel.")
                self.cancelled.set()
            return {"cancellation_requested": True}

        @router.post("/switch")
        def switch(data: Selection, request: Request):
            authorize(request)
            with self.guard:
                if self.busy():
                    raise HTTPException(409, "Wait for the running generation to finish or cancel it.")
                state = self.state()
                if data.target == "synthetic" and not state.get("current"):
                    raise HTTPException(409, "Generate and publish a dataset before opening it.")
                self.workspace.save({**state, "next": data.target})
            return {"next": data.target}

        return router
