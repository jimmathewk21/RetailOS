import json
import math
from datetime import datetime
from hashlib import sha256
from statistics import mean
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import Field, model_validator

from .accounts import Input, StoreId
from .auth import Principal, audit, principal
from .catalog import owner, rows
from .decision_rules import Review, access, inbound, now, one, scoped
from .predictive import ALGORITHM
from .predictive_features import synthetic_stores


Kind = Literal["replenishment", "stockout", "excess", "demand_change", "anomaly"]
KINDS = ("replenishment", "stockout", "excess", "demand_change", "anomaly")
RULE_VERSION = 1


class IntelligencePolicy(Input):
    mode: Literal["advisory", "human", "autonomous"] = "human"
    scheduled: bool = False
    interval_seconds: Annotated[int, Field(ge=30, le=86400)] = 300
    enabled: bool = False
    dry_run: bool = True
    emergency_stop: bool = False
    store_ids: Annotated[list[StoreId], Field(max_length=50)] = Field(default_factory=list)
    allowed_kinds: Annotated[list[Kind], Field(max_length=5)] = Field(default_factory=list)
    max_per_day: Annotated[int, Field(ge=1, le=25)] = 3
    cooldown_minutes: Annotated[int, Field(ge=5, le=1440)] = 60
    max_age_hours: Annotated[int, Field(ge=1, le=48)] = 24
    min_quality: Literal["limited", "qualified"] = "qualified"
    expires_hours: Annotated[int, Field(ge=1, le=48)] = 24

    @model_validator(mode="after")
    def validate_scope(self):
        if self.enabled and (self.mode != "autonomous" or not self.store_ids or not self.allowed_kinds):
            raise ValueError("Select autonomous mode, allowed Stores and signal types before enabling task creation")
        if len(set(self.store_ids)) != len(self.store_ids) or len(set(self.allowed_kinds)) != len(self.allowed_kinds):
            raise ValueError("Use unique Stores and signal types")
        return self


def intelligence_policy(db):
    record = db.execute("SELECT version,settings,owner_id FROM intelligence_policy").fetchone()
    return (record[0], IntelligencePolicy.model_validate_json(record[1]), record[2]) if record else (0, IntelligencePolicy(), None)


def configure(db, actor, policy):
    if any(not db.execute("SELECT 1 FROM stores WHERE id=? AND active=1", (store,)).fetchone()
           for store in policy.store_ids):
        raise HTTPException(422, "Select active Stores for this policy")
    db.execute("""INSERT INTO intelligence_policy VALUES (1,1,?,?)
                  ON CONFLICT(singleton) DO UPDATE SET version=version+1,settings=excluded.settings,owner_id=excluded.owner_id""",
               (policy.model_dump_json(), actor.id))
    audit(db, "intelligence.policy_changed", actor.id)


def scheduled_owner(db, user):
    if not user:
        return None
    row = db.execute("""SELECT u.id,u.username FROM users u JOIN user_roles r ON r.user_id=u.id
                        WHERE u.id=? AND u.enabled=1 AND r.role_id='owner'""", (user,)).fetchone()
    return Principal(row[0], row[1], ("owner",), (), ()) if row else None


def record_history(db, decision, actor, status, reason, at):
    db.execute("INSERT INTO intelligence_history(decision_id,actor_id,status,reason,recorded_at) VALUES (?,?,?,?,?)",
               (decision, actor.id, status, reason, at))
    audit(db, "intelligence." + status, actor.id, decision)


def prior_state(db, decision, actor, status, reason, at):
    db.execute("UPDATE intelligence_decisions SET status=? WHERE id=?", (status, decision))
    record_history(db, decision, actor, status, reason, at)


