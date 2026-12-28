INTELLIGENCE_MIGRATION = (
    """CREATE TABLE intelligence_policy (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        version INTEGER NOT NULL CHECK(version>0), settings TEXT NOT NULL CHECK(json_valid(settings)),
        owner_id TEXT REFERENCES users(id)
    ) STRICT""",
    """CREATE TABLE intelligence_decisions (
        id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE,
        organization_id TEXT NOT NULL, store_id TEXT NOT NULL REFERENCES stores(id),
        product_id TEXT NOT NULL REFERENCES products(id), run_id TEXT NOT NULL REFERENCES predictive_runs(id),
        kind TEXT NOT NULL, severity INTEGER NOT NULL CHECK(severity BETWEEN 1 AND 3),
        quality TEXT NOT NULL CHECK(quality IN ('limited','qualified')),
        rule_version INTEGER NOT NULL, policy_version INTEGER NOT NULL,
        evidence TEXT NOT NULL CHECK(json_valid(evidence)),
        status TEXT NOT NULL CHECK(status IN
            ('recommended','pending','approved','rejected','expired','executing','executed','failed','cancelled')),
        created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL CHECK(expires_at>created_at)
    ) STRICT""",
    "CREATE INDEX intelligence_scope ON intelligence_decisions(store_id,created_at)",
    """CREATE TABLE intelligence_history (
        id INTEGER PRIMARY KEY, decision_id TEXT NOT NULL REFERENCES intelligence_decisions(id),
        actor_id TEXT NOT NULL REFERENCES users(id), status TEXT NOT NULL, reason TEXT NOT NULL,
        recorded_at INTEGER NOT NULL
    ) STRICT""",
    "CREATE INDEX intelligence_history_by_decision ON intelligence_history(decision_id,id)",
    """CREATE TABLE intelligence_tasks (
        id TEXT PRIMARY KEY, decision_id TEXT NOT NULL UNIQUE REFERENCES intelligence_decisions(id),
        store_id TEXT NOT NULL REFERENCES stores(id), created_at INTEGER NOT NULL,
        dismissed_at INTEGER, actor_id TEXT NOT NULL REFERENCES users(id),
        policy_version INTEGER NOT NULL, mode TEXT NOT NULL CHECK(mode IN ('human','autonomous'))
    ) STRICT""",
    "CREATE INDEX intelligence_task_limits ON intelligence_tasks(mode,created_at,store_id)",
    *(f"""CREATE TRIGGER intelligence_history_immutable_{action.lower()} BEFORE {action} ON intelligence_history
          BEGIN SELECT RAISE(ABORT,'Decision history is immutable'); END""" for action in ("UPDATE", "DELETE")),
)
