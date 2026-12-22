ROLE_PERMISSIONS = {
    "owner": ("users.manage", "stores.manage", "retail.read", "retail.write",
              "inventory.read", "inventory.write", "ingestion.run", "analytics.read", "ai.read"),
    "manager": ("retail.read", "retail.write", "inventory.read", "inventory.write",
                "analytics.read", "ai.read"),
    "staff": ("retail.read", "retail.write", "inventory.read"),
    "analyst": ("analytics.read", "ai.read"),
}

IDENTITY_MIGRATION = (
    """CREATE TABLE stores (
        id TEXT PRIMARY KEY NOT NULL,
        code TEXT UNIQUE NOT NULL COLLATE NOCASE CHECK (length(trim(code)) > 0),
        name TEXT NOT NULL CHECK (length(trim(name)) > 0)
    )""",
    """CREATE TABLE user_stores (
        user_id TEXT NOT NULL REFERENCES users(id),
        store_id TEXT NOT NULL REFERENCES stores(id),
        PRIMARY KEY (user_id, store_id)
    )""",
    """CREATE TABLE sessions (
        token_hash TEXT PRIMARY KEY NOT NULL,
        user_id TEXT NOT NULL REFERENCES users(id),
        expires_at INTEGER NOT NULL CHECK (expires_at > 0)
    )""",
    "CREATE INDEX sessions_by_user ON sessions(user_id)",
    "CREATE INDEX sessions_by_expiry ON sessions(expires_at)",
    "CREATE INDEX user_roles_by_role ON user_roles(role_id, user_id)",
    """CREATE TABLE owner_enrollment (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        enrolled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""",
    """INSERT INTO owner_enrollment(singleton)
       SELECT 1 WHERE EXISTS (SELECT 1 FROM user_roles WHERE role_id = 'owner')""",
    *(f"INSERT OR IGNORE INTO roles VALUES ('{role}')" for role in ROLE_PERMISSIONS),
    *(f"INSERT OR IGNORE INTO permissions VALUES ('{name}')"
      for name in sorted({item for grants in ROLE_PERMISSIONS.values() for item in grants})),
    *(f"INSERT OR IGNORE INTO role_permissions VALUES ('{role}', '{name}')"
      for role, grants in ROLE_PERMISSIONS.items() for name in grants),
)