def fresh(db, row, store, at, policy, network):
    source = db.execute("SELECT id,revision FROM analytical_source").fetchone()
    if (row["algorithm"] != ALGORITHM or source != (row["source_id"], row["source_revision"])
            or not 0 <= at - int(datetime.fromisoformat(row["published_at"]).timestamp()) <= policy.max_age_hours * 3600):
        return "Publish and train on current business evidence."
    if not db.execute("SELECT 1 FROM stores WHERE id=? AND active=1", (store,)).fetchone():
        return "The Store is inactive."
    if network:
        device = db.execute("""SELECT d.revoked_at,p.pending,p.last_sync,p.error,p.catalog_revision,
            (SELECT max(revision) FROM sync_catalogs WHERE store_id=d.store_id)
            FROM network_devices d LEFT JOIN sync_device_progress p ON p.device_id=d.id
            WHERE d.store_id=?""", (store,)).fetchone()
        if (not device or device[0] is not None or device[1] != 0 or device[2] is None
                or at - device[2] > 120 or device[3] or device[4] != device[5]):
            return "Store synchronization is incomplete or stale."
    return None


def findings(db, row, data, advice, network):
    stock = data["stock"]
    threshold = data["threshold"]
    if stock <= threshold or data["risk"]["level"] == "high":
        yield "stockout", 3 if stock == 0 or data["risk"]["level"] == "high" else 2, {
            "summary": "Review three-day stockout risk or the configured low-stock threshold.",
            "stock": stock, "threshold": threshold, "method": data["risk"]["method"], "level": data["risk"]["level"],
        }
    if advice:
        incoming = None if network else inbound(db, row["store_id"], row["product_id"])
        quantity = min(1_000_000, max(0, math.ceil(advice["target_units"]) - stock - (incoming or 0)))
        if quantity:
            yield "replenishment", 3 if advice["urgency"] == "high" else 2, {
                "summary": "Review a replenishment proposal and confirm lead time and inbound units.",
                "stock": stock, "inbound": incoming, "quantity": quantity, "estimated_minor": quantity * data["cost_minor"],
                "method": advice["method"], "forecast_state": advice["forecast_state"],
            }
    if data.get("excess", {}).get("state") == "review":
        yield "excess", 1, {"summary": "Review stock cover and recent receipts.", **data["excess"], "stock": stock}
    for item in data["anomalies"]["observations"][:2]:
        yield "anomaly", 2, {"summary": "Investigate unusual daily revenue against the weekday range.", **item}
    observations = data.get("observations", [])
    earlier = [o["sold"] for o in observations[:-7] if o["demand_usable"] and o["sold"] is not None]
    recent = [o["sold"] for o in observations[-7:] if o["demand_usable"] and o["sold"] is not None]
    if len(earlier) >= 14 and len(recent) >= 5:
        before, after = mean(earlier), mean(recent)
        if abs(after - before) >= max(1, before * .5):
            yield "demand_change", 2, {"summary": "Review the change in observed in-stock demand.",
                "prior_daily_units": round(before, 2), "latest_daily_units": round(after, 2),
                "prior_days": len(earlier), "latest_days": len(recent)}


def decision_quality(kind, data, evidence):
    qualified = (data["usable_days"] >= 35 and (kind != "replenishment" or evidence["forecast_state"] == "evaluated")
                 and (kind != "stockout" or evidence["stock"] == 0 or evidence["method"] == "balanced_logistic")
                 and (kind != "anomaly" or evidence["baseline_samples"] >= 5))
    return "qualified" if qualified else "limited"


def execution_block(db, decision, at, policy, network):
    if policy.emergency_stop or policy.mode == "advisory":
        return "Task execution is disabled by policy."
    if at >= decision["expires_at"]:
        return "Decision expired."
    evidence = json.loads(decision["evidence"])
    if evidence["synthetic"] or decision["store_id"] in synthetic_stores(db):
        return "Synthetic evidence cannot create review tasks."
    run = one(db, """SELECT r.* FROM predictive_active a JOIN predictive_runs r ON r.id=a.run_id
                     WHERE r.id=?""", (decision["run_id"],))
    if not run:
        return "This decision belongs to a superseded model."
    if decision["kind"] == "replenishment" and not network and evidence["inbound"] != inbound(
        db, decision["store_id"], decision["product_id"]
    ):
        return "Outstanding replenishment changed. Evaluate again."
    return fresh(db, run, decision["store_id"], at, policy, network)


