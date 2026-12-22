import json
import logging
import threading
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, model_validator

from .accounts import Input, StoreId
from .auth import audit, principal
from .catalog import owner, rows
from .predictive_features import age_days, load_snapshot
from .predictive_models import HORIZONS, anomalies, known, train_forecast, train_risk


log = logging.getLogger("retailos")
ALGORITHM = 1


class Training(Input):
    lead_days: Annotated[int, Field(ge=1, le=30)] = 5
    safety_days: Annotated[int, Field(ge=0, le=29)] = 2

    @model_validator(mode="after")
    def within_horizon(self):
        if self.lead_days + self.safety_days > 30:
            raise ValueError("Lead days plus safety days cannot exceed 30")
        return self


def recommend(pair, daily, settings, risk):
    lead = settings.lead_days
    safety = settings.safety_days
    target = sum(Decimal(str(value)) for value in daily[:lead + safety])
    stock = pair["stock"]
    quantity = max(0, int(target.to_integral_value(rounding=ROUND_CEILING)) - stock)
    rate = sum(Decimal(str(value)) for value in daily[:lead]) / lead
    coverage = round(float(stock / rate), 2) if rate else None
    return {
        "quantity": quantity, "estimated_minor": quantity * pair["cost_minor"],
        "coverage_days": coverage, "urgency": ("high" if quantity and (risk == "high" or stock < rate * lead)
                                              else "planned" if quantity else "none"),
        "lead_days": lead, "safety_days": safety, "stock": stock,
        "target_units": float(target),
        "explanation": "Target covers forecast demand during configured lead time and extra safety days. "
                       "Inbound purchase quantities are unavailable and excluded. Cost uses the published unit cost.",
    }


def train_pair(pair, settings):
    days = pair["days"]
    forecasts = {str(h): train_forecast(days, h) for h in HORIZONS}
    candidate = next((forecasts[str(h)] for h in HORIZONS if h >= settings.lead_days + settings.safety_days
                      and "daily" in forecasts[str(h)]), None)
    short = forecasts["7"].get("daily")
    risk = train_risk(days, pair["stock"], sum(short[:3]) if short else None)
    info = {k: v for k, v in pair.items() if k != "days"}
    info.update({
        "data_start": days[0].date.isoformat(), "data_end": days[-1].date.isoformat(),
        "forecast_start": (days[-1].date + timedelta(days=1)).isoformat(),
        "days": len(days), "usable_days": len(known([d.demand for d in days])),
        "unknown_stock_days": sum(d.stocked_out is None for d in days),
        "stockout_days": sum(d.stocked_out is True for d in days),
        "forecasts": forecasts, "risk": risk, "anomalies": anomalies(days),
    })
    advice = recommend(pair, candidate["daily"], settings, risk["level"]) if candidate else None
    if advice is not None:
        advice["method"] = candidate["method"]
        advice["forecast_state"] = candidate["state"]
    return info, advice


class Trainer:
    def __init__(self, storage):
        self.storage = storage
        self._guard = threading.Lock()
        self.thread = None

    def initialize(self):
        with self.storage.transaction() as db:
            db.execute("""UPDATE predictive_runs SET state='failed',error='Training interrupted before completion',
                          finished_at=CURRENT_TIMESTAMP WHERE state='running'""")

    def close(self):
        if self.thread:
            self.thread.join()

    def start(self, request, settings):
        serialized = settings.model_dump_json()
        with self._guard:
            with self.storage.analytical_read() as target, self.storage.transaction() as db:
                actor = principal(db, request)
                owner(actor)
                if self.thread and self.thread.is_alive():
                    raise HTTPException(409, "A training run is already active")
                checkpoint = target.execute("SELECT source_id,source_revision,published_at FROM publication_checkpoint").fetchone()
                current = db.execute("SELECT id,revision FROM analytical_source").fetchone()
                if not checkpoint or checkpoint[:2] != current:
                    raise HTTPException(409, "Publish the current warehouse before training")
                previous = db.execute("""SELECT id FROM predictive_runs WHERE source_id=? AND source_revision=?
                                         AND settings=? AND algorithm=? AND state='ready'""",
                                      (*current, serialized, ALGORITHM)).fetchone()
                if previous:
                    self.activate(db, previous[0])
                    return {"id": previous[0], "state": "ready", "reused": True}
                run = uuid4().hex
                db.execute("""INSERT INTO predictive_runs
                              (id,source_id,source_revision,published_at,settings,algorithm,state,actor_id)
                              VALUES (?,?,?,?,?,?,'running',?)""", (run, *checkpoint, serialized, ALGORITHM, actor.id))
                audit(db, "predictive.training_started", actor.id, run)
            self.thread = threading.Thread(target=self.run, args=(run, checkpoint[:2], settings),
                                           name="retailos-predictive", daemon=True)
            try:
                self.thread.start()
            except RuntimeError:
                self.fail(run, "The local training worker could not start")
                raise HTTPException(503, "Could not start training") from None
        return {"id": run, "state": "running", "reused": False}

    @staticmethod
    def activate(db, run):
        db.execute("""INSERT INTO predictive_active VALUES (1,?)
                      ON CONFLICT(singleton) DO UPDATE SET run_id=excluded.run_id""", (run,))

    def fail(self, run, reason):
        with self.storage.transaction() as db:
            db.execute("""UPDATE predictive_runs SET state='failed',error=?,finished_at=CURRENT_TIMESTAMP
                          WHERE id=?""", (reason, run))

    def run(self, run, checkpoint, settings):
        try:
            with self.storage.analytical_read() as target, self.storage.read() as db:
                snapshot = load_snapshot(target, db)
            if not snapshot or (snapshot["source_id"], snapshot["revision"]) != checkpoint:
                self.fail(run, "Published input changed before training could start. Retry on the latest snapshot.")
                return
            series = [train_pair(pair, settings) for pair in snapshot["pairs"]]
            if not any(payload["risk"]["level"] != "unavailable" or payload["anomalies"]["state"] == "available"
                       or any("daily" in forecast for forecast in payload["forecasts"].values())
                       for payload, _ in series):
                self.fail(run, "No usable time series in the published warehouse")
                return
            with self.storage.transaction() as db:
                if db.execute("SELECT id,revision FROM analytical_source").fetchone() != checkpoint:
                    db.execute("""UPDATE predictive_runs SET state='failed',finished_at=CURRENT_TIMESTAMP,
                                  error='Operational data changed during training. Publish and retry.' WHERE id=?""",
                               (run,))
                    return
                for payload, advice in series:
                    key = run, payload["store_id"], payload["product_id"]
                    db.execute("INSERT INTO predictive_series VALUES (?,?,?,?)",
                               (*key, json.dumps(payload, allow_nan=False)))
                    if advice is not None:
                        db.execute("INSERT INTO reorder_advice VALUES (?,?,?,?,?)",
                                   (uuid4().hex, *key, json.dumps(advice, allow_nan=False)))
                db.execute("""UPDATE predictive_runs SET state='ready',finished_at=CURRENT_TIMESTAMP,limited=?
                              WHERE id=?""", (snapshot["limited"], run))
                self.activate(db, run)
        except Exception as exc:
            log.error("Predictive training failed: %s", type(exc).__name__)
            self.fail(run, "Training failed. Any previous model remains active.")


