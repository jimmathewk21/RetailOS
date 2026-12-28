import sqlite3
import threading
from contextlib import closing, contextmanager
from pathlib import Path

import duckdb

from .identity_schema import IDENTITY_MIGRATION
from .data_schema import DATA_MIGRATION
from .retail_schema import RETAIL_MIGRATION
from .predictive_schema import PREDICTIVE_MIGRATION
from .decision_schema import DECISION_MIGRATION
from .network_schema import NETWORK_MIGRATION
from .sync_schema import SYNC_MIGRATION
from .intelligence_schema import INTELLIGENCE_MIGRATION
from .notification_schema import NOTIFICATION_MIGRATION


# Each entry is an immutable, ordered migration, applied in one transaction.
MIGRATIONS = (
    (
        """CREATE TABLE users (
            id TEXT PRIMARY KEY NOT NULL,
            username TEXT UNIQUE NOT NULL COLLATE NOCASE CHECK (length(trim(username)) > 0),
            password_hash TEXT NOT NULL CHECK (length(password_hash) > 0),
            enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
        "CREATE TABLE roles (id TEXT PRIMARY KEY NOT NULL)",
        "CREATE TABLE permissions (id TEXT PRIMARY KEY NOT NULL)",
        """CREATE TABLE user_roles (
            user_id TEXT NOT NULL REFERENCES users(id),
            role_id TEXT NOT NULL REFERENCES roles(id),
            PRIMARY KEY (user_id, role_id)
        )""",
        """CREATE TABLE role_permissions (
            role_id TEXT NOT NULL REFERENCES roles(id),
            permission_id TEXT NOT NULL REFERENCES permissions(id),
            PRIMARY KEY (role_id, permission_id)
        )""",
        """CREATE TABLE audit_events (
            id TEXT PRIMARY KEY NOT NULL,
            actor_id TEXT REFERENCES users(id),
            action TEXT NOT NULL,
            entity_id TEXT,
            recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""",
    ),
    IDENTITY_MIGRATION,
    RETAIL_MIGRATION,
    DATA_MIGRATION,
    (
        "ALTER TABLE inventory_movements ADD COLUMN unit_cost_minor INTEGER CHECK(unit_cost_minor >= 0)",
        "UPDATE analytical_source SET revision=revision+1 WHERE singleton=1",
        """CREATE TABLE analytics_demo_installation (
               singleton INTEGER PRIMARY KEY CHECK(singleton=1),
               start_date TEXT NOT NULL, end_date TEXT NOT NULL
           ) STRICT""",
    ),
    PREDICTIVE_MIGRATION,
    DECISION_MIGRATION,
    (
        """CREATE TABLE owner_recovery (
               user_id TEXT PRIMARY KEY NOT NULL REFERENCES users(id),
               token_hash TEXT NOT NULL UNIQUE CHECK(length(token_hash)=64)
           ) STRICT""",
        """CREATE TABLE workspace_restore (
               singleton INTEGER PRIMARY KEY CHECK(singleton=1),
               restore_id TEXT NOT NULL
           ) STRICT""",
    ),
    (
        """CREATE TABLE order_payments (
               order_id TEXT PRIMARY KEY NOT NULL REFERENCES orders(id),
               method TEXT NOT NULL CHECK(method IN ('cash','upi','card')),
               amount_minor INTEGER NOT NULL CHECK(amount_minor>=0),
               tendered_minor INTEGER,
               change_minor INTEGER,
               reference TEXT,
               store_name TEXT NOT NULL,
               store_code TEXT NOT NULL,
               cashier_name TEXT NOT NULL,
               checkout_payload TEXT NOT NULL,
               CHECK((method='cash' AND tendered_minor IS NOT NULL AND change_minor IS NOT NULL
                      AND tendered_minor>=amount_minor AND change_minor=tendered_minor-amount_minor AND reference IS NULL)
                  OR (method IN ('upi','card') AND tendered_minor IS NULL AND change_minor IS NULL))
           ) STRICT""",
        "CREATE INDEX order_history_by_payment ON order_payments(method,order_id)",
    ),
    NETWORK_MIGRATION,
    SYNC_MIGRATION,
    INTELLIGENCE_MIGRATION,
    NOTIFICATION_MIGRATION,
)


def migrate(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > len(MIGRATIONS):
        raise RuntimeError("Operational schema requires a newer RetailOS version")
    for index, migration in enumerate(MIGRATIONS[version:], start=version + 1):
        for statement in migration:
            db.execute(statement)
        db.execute(f"PRAGMA user_version = {index}")


class Storage:
    def __init__(self, directory: Path):
        self.directory = directory
        self.operational = directory / "operations.sqlite3"
        self.analytics_path = directory / "analytics.duckdb"
        self._warehouse = None
        self._lock = threading.Lock()

    def _connect(self, *, create=False):
        mode = "rwc" if create else "rw"
        db = sqlite3.connect(f"{self.operational.as_uri()}?mode={mode}", uri=True,
                             isolation_level=None, timeout=5)
        db.execute("PRAGMA foreign_keys = ON")
        return db

    @contextmanager
    def transaction(self):
        with closing(self._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    @contextmanager
    def read(self):
        with closing(self._connect()) as db:
            db.execute("PRAGMA query_only = ON")
            db.execute("BEGIN")
            yield db

    def open(self, initialize=None):
        self.directory.mkdir(parents=True, exist_ok=True)
        # The persistent writer handle also excludes a second backend process.
        with self._lock:
            self._warehouse = duckdb.connect(str(self.analytics_path), config={"threads": "2"})
        try:
            with closing(self._connect(create=True)) as db:
                db.execute("PRAGMA journal_mode = WAL")
            with self.transaction() as db:
                migrate(db)
                if initialize:
                    initialize(db)
            self.check()
        except BaseException:
            self.close()
            raise

    def check(self):
        with closing(self._connect()) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version != len(MIGRATIONS):
                raise RuntimeError("Unexpected operational schema version")
            db.execute("SELECT id FROM users LIMIT 0")
        with self._lock:
            if self._warehouse is None:
                raise RuntimeError("Analytical store is closed")
            self._warehouse.execute("SELECT 1").fetchone()
        return version

    @contextmanager
    def publication(self):
        """Publish an analytical update atomically through the single writer."""
        with self._lock:
            warehouse = self._warehouse
            if warehouse is None:
                raise RuntimeError("Analytical store is closed")
            warehouse.begin()
            try:
                yield warehouse
                warehouse.commit()
            except BaseException:
                warehouse.rollback()
                raise

    @contextmanager
    def analytical_read(self):
        with self._lock:
            if self._warehouse is None:
                raise RuntimeError("Analytical store is closed")
            yield self._warehouse

    def close(self):
        with self._lock:
            if self._warehouse is not None:
                self._warehouse.close()
                self._warehouse = None