def autonomy_block(db, decision, at, policy):
    if not policy.enabled or decision["store_id"] not in policy.store_ids or decision["kind"] not in policy.allowed_kinds:
        return "Task type or Store is outside the enabled policy."
    if policy.min_quality == "qualified" and decision["quality"] != "qualified":
        return "Evidence quality is below the policy minimum."
    day_start = at - at % 86400
    count = db.execute("SELECT count(*) FROM intelligence_tasks WHERE mode='autonomous' AND created_at>=?",
                       (day_start,)).fetchone()[0]
    if count >= policy.max_per_day:
        return "Daily task limit reached."
    if db.execute("""SELECT 1 FROM intelligence_tasks WHERE mode='autonomous' AND store_id=?
                     AND created_at>? LIMIT 1""", (decision["store_id"], at - policy.cooldown_minutes * 60)).fetchone():
        return "Store cooldown is active."
    return None


def create_task(db, decision, actor, at, policy_version, mode, reason="Creating internal review task"):
    existing = one(db, "SELECT * FROM intelligence_tasks WHERE decision_id=?", (decision["id"],))
    if existing:
        return existing
    identifier = uuid4().hex
    db.execute("SAVEPOINT review_task")
    try:
        prior_state(db, decision["id"], actor, "executing", reason, at)
        db.execute("""INSERT INTO intelligence_tasks(id,decision_id,store_id,created_at,actor_id,policy_version,mode)
                      VALUES (?,?,?,?,?,?,?)""",
                   (identifier, decision["id"], decision["store_id"], at, actor.id, policy_version, mode))
        prior_state(db, decision["id"], actor, "executed", "Internal review task created", at)
    except Exception:
        db.execute("ROLLBACK TO review_task")
        prior_state(db, decision["id"], actor, "failed", "Review task creation rolled back", at)
        return None
    finally:
        db.execute("RELEASE review_task")
    return one(db, "SELECT * FROM intelligence_tasks WHERE id=?", (identifier,))


def evaluate_intelligence(db, actor, at, *, network=False):
    version, policy, policy_owner = intelligence_policy(db)
    result = dict(recommended=0, pending=0, created=0, skipped=0, dry_run=0, expired=0, failed=0)
    simulated_stores = set()
    today_count = db.execute("SELECT count(*) FROM intelligence_tasks WHERE mode='autonomous' AND created_at>=?",
                             (at - at % 86400,)).fetchone()[0]
    for identifier, in db.execute("""SELECT id FROM intelligence_decisions WHERE expires_at<=?
            AND status IN ('recommended','pending','approved','failed') ORDER BY expires_at LIMIT 100""", (at,)).fetchall():
        prior_state(db, identifier, actor, "expired", "The review window ended", at)
        result["expired"] += 1
    organization = db.execute("SELECT organization_id FROM network_runtime WHERE mode='master'").fetchone()
    source_id = db.execute("SELECT id FROM analytical_source").fetchone()[0]
    organization_id = organization[0] if organization else source_id
    demo_stores = synthetic_stores(db)
    candidates = rows(db.execute("""SELECT p.store_id,p.product_id,p.artifact,a.advice,r.id AS run_id,
        r.algorithm,r.source_id,r.source_revision,r.published_at FROM predictive_series p
        JOIN predictive_active m ON m.run_id=p.run_id JOIN predictive_runs r ON r.id=p.run_id
        LEFT JOIN reorder_advice a USING(run_id,store_id,product_id)
        ORDER BY p.store_id,p.product_id LIMIT 16"""))
    for row in candidates:
        store, product = row["store_id"], row["product_id"]
        if fresh(db, row, store, at, policy, network):
            result["skipped"] += 1
            continue
        data = json.loads(row["artifact"])
        data["synthetic"] = data["synthetic"] or store in demo_stores
        advice = json.loads(row["advice"]) if row["advice"] else None
        for kind, severity, evidence in findings(db, row, data, advice, network):
            quality = decision_quality(kind, data, evidence)
            evidence = {**evidence, "source_published_at": row["published_at"], "cutoff": data["data_end"],
                        "synthetic": data["synthetic"], "proposed_action": "create_review_task",
                        "expected_impact": "Routes evidence for internal review"}
            # Publication time may change when unrelated facts are refreshed.
            signature = [organization_id, store, product, kind, RULE_VERSION,
                         {key: value for key, value in evidence.items() if key != "source_published_at"}]
            fingerprint = sha256(json.dumps(signature, sort_keys=True).encode()).hexdigest()
            decision = one(db, "SELECT * FROM intelligence_decisions WHERE fingerprint=?", (fingerprint,))
            if not decision:
                identifier = uuid4().hex
                state = "pending" if policy.mode == "human" and not data["synthetic"] else "recommended"
                db.execute("INSERT INTO intelligence_decisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (identifier, fingerprint, organization_id, store, product, row["run_id"], kind,
                            severity, quality, RULE_VERSION, version, json.dumps(evidence), state, at,
                            at + policy.expires_hours * 3600))
                record_history(db, identifier, actor, "detected", "The rule matched published evidence", at)
                record_history(db, identifier, actor, state, "Internal review task proposed", at)
                decision = one(db, "SELECT * FROM intelligence_decisions WHERE id=?", (identifier,))
                result[state] += 1
            if policy.mode != "autonomous" or decision["status"] != "recommended":
                continue
            executor = scheduled_owner(db, policy_owner)
            if (not executor or execution_block(db, decision, at, policy, network)
                    or autonomy_block(db, decision, at, policy)):
                result["skipped"] += 1
            elif policy.dry_run:
                if store in simulated_stores or today_count + result["dry_run"] >= policy.max_per_day:
                    result["skipped"] += 1
                else:
                    simulated_stores.add(store)
                    result["dry_run"] += 1
            else:
                receipt = create_task(db, decision, executor, at, version, "autonomous")
                result["created" if receipt else "failed"] += 1
    return result


