import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import struct
import tempfile
import threading
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from .auth import audit, principal
from .storage import MIGRATIONS, migrate
from .synthetic_workspace import SYNTHETIC_SOURCE


DATABASE = "operations.sqlite3"
MANIFEST = "manifest.json"
MAX_DATABASE = 128 * 1024 * 1024
MAX_ARCHIVE = MAX_DATABASE + 8192
FORMAT = 1
LEGACY_VERSIONS = (8, 9, 10, 11, 12)
log = logging.getLogger("retailos")


def open_snapshot(path):
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)
    db.execute("PRAGMA trusted_schema = OFF")
    return db


def schema(db):
    return db.execute("""SELECT type, name, tbl_name, sql FROM sqlite_schema
                         WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name""").fetchall()


def check_snapshot(db, expected, *, allow_legacy=False):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if allow_legacy and version in LEGACY_VERSIONS:
        with closing(sqlite3.connect(":memory:")) as reference:
            for migration in MIGRATIONS[:version]:
                for statement in migration:
                    reference.execute(statement)
            expected = schema(reference)
    elif version != len(MIGRATIONS):
        raise ValueError("Backup schema does not match this release")
    if schema(db) != expected:
        raise ValueError("Backup schema does not match this release")
    if (db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",)
            or db.execute("PRAGMA foreign_key_check").fetchone()):
        raise ValueError("Backup database failed integrity checks")
    if db.execute("SELECT id FROM analytical_source").fetchone()[0].startswith(SYNTHETIC_SOURCE):
        raise ValueError("Synthetic datasets cannot be restored as live backups")
    if version >= 10 and db.execute("SELECT 1 FROM network_runtime").fetchone():
        raise ValueError("Network runtimes cannot be restored as standalone backups")
    if not db.execute("""SELECT 1 FROM users u JOIN user_roles r ON r.user_id=u.id
                          WHERE u.enabled=1 AND r.role_id='owner'
                          AND EXISTS (SELECT 1 FROM owner_enrollment)""").fetchone():
        raise ValueError("Backup has no enrolled, active owner")
    if version >= 9 and db.execute("""SELECT 1 FROM order_payments p JOIN orders o ON o.id=p.order_id
                                     WHERE p.amount_minor<>o.total_minor LIMIT 1""").fetchone():
        raise ValueError("Backup contains inconsistent POS payment totals")
    return version


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def create_archive(db, directory):
    snapshot = directory / DATABASE
    with closing(sqlite3.connect(snapshot)) as copy:
        db.backup(copy)
        copy.execute("PRAGMA journal_mode = DELETE")
        with copy:
            copy.execute("DELETE FROM sessions")
            copy.execute("DELETE FROM owner_recovery")
    if snapshot.stat().st_size > MAX_DATABASE:
        raise ValueError("Workspace exceeds this release's backup size limit")
    with closing(open_snapshot(snapshot)) as copy:
        check_snapshot(copy, schema(db))
    archive = directory / "retailos-backup.zip"
    manifest = {
        "format": FORMAT,
        "schema": len(MIGRATIONS),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "bytes": snapshot.stat().st_size,
        "sha256": file_digest(snapshot),
    }
    with zipfile.ZipFile(archive, "x") as output:
        output.writestr(MANIFEST, json.dumps(manifest))
        output.write(snapshot, DATABASE)
    with archive.open("rb+") as output:
        os.fsync(output.fileno())
    return archive


