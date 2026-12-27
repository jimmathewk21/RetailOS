import asyncio
import json
import logging
import threading
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request

from .auth import audit, principal
from .catalog import owner
from .decision_intelligence import evaluate_intelligence, intelligence_policy, scheduled_owner
from .decision_rules import (ACTIVE_SQL, RECOMMENDATIONS, Policy, Proposal, fresh, notice,
                             now, one, propose, record_state, settings, stock)


log = logging.getLogger("retailos")


class DecisionAutomation:
    def __init__(self, storage, *, network=False):
        self.storage = storage
        self.guard = threading.Lock()
        self.network = network

    def initialize(self):
        with self.storage.transaction() as db:
            db.execute("""UPDATE decision_runs SET outcome='failed',finished_at=?,result=?
                          WHERE outcome='running'""", (now(), "Evaluation was interrupted by shutdown"))

    async def loop(self, stop, poll=5):
        while True:
            try:
                await asyncio.wait_for(stop.wait(), poll)
                return
            except TimeoutError:
                try:
                    await asyncio.to_thread(self.evaluate)
                except Exception:
                    log.warning("Decision scheduler deferred an evaluation")

    def actor(self, db, request):
        if request is not None:
            actor = principal(db, request)
            owner(actor)
            return actor
        _, intelligence, configured_by = intelligence_policy(db)
        if intelligence.emergency_stop:
            return None
        if intelligence.scheduled:
            return scheduled_owner(db, configured_by)
        policy = settings(db)
        if not self.network and intelligence.mode == "human" and policy["enabled"]:
            return scheduled_owner(db, policy["enabled_by"])
        return None

    def evaluate(self, request=None, *, intelligence_only=False):
        if not self.guard.acquire(blocking=False):
            if request is not None:
                raise HTTPException(409, "A decision evaluation is already running")
            return None
        at = now()
        run = uuid4().hex
        try:
            with self.storage.read() as db:
                actor = self.actor(db, request)
                if actor is None:
                    return None
                policy = settings(db)
                _, intelligence, _ = intelligence_policy(db)
                last = db.execute("SELECT max(started_at) FROM decision_runs").fetchone()[0]
                interval = intelligence.interval_seconds if intelligence.scheduled else policy["interval_seconds"]
                if request is None and last is not None and at < last + interval:
                    return None
            with self.storage.transaction() as db:
                actor = self.actor(db, request)
                if actor is None:
                    return None
                db.execute("INSERT INTO decision_runs(id,actor_id,started_at,outcome) VALUES (?,?,?,'running')",
                           (run, actor.id, at))
            try:
                with self.storage.transaction() as db:
                    actor = self.actor(db, request)
                    if actor is None:
                        raise RuntimeError("Evaluation no longer authorized")
                    _, policy, _ = intelligence_policy(db)
                    report = {}
                    if (not intelligence_only and not self.network and policy.mode == "human" and not policy.emergency_stop
                            and (request is not None or settings(db)["enabled"])):
                        report.update(self.generate(db, actor, at))
                    if intelligence_only or (request is None and policy.scheduled):
                        report["intelligence"] = evaluate_intelligence(db, actor, at, network=self.network)
                    db.execute("UPDATE decision_runs SET finished_at=?,outcome='success',result=? WHERE id=?",
                               (now(), json.dumps(report), run))
                    audit(db, "decisions.evaluated", actor.id, run)
                return {"outcome": "success", **report}
            except Exception as exc:
                log.warning("Decision evaluation failed: %s", type(exc).__name__)
                with self.storage.transaction() as db:
                    db.execute("UPDATE decision_runs SET finished_at=?,outcome='failed',result=? WHERE id=?",
                               (now(), "Evaluation failed. No proposals or alerts from this run were committed.", run))
                if request is not None:
                    raise HTTPException(409, "Decision evaluation failed") from None
        finally:
            self.guard.release()

    @staticmethod
    def generate(db, actor, at):
        policy = settings(db)
        proposals = alerts = skipped = expired = 0
        for d in db.execute(f"""SELECT id,store_id,source_store_id,product_id FROM decisions
                                WHERE status IN {ACTIVE_SQL} AND expires_at<=? ORDER BY expires_at,id LIMIT 100""",
                            (at,)).fetchall():
            record_state(db, dict(zip(("id", "store_id", "source_store_id", "product_id"), d)),
                         actor.id, "expired", "The review window has ended", at)
            expired += 1
        supplier = db.execute("SELECT id FROM suppliers WHERE active=1 ORDER BY code,id LIMIT 1").fetchone()
        series = db.execute("""SELECT p.store_id,p.product_id,p.artifact,r.id,r.source_id,r.published_at,r.finished_at
                               FROM predictive_series p JOIN predictive_active a ON a.run_id=p.run_id
                               JOIN predictive_runs r ON r.id=p.run_id
                               JOIN stores s ON s.id=p.store_id JOIN products i ON i.id=p.product_id
                               WHERE s.active=1 AND i.active=1 ORDER BY p.store_id,p.product_id LIMIT 16""").fetchall()
        for store, product, payload, model, source_id, published, trained in series:
            try:
                fresh({"source_id": source_id, "published_at": published}, db, policy, at)
            except HTTPException:
                skipped += 1
                continue
            artifact = json.loads(payload)
            label = "Synthetic · " if artifact["synthetic"] else ""
            provenance = f" Model {model}, trained {trained} UTC, source {published}."
            risk = artifact["risk"]
            if risk["level"] == "high" and stock(db, store, product)[0] == artifact["stock"]:
                alerts += notice(db, f"risk:{store}:{product}:{artifact['forecast_start']}", "stockout",
                                 store, product, label + "High stockout risk",
                                 f"{artifact['product']} · {risk['method']}. {risk['explanation']}{provenance}", at)
            for item in artifact["anomalies"]["observations"]:
                alerts += notice(db, f"anomaly:{store}:{product}:{item['date']}", "anomaly",
                                 store, product, label + "Revenue anomaly to investigate",
                                 f"{artifact['product']} on {item['date']} · observed {item['observed_minor']} paise; "
                                 f"weekday baseline {item['baseline_minor']} paise.{provenance}", at)
        for record in db.execute(RECOMMENDATIONS + " ORDER BY a.store_id,a.product_id LIMIT 16").fetchall():
            recommendation = record[0]
            if not supplier or db.execute("SELECT 1 FROM decisions WHERE recommendation_id=?", (recommendation,)).fetchone():
                skipped += 1
                continue
            db.execute("SAVEPOINT auto_proposal")
            try:
                _, created = propose(db, actor, Proposal(recommendation_id=recommendation, kind="replenishment",
                                                        supplier_id=supplier[0],
                                                        justification="Scheduled replenishment proposal for human review."),
                                     policy, at)
                proposals += int(created)
            except HTTPException:
                db.execute("ROLLBACK TO auto_proposal")
                skipped += 1
            finally:
                db.execute("RELEASE auto_proposal")
        return {"proposals": proposals, "alerts": alerts, "skipped": skipped, "expired": expired}


def automation_router(storage, automation):
    router = APIRouter(prefix="/api/decisions/automation")

    @router.get("")
    def status(request: Request):
        with storage.read() as db:
            owner(principal(db, request))
            return {
                "policy": settings(db),
                "latest": one(db, "SELECT * FROM decision_runs ORDER BY rowid DESC LIMIT 1"),
                "last_success": one(db, "SELECT * FROM decision_runs WHERE outcome='success' ORDER BY rowid DESC LIMIT 1"),
            }

    @router.put("")
    def configure(data: Policy, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            db.execute("""UPDATE decision_policy SET cost_threshold_minor=?,max_quantity=?,expires_hours=?,max_age_hours=?,
                          source_reserve=?,enabled=?,interval_seconds=?,enabled_by=? WHERE singleton=1""",
                       (data.cost_threshold_minor, data.max_quantity, data.expires_hours, data.max_age_hours,
                        data.source_reserve, data.enabled, data.interval_seconds, actor.id if data.enabled else None))
            audit(db, "decisions.policy_changed", actor.id)
        return status(request)

    @router.post("/evaluate")
    def evaluate(request: Request):
        with storage.read() as db:
            owner(principal(db, request))
        return automation.evaluate(request)

    return router
