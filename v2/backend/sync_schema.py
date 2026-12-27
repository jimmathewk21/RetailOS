SYNC_MIGRATION = (
    """CREATE TABLE sync_catalogs (
        store_id TEXT NOT NULL REFERENCES stores(id), revision INTEGER NOT NULL CHECK(revision>0),
        catalog TEXT NOT NULL, PRIMARY KEY(store_id,revision)
    ) STRICT""",
    """CREATE TABLE sync_state (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        catalog_revision INTEGER NOT NULL DEFAULT 0, last_contact INTEGER, last_success INTEGER,
        error TEXT, failures INTEGER NOT NULL DEFAULT 0, retry_at INTEGER NOT NULL DEFAULT 0
    ) STRICT""",
    "INSERT INTO sync_state(singleton) VALUES (1)",
    """CREATE TABLE sync_outbox (
        sequence INTEGER PRIMARY KEY CHECK(sequence>0), event_id TEXT NOT NULL UNIQUE,
        envelope TEXT NOT NULL, acknowledged_at INTEGER
    ) STRICT""",
    "CREATE INDEX sync_pending ON sync_outbox(sequence) WHERE acknowledged_at IS NULL",
    """CREATE TABLE sync_inbox (
        device_id TEXT NOT NULL REFERENCES network_devices(id), sequence INTEGER NOT NULL CHECK(sequence>0),
        event_id TEXT NOT NULL UNIQUE, envelope TEXT NOT NULL, accepted_at INTEGER NOT NULL,
        PRIMARY KEY(device_id,sequence)
    ) STRICT""",
    """CREATE TABLE sync_device_progress (
        device_id TEXT PRIMARY KEY NOT NULL REFERENCES network_devices(id),
        catalog_revision INTEGER NOT NULL DEFAULT 0, pending INTEGER, last_contact INTEGER,
        last_sync INTEGER, blocked_event TEXT, error TEXT
    ) STRICT""",
)