def extract_archive(archive, snapshot):
    # The writer uses a two-entry ZIP with no comment or Zip64 directory.
    # Bound the directory before ZipFile allocates or parses it.
    with archive.open("rb") as stream:
        stream.seek(-22, os.SEEK_END)
        end = stream.tell()
        magic, disk, start_disk, local, total, size, offset, comment = struct.unpack(
            "<4s4H2IH", stream.read(22))
        if ((magic, disk, start_disk, local, total, comment) != (b"PK\x05\x06", 0, 0, 2, 2, 0)
                or size > 1024 or size + offset != end):
            raise ValueError("Invalid RetailOS backup directory")
    with zipfile.ZipFile(archive) as source:
        entries = source.infolist()
        if (len(entries) != 2 or {entry.filename for entry in entries} != {DATABASE, MANIFEST}
                or any(entry.compress_type != zipfile.ZIP_STORED for entry in entries)):
            raise ValueError("Backup must contain exactly two uncompressed RetailOS files")
        if source.getinfo(MANIFEST).file_size > 4096:
            raise ValueError("Backup manifest exceeds its size limit")
        manifest = json.loads(source.read(MANIFEST))
        size = source.getinfo(DATABASE).file_size
        if (not isinstance(manifest, dict) or manifest.get("format") != FORMAT
                or manifest.get("schema") not in (*LEGACY_VERSIONS, len(MIGRATIONS))
                or manifest.get("bytes") != size or not 0 < size <= MAX_DATABASE):
            raise ValueError("Backup format, schema or size is unsupported")
        with source.open(DATABASE) as payload, snapshot.open("xb") as destination:
            shutil.copyfileobj(payload, destination, length=1024 * 1024)
        if file_digest(snapshot) != manifest.get("sha256"):
            raise ValueError("Backup checksum does not match")
        return manifest["schema"]


def upgrade_snapshot(snapshot):
    with closing(sqlite3.connect(snapshot)) as candidate, candidate:
        candidate.execute("PRAGMA journal_mode = DELETE")
        candidate.execute("BEGIN IMMEDIATE")
        migrate(candidate)


def stage_archive(archive, snapshot, expected):
    archived_version = extract_archive(archive, snapshot)
    with closing(open_snapshot(snapshot)) as candidate:
        if check_snapshot(candidate, expected, allow_legacy=True) != archived_version:
            raise ValueError("Backup manifest and database versions differ")
    if archived_version != len(MIGRATIONS):
        upgrade_snapshot(snapshot)
    with closing(sqlite3.connect(snapshot)) as candidate, candidate:
        candidate.execute("PRAGMA journal_mode = DELETE")
        candidate.execute("DELETE FROM sessions")
        candidate.execute("DELETE FROM owner_recovery")
        candidate.execute("UPDATE decision_policy SET enabled=0, enabled_by=NULL")
        candidate.execute("UPDATE analytical_source SET id=?", (uuid4().hex,))
        candidate.execute("DELETE FROM workspace_restore")
        candidate.execute("INSERT INTO workspace_restore VALUES (1, ?)", (uuid4().hex,))
        audit(candidate, "workspace.restored")
    with snapshot.open("rb+") as staged:
        os.fsync(staged.fileno())


