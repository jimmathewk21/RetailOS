PREDICTIVE_MIGRATION = (
    """CREATE TABLE predictive_runs (
        id TEXT PRIMARY KEY, source_id TEXT NOT NULL, source_revision INTEGER NOT NULL,
        published_at TEXT NOT NULL, settings TEXT NOT NULL, algorithm INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('running','ready','failed')),
        queued_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, finished_at TEXT,
        error TEXT, limited INTEGER NOT NULL DEFAULT 0, actor_id TEXT NOT NULL REFERENCES users(id)
    ) STRICT""",
    "CREATE UNIQUE INDEX predictive_one_worker ON predictive_runs(state) WHERE state='running'",
    """CREATE UNIQUE INDEX predictive_inputs
       ON predictive_runs(source_id,source_revision,settings,algorithm) WHERE state='ready'""",
    """CREATE TABLE predictive_active (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        run_id TEXT NOT NULL REFERENCES predictive_runs(id)
    ) STRICT""",
    """CREATE TABLE predictive_series (
        run_id TEXT NOT NULL REFERENCES predictive_runs(id),
        store_id TEXT NOT NULL REFERENCES stores(id), product_id TEXT NOT NULL REFERENCES products(id),
        artifact TEXT NOT NULL, PRIMARY KEY(run_id,store_id,product_id)
    ) STRICT""",
    """CREATE TABLE reorder_advice (
        id TEXT PRIMARY KEY, run_id TEXT NOT NULL, store_id TEXT NOT NULL, product_id TEXT NOT NULL,
        advice TEXT NOT NULL, UNIQUE(run_id,store_id,product_id),
        FOREIGN KEY(run_id,store_id,product_id) REFERENCES predictive_series(run_id,store_id,product_id)
    ) STRICT""",
    """CREATE TABLE predictive_demo_stores (
        store_id TEXT PRIMARY KEY REFERENCES stores(id)
    ) STRICT""",
)
