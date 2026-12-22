DATA_MIGRATION = (
    """CREATE TABLE import_jobs (
        id TEXT PRIMARY KEY,
        dataset TEXT NOT NULL,
        file_name TEXT NOT NULL,
        content_digest TEXT NOT NULL,
        actor_id TEXT NOT NULL REFERENCES users(id),
        previewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        applied_at TEXT,
        applied_by TEXT REFERENCES users(id),
        UNIQUE(dataset, content_digest)
    ) STRICT""",
    """CREATE TABLE import_rows (
        job_id TEXT NOT NULL REFERENCES import_jobs(id),
        row_number INTEGER NOT NULL,
        source_key TEXT NOT NULL,
        data TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('valid','rejected','duplicate','accepted')),
        reason TEXT NOT NULL,
        PRIMARY KEY(job_id,row_number)
    ) STRICT""",
    """CREATE TABLE import_receipts (
        dataset TEXT NOT NULL,
        source_key TEXT NOT NULL,
        normalized TEXT NOT NULL,
        entity_id TEXT NOT NULL,
        job_id TEXT NOT NULL REFERENCES import_jobs(id),
        PRIMARY KEY(dataset,source_key)
    ) STRICT""",
    """CREATE TABLE shipments (
        id TEXT PRIMARY KEY,
        store_id TEXT NOT NULL REFERENCES stores(id),
        shipped_date TEXT NOT NULL,
        promised_date TEXT NOT NULL CHECK(promised_date >= shipped_date),
        delivered_date TEXT CHECK(delivered_date >= shipped_date)
    ) STRICT""",
    """CREATE TABLE analytical_source (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        id TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK(revision>=0)
    ) STRICT""",
    "INSERT INTO analytical_source VALUES (1, lower(hex(randomblob(16))), 0)",
    *(f"""CREATE TRIGGER analytical_{table}_{action.lower()} AFTER {action} ON {table}
          BEGIN UPDATE analytical_source SET revision=revision+1 WHERE singleton=1; END"""
      for table in ("products", "stores", "customers", "inventory", "inventory_movements", "orders",
                    "order_items", "order_reversals", "retail_events", "shipments")
      for action in ("INSERT", "UPDATE", "DELETE")),
)
