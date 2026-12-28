import os
import sqlite3
from contextlib import closing
from uuid import uuid4

from .synthetic_workspace import safe_path
from .owner_setup import FILENAME


class Runtime:
    def __init__(self, mode, storage):
        self.mode = mode
        self.storage = storage
        self.directory = os.path.normcase(str(storage.directory.resolve()))

    def validate(self):
        directory = self.storage.directory
        operational = self.storage.operational
        if self.mode != "standalone":
            if ("synthetic-workspaces" in (part.lower() for part in directory.parts)
                    or (directory / "synthetic-workspaces").exists()):
                raise ValueError("Synthetic and network workspaces require separate data directories")
            for name in ("operations.sqlite3", "operations.sqlite3-wal", "operations.sqlite3-shm",
                         "analytics.duckdb", "analytics.duckdb.wal"):
                safe_path(directory / name)
        if not operational.exists():
            if self.mode != "standalone":
                allowed = {"workspace.lock", "desktop-profile", "profile", "backend.log", "backend.log.1", FILENAME}
                if any(file.name not in allowed for file in directory.iterdir()):
                    raise ValueError("Select an empty dedicated directory for the network runtime")
            return
        with closing(sqlite3.connect(operational.as_uri() + "?mode=ro", uri=True)) as db:
            exists = db.execute("SELECT 1 FROM sqlite_schema WHERE name='network_runtime' AND type='table'").fetchone()
            bound = db.execute("SELECT mode,directory FROM network_runtime").fetchone() if exists else None
        if self.mode == "standalone" and bound is None:
            return
        if bound != (self.mode, self.directory):
            raise ValueError("The database belongs to a different runtime or directory")

    def initialize(self, db):
        if self.mode == "standalone":
            return
        if db.execute("SELECT 1 FROM network_runtime").fetchone():
            return
        organization = uuid4().hex if self.mode == "master" else None
        name = os.environ.get("RETAILOS_ORGANIZATION_NAME", "RetailOS Organization").strip() if organization else None
        if name is not None and (not 1 <= len(name) <= 100 or not name.isprintable()):
            raise ValueError("Choose a printable organization name of 1–100 characters")
        db.execute("INSERT INTO network_runtime VALUES (1,?,?,?,?,?)",
                   (self.mode, uuid4().hex, self.directory, organization, name))
