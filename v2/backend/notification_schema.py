NOTIFICATION_MIGRATION = (
    """CREATE TABLE whatsapp_policy (
       id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0,
       provider TEXT NOT NULL DEFAULT 'simulate' CHECK(provider IN ('simulate','twilio')),
       stopped INTEGER NOT NULL DEFAULT 0, cooldown INTEGER NOT NULL DEFAULT 30,
       daily_limit INTEGER NOT NULL DEFAULT 5, authorized_by TEXT REFERENCES users(id)
    ) STRICT""",
    "INSERT INTO whatsapp_policy(id) VALUES (1)",
    """CREATE TABLE whatsapp_recipients (
       user_id TEXT PRIMARY KEY REFERENCES users(id), phone BLOB NOT NULL, suffix TEXT NOT NULL,
       revision TEXT NOT NULL, consent_at INTEGER, verified_at INTEGER, verified_by TEXT REFERENCES users(id),
       enabled INTEGER NOT NULL DEFAULT 0, stores TEXT NOT NULL DEFAULT '[]',
       categories TEXT NOT NULL DEFAULT '[]', min_severity INTEGER NOT NULL DEFAULT 2,
       preferences TEXT NOT NULL DEFAULT '[]', preferred_severity INTEGER NOT NULL DEFAULT 2
    ) STRICT""",
    """CREATE TABLE whatsapp_outbox (
       id TEXT PRIMARY KEY, event_key TEXT NOT NULL, source_id TEXT NOT NULL, organization_id TEXT NOT NULL,
       user_id TEXT NOT NULL REFERENCES users(id), store_id TEXT NOT NULL REFERENCES stores(id),
       category TEXT NOT NULL, severity INTEGER NOT NULL, recipient_revision TEXT NOT NULL,
       provider TEXT NOT NULL CHECK(provider IN ('simulate','twilio')),
       status TEXT NOT NULL CHECK(status IN ('queued','simulated','sending','provider_accepted','delivered',
       'failed','suppressed','cancelled','delivery_unknown')),
       created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
       next_retry INTEGER NOT NULL, last_attempt INTEGER, provider_sid TEXT, reason TEXT,
       UNIQUE(organization_id, event_key, user_id, provider)
    ) STRICT""",
    "CREATE INDEX whatsapp_pending ON whatsapp_outbox(next_retry,id) WHERE status='queued'",
    "CREATE INDEX whatsapp_user_attempt ON whatsapp_outbox(user_id,provider,last_attempt)",
    """CREATE TABLE whatsapp_history (
       id INTEGER PRIMARY KEY, notification_id TEXT NOT NULL REFERENCES whatsapp_outbox(id), at INTEGER NOT NULL,
       status TEXT NOT NULL, reason TEXT
    ) STRICT""",
    "CREATE INDEX whatsapp_history_lookup ON whatsapp_history(notification_id,id)",
    "INSERT INTO permissions VALUES ('notifications.read')",
    "INSERT INTO role_permissions VALUES ('manager','notifications.read')",
)