def predictive_router(storage, trainer):
    router = APIRouter(prefix="/api/predictive")

    @router.post("/train", status_code=202)
    def train(request: Request, settings: Training):
        return trainer.start(request, settings)

    @router.get("")
    def report(request: Request, store: StoreId | None = None, product: StoreId | None = None):
        with storage.analytical_read() as target, storage.read() as db:
            actor = principal(db, request)
            scope = actor.store_scope("ai.read")
            if store:
                actor.require("ai.read", store)
            checkpoint = target.execute("SELECT source_id,source_revision,published_at FROM publication_checkpoint").fetchone()
            source = db.execute("SELECT id,revision FROM analytical_source").fetchone()
            scope_sql = "" if scope is None else " AND EXISTS(SELECT 1 FROM user_stores u WHERE u.user_id=? AND u.store_id=s.store_id)"
            filters = ([] if scope is None else [actor.id])
            active = rows(db.execute("""SELECT r.* FROM predictive_active a JOIN predictive_runs r ON r.id=a.run_id"""))
            latest = rows(db.execute("""SELECT id,state,error,queued_at,finished_at FROM predictive_runs
                                        ORDER BY rowid DESC LIMIT 1""")) if scope is None else []
            stores = rows(db.execute(f"""SELECT DISTINCT s.store_id AS id,t.name FROM
                           (SELECT id AS store_id FROM stores) s JOIN stores t ON t.id=s.store_id
                           WHERE t.active=1 {scope_sql} ORDER BY t.name,t.id""", filters))
            products = []
            series = []
            if active and active[0]["source_id"] == source[0]:
                run = active[0]
                products = rows(db.execute(f"""SELECT DISTINCT p.id,p.name,p.sku FROM predictive_series s
                                             JOIN products p ON p.id=s.product_id
                                             WHERE s.run_id=? {scope_sql} AND (? IS NULL OR s.store_id=?)
                                             ORDER BY p.name,p.id""", [run["id"], *filters, store, store]))
                for row in db.execute(f"""SELECT s.artifact,r.id,r.advice FROM predictive_series s
                                          LEFT JOIN reorder_advice r USING(run_id,store_id,product_id)
                                          WHERE s.run_id=? {scope_sql} AND (? IS NULL OR s.store_id=?)
                                            AND (? IS NULL OR s.product_id=?)""",
                                      [run["id"], *filters, store, store, product, product]):
                    payload = json.loads(row[0])
                    payload["advice"] = {"id": row[1], **json.loads(row[2])} if row[1] else None
                    for forecast in payload["forecasts"].values():
                        forecast.pop("coefficients", None)
                    payload["risk"].pop("model", None)
                    series.append(payload)
            else:
                run = None
            dirty = not checkpoint or checkpoint[:2] != source
            aged = bool(checkpoint and age_days(checkpoint[2]) > 0)
            stale = bool(run and (dirty or aged or run["source_revision"] != checkpoint[1]))
            return {
                "published_at": checkpoint[2] if checkpoint and checkpoint[0] == source[0] else None,
                "pending": dirty, "stale": stale, "source_aged": aged,
                "latest": latest[0] if latest else None, "stores": stores, "products": products,
                "model": {k: run[k] for k in ("id", "algorithm", "finished_at", "published_at", "limited")} if run else None,
                "series": sorted(series, key=lambda item: (
                    {"high": 0, "medium": 1, "low": 2, "unavailable": 3}[item["risk"]["level"]],
                    -(item["risk"]["score"] or 0), item["store"], item["product"],
                )),
            }

    return router
