DECISION_MIGRATION = (
    """CREATE TABLE suppliers (
        id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL,
        active INTEGER NOT NULL CHECK(active IN (0,1))
    ) STRICT""",
    """CREATE TABLE decisions (
        id TEXT PRIMARY KEY, recommendation_id TEXT NOT NULL REFERENCES reorder_advice(id),
        kind TEXT NOT NULL CHECK(kind IN ('replenishment','transfer')),
        store_id TEXT NOT NULL REFERENCES stores(id), source_store_id TEXT REFERENCES stores(id),
        product_id TEXT NOT NULL REFERENCES products(id), supplier_id TEXT REFERENCES suppliers(id),
        quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 1000000),
        unit_minor INTEGER NOT NULL CHECK(unit_minor BETWEEN 0 AND 100000000),
        priority INTEGER NOT NULL CHECK(priority BETWEEN 0 AND 100),
        justification TEXT NOT NULL, evidence TEXT NOT NULL,
        actor_id TEXT NOT NULL REFERENCES users(id),
        created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL CHECK(expires_at > created_at),
        status TEXT NOT NULL CHECK(status IN
          ('pending','approved','rejected','expired','executed','failed','superseded','cancelled')),
        CHECK((kind='replenishment' AND supplier_id IS NOT NULL AND source_store_id IS NULL) OR
              (kind='transfer' AND source_store_id IS NOT NULL AND source_store_id<>store_id AND supplier_id IS NULL))
    ) STRICT""",
    """CREATE UNIQUE INDEX decision_active_pair ON decisions(store_id,product_id)
       WHERE status IN ('pending','approved','failed')""",
    """CREATE UNIQUE INDEX decision_executed_recommendation ON decisions(recommendation_id)
       WHERE status='executed'""",
    """CREATE TRIGGER decision_freeze BEFORE UPDATE OF id,recommendation_id,kind,store_id,
       source_store_id,product_id,supplier_id,quantity,unit_minor,priority,justification,evidence,actor_id,
       created_at,expires_at ON decisions BEGIN SELECT RAISE(ABORT,'Frozen decision'); END""",
    """CREATE TRIGGER decision_transition BEFORE UPDATE OF status ON decisions
       WHEN NOT (
          (OLD.status='pending' AND NEW.status IN ('approved','rejected','expired','superseded','cancelled')) OR
          (OLD.status IN ('approved','failed') AND NEW.status IN ('executed','failed','expired','superseded','cancelled'))
       ) BEGIN SELECT RAISE(ABORT,'Invalid decision transition'); END""",
    """CREATE TABLE decision_history (
        id TEXT PRIMARY KEY, decision_id TEXT NOT NULL REFERENCES decisions(id),
        actor_id TEXT NOT NULL REFERENCES users(id), status TEXT NOT NULL, reason TEXT NOT NULL,
        recorded_at INTEGER NOT NULL
    ) STRICT""",
    "CREATE INDEX decision_history_lookup ON decision_history(decision_id)",
    """CREATE TABLE decision_attempts (
        id TEXT PRIMARY KEY, decision_id TEXT NOT NULL REFERENCES decisions(id),
        actor_id TEXT NOT NULL REFERENCES users(id), recorded_at INTEGER NOT NULL,
        outcome TEXT NOT NULL CHECK(outcome IN ('executed','failed','blocked')), reason TEXT NOT NULL
    ) STRICT""",
    """CREATE TABLE execution_receipts (
        id TEXT PRIMARY KEY REFERENCES decision_attempts(id), decision_id TEXT NOT NULL UNIQUE REFERENCES decisions(id),
        actor_id TEXT NOT NULL REFERENCES users(id), recorded_at INTEGER NOT NULL, result TEXT NOT NULL
    ) STRICT""",
    """CREATE TABLE purchase_orders (
        id TEXT PRIMARY KEY, decision_id TEXT NOT NULL UNIQUE REFERENCES decisions(id),
        store_id TEXT NOT NULL REFERENCES stores(id), product_id TEXT NOT NULL REFERENCES products(id),
        supplier_id TEXT NOT NULL REFERENCES suppliers(id),
        quantity INTEGER NOT NULL CHECK(quantity BETWEEN 1 AND 1000000),
        unit_minor INTEGER NOT NULL CHECK(unit_minor BETWEEN 0 AND 100000000),
        status TEXT NOT NULL CHECK(status IN ('open','received','cancelled')),
        created_by TEXT NOT NULL REFERENCES users(id), created_at INTEGER NOT NULL
    ) STRICT""",
    "CREATE INDEX purchase_inbound ON purchase_orders(store_id,product_id,status)",
    """CREATE TABLE purchase_history (
        id TEXT PRIMARY KEY, purchase_id TEXT NOT NULL REFERENCES purchase_orders(id),
        actor_id TEXT NOT NULL REFERENCES users(id), status TEXT NOT NULL, reason TEXT NOT NULL,
        recorded_at INTEGER NOT NULL, result TEXT
    ) STRICT""",
    "CREATE UNIQUE INDEX purchase_closed_once ON purchase_history(purchase_id) WHERE status IN ('received','cancelled')",
    """CREATE TABLE decision_notifications (
        id TEXT PRIMARY KEY, dedupe TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
        store_id TEXT NOT NULL REFERENCES stores(id), source_store_id TEXT REFERENCES stores(id),
        decision_id TEXT REFERENCES decisions(id), product_id TEXT REFERENCES products(id),
        title TEXT NOT NULL, body TEXT NOT NULL, recorded_at INTEGER NOT NULL
    ) STRICT""",
    """CREATE TABLE decision_notification_reads (
        notification_id TEXT NOT NULL REFERENCES decision_notifications(id),
        user_id TEXT NOT NULL REFERENCES users(id), PRIMARY KEY(notification_id,user_id)
    ) STRICT""",
    """CREATE TABLE decision_policy (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        cost_threshold_minor INTEGER NOT NULL CHECK(cost_threshold_minor>=0),
        max_quantity INTEGER NOT NULL CHECK(max_quantity BETWEEN 1 AND 1000000),
        expires_hours INTEGER NOT NULL CHECK(expires_hours BETWEEN 1 AND 168),
        max_age_hours INTEGER NOT NULL CHECK(max_age_hours BETWEEN 1 AND 168),
        source_reserve INTEGER NOT NULL CHECK(source_reserve>=0),
        enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
        interval_seconds INTEGER NOT NULL CHECK(interval_seconds BETWEEN 30 AND 86400),
        enabled_by TEXT REFERENCES users(id)
    ) STRICT""",
    "INSERT INTO decision_policy VALUES(1,5000000,1000,24,48,4,0,300,NULL)",
    """CREATE TABLE decision_runs (
        id TEXT PRIMARY KEY, actor_id TEXT NOT NULL REFERENCES users(id), started_at INTEGER NOT NULL,
        finished_at INTEGER, outcome TEXT NOT NULL CHECK(outcome IN ('running','success','failed')),
        result TEXT
    ) STRICT""",
    "CREATE UNIQUE INDEX decision_run_once ON decision_runs(outcome) WHERE outcome='running'",
    *(f"INSERT INTO permissions VALUES ('{permission}')"
      for permission in ("decisions.read", "decisions.manage")),
    "INSERT INTO role_permissions VALUES ('manager','decisions.read'), ('manager','decisions.manage'), ('analyst','decisions.read')",
    *(f"""CREATE TRIGGER {table}_append_only_{action.lower()} BEFORE {action} ON {table}
          BEGIN SELECT RAISE(ABORT,'Append-only decision history'); END"""
      for table in ("decision_history", "decision_attempts", "execution_receipts", "purchase_history")
      for action in ("UPDATE", "DELETE")),
)
