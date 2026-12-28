import json
from dataclasses import dataclass

from .catalog import rows
from .decision_intelligence import IntelligencePolicy, fresh
from .decision_rules import one
from .predictive_features import synthetic_stores


LABELS = {
    "low_stock": "Critical low stock", "stockout": "Predicted stockout",
    "approval": "Replenishment approval", "excess": "Excess inventory review",
    "anomaly": "Sales anomaly review", "sync": "Store synchronization failure",
    "failure": "Decision execution failure",
}
INCIDENT_SECONDS = 5 * 60
MAX_EVIDENCE_AGE = 24 * 3600


@dataclass(frozen=True)
class Notice:
    key: str
    source: str
    store: str
    category: str
    severity: int


def synchronization_notices(db, now):
    for device in rows(db.execute("""SELECT d.id,d.store_id,d.last_contact,p.blocked_event
        FROM network_devices d JOIN stores s ON s.id=d.store_id
        LEFT JOIN sync_device_progress p ON p.device_id=d.id
        WHERE d.revoked_at IS NULL AND s.active=1
          AND (p.blocked_event IS NOT NULL OR d.last_contact<=?)
        ORDER BY d.last_contact DESC LIMIT 40""", (now - INCIDENT_SECONDS,))):
        episode = device["blocked_event"] or device["last_contact"]
        yield Notice(f"sync:{device['id']}:{episode}", device["id"], device["store_id"], "sync", 3)


def decision_notices(db, now, network, demo):
    run = one(db, "SELECT r.* FROM predictive_active p JOIN predictive_runs r ON r.id=p.run_id")
    if not run:
        return
    policy = IntelligencePolicy()
    freshness = {}
    for row in rows(db.execute("""SELECT id,store_id,severity,evidence,kind,status,quality
        FROM intelligence_decisions WHERE run_id=? AND expires_at>? AND created_at>=?
          AND status IN ('recommended','pending','failed') ORDER BY severity DESC,created_at DESC LIMIT 64""",
                               (run["id"], now, now - MAX_EVIDENCE_AGE))):
        store = row["store_id"]
        evidence = json.loads(row["evidence"])
        if evidence["synthetic"] or store in demo:
            continue
        if store not in freshness:
            freshness[store] = fresh(db, run, store, now, policy, network)
        if freshness[store]:
            continue
        category = None
        if row["kind"] == "stockout" and evidence["stock"] == 0:
            category = "low_stock"
        elif row["quality"] == "qualified":
            if row["kind"] == "replenishment" and row["status"] == "pending":
                category = "approval"
            elif row["kind"] in ("stockout", "excess", "anomaly"):
                category = row["kind"]
        if category:
            yield Notice(f"{category}:{row['id']}", row["id"], store, category, row["severity"])


def failed_notices(db, now, demo):
    for row in rows(db.execute("""SELECT d.id,d.store_id,d.evidence,max(h.recorded_at) AS failed_at
          FROM intelligence_decisions d JOIN intelligence_history h ON h.decision_id=d.id AND h.status='failed'
          WHERE d.status='failed' AND d.expires_at>? AND h.recorded_at>=?
          GROUP BY d.id ORDER BY failed_at DESC LIMIT 24""", (now, now - MAX_EVIDENCE_AGE))):
        if row["store_id"] not in demo and not json.loads(row["evidence"])["synthetic"]:
            yield Notice("failure:" + row["id"], row["id"], row["store_id"], "failure", 3)
    for row in rows(db.execute("""SELECT d.id,d.store_id,d.evidence,max(a.recorded_at) AS failed_at
          FROM decisions d JOIN decision_attempts a ON a.decision_id=d.id AND a.outcome='failed'
          WHERE d.status='failed' AND d.expires_at>? AND a.recorded_at>=?
          GROUP BY d.id ORDER BY failed_at DESC LIMIT 24""", (now, now - MAX_EVIDENCE_AGE))):
        if row["store_id"] not in demo and not json.loads(row["evidence"])["synthetic"]:
            yield Notice("purchase-failure:" + row["id"], row["id"], row["store_id"], "failure", 3)


def candidates(db, now, network):
    demo = synthetic_stores(db)
    if network:
        yield from synchronization_notices(db, now)
    yield from failed_notices(db, now, demo)
    yield from decision_notices(db, now, network, demo)
