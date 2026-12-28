NETWORK_MIGRATION = (
    """CREATE TABLE network_runtime (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        mode TEXT NOT NULL CHECK(mode IN ('master','store')),
        id TEXT NOT NULL UNIQUE, directory TEXT NOT NULL,
        organization_id TEXT, organization_name TEXT
    ) STRICT""",
    """CREATE TABLE network_enrollments (
        id TEXT PRIMARY KEY NOT NULL, store_id TEXT NOT NULL REFERENCES stores(id),
        digest TEXT NOT NULL UNIQUE, issued_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
        redeemed_at INTEGER, cancelled_at INTEGER
    ) STRICT""",
    """CREATE TABLE network_devices (
        id TEXT PRIMARY KEY NOT NULL, store_id TEXT NOT NULL UNIQUE REFERENCES stores(id),
        runtime_id TEXT NOT NULL UNIQUE, digest TEXT NOT NULL UNIQUE,
        enrolled_at INTEGER NOT NULL, last_contact INTEGER NOT NULL, revoked_at INTEGER
    ) STRICT""",
    """CREATE TABLE network_assignment (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1),
        organization_id TEXT NOT NULL, organization_name TEXT NOT NULL, master_id TEXT NOT NULL,
        store_id TEXT NOT NULL REFERENCES stores(id), device_id TEXT NOT NULL UNIQUE
    ) STRICT""",
)