class Recovery:
    def __init__(self, storage):
        self.storage = storage
        self.pending = storage.directory / "pending-restore.sqlite3"
        self.guard = threading.Lock()
        self.failed = False

    def apply(self, warehouse):
        if not self.pending.is_file():
            return
        applied = False
        try:
            with closing(open_snapshot(self.pending)) as candidate:
                with self.storage.read() as live:
                    expected = schema(live)
                    version = check_snapshot(candidate, expected, allow_legacy=True)
                    marker = candidate.execute("SELECT restore_id FROM workspace_restore").fetchone()
                    if marker is None or not re.fullmatch(r"[0-9a-f]{32}", marker[0]):
                        raise ValueError("Restore marker is invalid")
                    safety_path = self.storage.directory / f"pre-restore-{marker[0]}.zip"
                    applied = live.execute("SELECT restore_id FROM workspace_restore").fetchone() == marker
                    if not applied:
                        with tempfile.TemporaryDirectory(dir=self.storage.directory) as scratch:
                            safety = create_archive(live, Path(scratch))
                            os.replace(safety, safety_path)
            if not applied:
                if version != len(MIGRATIONS):
                    upgrade_snapshot(self.pending)
                with closing(open_snapshot(self.pending)) as candidate:
                    if version != len(MIGRATIONS):
                        check_snapshot(candidate, expected)
                    with closing(sqlite3.connect(self.storage.operational, timeout=5)) as live:
                        candidate.backup(live)
                    applied = True
        except (OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
            log.warning("workspace.restore_failed kind=%s", type(exc).__name__)
            if not applied:
                os.replace(self.pending, self.storage.directory / f"failed-restore-{uuid4().hex}.sqlite3")
                self.failed = True
                return
            raise
        try:
            from .notifications import invalidate_after_restore

            with self.storage.transaction() as db:
                invalidate_after_restore(db)
            warehouse.publish()
        except Exception:
            # Publication is transactional. If the restored data cannot be published,
            # return the operational database to its pre-restore snapshot.
            with tempfile.TemporaryDirectory(dir=self.storage.directory) as scratch:
                previous = Path(scratch) / DATABASE
                extract_archive(safety_path, previous)
                with closing(open_snapshot(previous)) as old, closing(
                    sqlite3.connect(self.storage.operational, timeout=5)
                ) as live:
                    check_snapshot(old, schema(live))
                    old.backup(live)
            os.replace(self.pending, self.storage.directory / f"failed-restore-{marker[0]}.sqlite3")
            self.failed = True
            log.warning("workspace.restore_reverted")
            return
        self.pending.unlink()
        log.info("workspace.restore_completed")

    def router(self):
        router = APIRouter(prefix="/api/workspace")

        @router.get("/backup")
        def backup(request: Request):
            scratch = tempfile.TemporaryDirectory(dir=self.storage.directory)
            try:
                with self.storage.read() as db:
                    principal(db, request).require("users.manage")
                    archive = create_archive(db, Path(scratch.name))
            except ValueError as exc:
                scratch.cleanup()
                raise HTTPException(409, str(exc)) from exc
            except BaseException:
                scratch.cleanup()
                raise
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            return FileResponse(archive, filename=f"RetailOS-backup-{stamp}.zip",
                                media_type="application/zip", background=BackgroundTask(scratch.cleanup))

        @router.get("/restore")
        def status(request: Request):
            with self.storage.read() as db:
                principal(db, request).require("users.manage")
            return {"pending": self.pending.is_file(), "failed": self.failed}

        @router.post("/restore", status_code=202)
        async def restore(request: Request):
            with self.storage.read() as db:
                principal(db, request).require("users.manage")
                expected = schema(db)
            if request.headers.get("x-retailos-restore") != "RESTORE":
                raise HTTPException(422, "Confirm restoration by entering RESTORE")
            if request.headers.get("content-type") != "application/zip":
                raise HTTPException(415, "Select a RetailOS ZIP backup")
            if not self.guard.acquire(blocking=False):
                raise HTTPException(409, "Another restore is being validated")
            try:
                if self.pending.is_file():
                    raise HTTPException(409, "A restore is already scheduled")
                with tempfile.TemporaryDirectory(dir=self.storage.directory) as scratch:
                    archive = Path(scratch) / "incoming.zip"
                    snapshot = Path(scratch) / DATABASE
                    size = 0
                    with archive.open("xb") as target:
                        async for chunk in request.stream():
                            size += len(chunk)
                            if size > MAX_ARCHIVE:
                                raise HTTPException(413, "Backup exceeds the 128 MiB database limit")
                            target.write(chunk)
                    try:
                        await run_in_threadpool(stage_archive, archive, snapshot, expected)
                    except (ValueError, RuntimeError, OSError, sqlite3.Error, zipfile.BadZipFile) as exc:
                        raise HTTPException(422, "Backup format, checksum or database integrity is invalid") from exc
                    with self.storage.transaction() as db:
                        actor = principal(db, request)
                        actor.require("users.manage")
                        audit(db, "workspace.restore_scheduled", actor.id)
                        os.replace(snapshot, self.pending)
                return {"pending": True}
            finally:
                self.guard.release()

        @router.delete("/restore", status_code=204)
        def cancel(request: Request):
            with self.guard, self.storage.transaction() as db:
                actor = principal(db, request)
                actor.require("users.manage")
                if self.pending.is_file():
                    self.pending.unlink()
                    audit(db, "workspace.restore_cancelled", actor.id)
            return Response(status_code=204)

        return router