def intelligence_router(storage, automation, *, network=False):
    router = APIRouter(prefix="/api/decisions/intelligence")

    @router.get("")
    def workspace(request: Request, store: StoreId | None = None):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require("decisions.read", store)
            scope, args = scoped(actor, "d.store_id")
            store_scope, store_args = scoped(actor, "s.id")
            data = rows(db.execute(f"""SELECT d.id,d.kind,d.store_id,d.product_id,d.status,d.severity,d.quality,
                       d.run_id,d.rule_version,d.policy_version,d.evidence,d.created_at,d.expires_at,
                       s.name AS store,p.name AS product FROM intelligence_decisions d
                       JOIN stores s ON s.id=d.store_id JOIN products p ON p.id=d.product_id
                       WHERE (? IS NULL OR d.store_id=?){scope}
                       ORDER BY d.created_at DESC,d.severity DESC,d.id LIMIT 100""", [store, store, *args]))
            version, policy, _ = intelligence_policy(db)
            health = {}
            active = one(db, "SELECT r.* FROM predictive_active a JOIN predictive_runs r ON r.id=a.run_id")
            checked_at = now()
            for row in data:
                row["evidence"] = json.loads(row["evidence"])
                if row["status"] not in ("recommended", "pending", "approved", "failed"):
                    continue
                store_id = row["store_id"]
                if not active or active["id"] != row["run_id"]:
                    row["blocked_reason"] = "This decision belongs to a superseded model."
                else:
                    if store_id not in health:
                        health[store_id] = fresh(db, active, store_id, checked_at, policy, network)
                    row["blocked_reason"] = health[store_id]
            is_owner = "owner" in actor.roles
            latest = one(db, "SELECT outcome,result,started_at FROM decision_runs ORDER BY rowid DESC LIMIT 1") if is_owner else None
            return {"decisions": data, "mode": policy.mode, "stopped": policy.emergency_stop,
                    "policy": policy.model_dump() if is_owner else None, "version": version if is_owner else None,
                    "latest": latest, "stores": rows(db.execute(
                        f"SELECT s.id,s.name,s.active FROM stores s WHERE 1=1{store_scope} ORDER BY s.name,s.id", store_args))}

    @router.put("/policy")
    def set_policy(data: IntelligencePolicy, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            configure(db, actor, data)
        return {"status": "updated"}

    @router.post("/stop")
    def stop(request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            owner(actor)
            if not db.execute("""UPDATE intelligence_policy SET version=version+1,
                                 settings=json_set(settings,'$.emergency_stop',json('true'),'$.enabled',json('false'))""").rowcount:
                configure(db, actor, IntelligencePolicy(emergency_stop=True))
            audit(db, "intelligence.emergency_stop", actor.id)
        return {"status": "stopped"}

    @router.post("/evaluate")
    def evaluate(request: Request):
        return automation.evaluate(request, intelligence_only=True)

    def get_decision(db, request, identifier, *, write=False):
        actor = principal(db, request)
        access(actor, None, write=write)
        decision = one(db, "SELECT * FROM intelligence_decisions WHERE id=?", (identifier,))
        if not decision:
            raise HTTPException(404, "Decision not found")
        access(actor, decision["store_id"], write=write)
        return actor, decision

    @router.get("/{identifier}")
    def detail(identifier: StoreId, request: Request):
        with storage.read() as db:
            _, decision = get_decision(db, request, identifier)
            return {
                "history": rows(db.execute("""SELECT h.status,h.reason,h.recorded_at,u.username
                    FROM intelligence_history h JOIN users u ON u.id=h.actor_id
                    WHERE h.decision_id=? ORDER BY h.id""", (identifier,))),
                "receipt": one(db, "SELECT * FROM intelligence_tasks WHERE decision_id=?", (identifier,)),
            }

    @router.post("/{identifier}/{action}")
    def review(identifier: StoreId, action: Literal["approve", "reject", "cancel", "execute", "dismiss"],
               data: Review, request: Request):
        at = now()
        blocked = None
        receipt = None
        next_state = {"approve": "approved", "reject": "rejected", "cancel": "cancelled",
                      "execute": "executed", "dismiss": "executed"}[action]
        with storage.transaction() as db:
            actor, decision = get_decision(db, request, identifier, write=True)
            version, policy, _ = intelligence_policy(db)
            existing = one(db, "SELECT * FROM intelligence_tasks WHERE decision_id=?", (identifier,))
            if action == "execute" and existing:
                return {"status": "executed", "receipt": existing}
            if action == "dismiss":
                if not existing:
                    raise HTTPException(409, "There is no review task to dismiss")
                if existing["dismissed_at"] is None:
                    db.execute("UPDATE intelligence_tasks SET dismissed_at=? WHERE decision_id=?", (at, identifier))
                    record_history(db, identifier, actor, "dismissed", data.reason, at)
                return {"status": "dismissed"}
            allowed = {"approve": ("pending", "recommended"), "reject": ("pending", "recommended"),
                       "cancel": ("pending", "recommended", "approved", "failed"), "execute": ("approved", "failed")}
            if decision["status"] not in allowed[action]:
                raise HTTPException(409, "This action is unavailable in the current decision state")
            if at >= decision["expires_at"]:
                blocked = "Decision expired."
                prior_state(db, identifier, actor, "expired", blocked, at)
            elif action in ("approve", "execute"):
                blocked = ("Switch to human approval mode before approving or executing this proposal."
                           if policy.mode != "human" else execution_block(db, decision, at, policy, network))
                if blocked:
                    record_history(db, identifier, actor, "blocked", blocked, at)
                elif action == "execute":
                    receipt = create_task(db, decision, actor, at, version, "human", data.reason)
                    if not receipt:
                        blocked = "Review task creation failed and was rolled back."
                else:
                    prior_state(db, identifier, actor, next_state, data.reason, at)
            else:
                prior_state(db, identifier, actor, next_state, data.reason, at)
        if blocked:
            raise HTTPException(409, blocked)
        return {"status": next_state, "receipt": receipt}

    return router
