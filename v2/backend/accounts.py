import secrets
import sqlite3
from threading import Lock
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .auth import (COOKIE, AttemptLimit, add_user, audit, clear_cookie, digest, drop_sessions,
                   enrolled, hash_password, issue_session, matches, principal, session_cookie)
from .owner_setup import FILENAME, read_verifier


Username = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.-]{3,64}$")]
NewPassword = Annotated[str, StringConstraints(min_length=12, max_length=128)]
Password = Annotated[str, StringConstraints(min_length=1, max_length=128)]
Role = Literal["owner", "manager", "staff", "analyst"]
StoreId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Credentials(Input):
    username: Username
    password: Password


class NewAccount(Input):
    username: Username
    password: NewPassword


class OwnerSetup(NewAccount):
    setup_secret: Password | None = None
    enrollment_code: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")] | None = None
    trust_confirmed: bool = False


class Access(Input):
    role: Role
    store_ids: list[StoreId] = Field(max_length=200)


class NewUser(NewAccount, Access):
    pass


class UserUpdate(Access):
    enabled: bool


class PasswordChange(Input):
    current_password: Password
    new_password: NewPassword


class RecoveryIssue(Input):
    current_password: Password


class RecoveryReset(Input):
    credential: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]
    password: NewPassword


class NewStore(Input):
    code: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,32}$")]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    city: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    region: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    active: bool = True


def set_access(db, user_id, data):
    stores = sorted(set(data.store_ids))
    for store in stores:
        if db.execute("SELECT 1 FROM stores WHERE id = ?", (store,)).fetchone() is None:
            raise HTTPException(422, "Choose existing stores")
    db.execute("DELETE FROM user_roles WHERE user_id = ?", (user_id,))
    db.execute("INSERT INTO user_roles VALUES (?, ?)", (user_id, data.role))
    db.execute("DELETE FROM user_stores WHERE user_id = ?", (user_id,))
    db.executemany("INSERT INTO user_stores VALUES (?, ?)", ((user_id, store) for store in stores))


def accounts_router(storage, workspace_mode="live", workspace_dates=None, runtime_mode="standalone", store_client=None):
    router = APIRouter(prefix="/api")
    limit = AttemptLimit()
    recovery_limit = AttemptLimit(maximum=5)
    setup_limit = AttemptLimit(maximum=5, seconds=300)
    setup_lock = Lock()
    dummy_hash = hash_password(secrets.token_urlsafe(32))

    def assigned_store(db):
        row = db.execute("SELECT store_id FROM network_assignment").fetchone()
        return row[0] if row else None

    def set_local_access(db, user_id, data):
        if runtime_mode == "store":
            assigned = assigned_store(db)
            expected = set() if data.role == "owner" else {assigned}
            if assigned is None or set(data.store_ids) != expected:
                raise HTTPException(403, "Local users must be scoped to the enrolled Store")
        set_access(db, user_id, data)

    @router.get("/auth/state")
    def state(request: Request):
        with storage.read() as db:
            try:
                user = principal(db, request)
            except HTTPException as exc:
                if exc.status_code != 401:
                    raise
                user = None
            enrollment_required = not enrolled(db)
            return {"enrollment_required": enrollment_required, "user": user, "workspace": workspace_mode,
                    "workspace_dates": workspace_dates if user else None, "runtime": runtime_mode,
                    "store_setup": {"address": store_client.master.address, "fingerprint": store_client.master.fingerprint}
                    if store_client and enrollment_required else None,
                    "store_ready": bool(user and runtime_mode == "store" and assigned_store(db) and
                                        db.execute("SELECT catalog_revision FROM sync_state").fetchone()[0])}

    @router.post("/auth/enroll", status_code=201)
    def enroll(data: OwnerSetup, response: Response):
        if not setup_lock.acquire(blocking=False):
            raise HTTPException(409, "Another owner setup attempt is in progress")
        try:
            with storage.read() as db:
                if enrolled(db):
                    raise HTTPException(409, "Owner enrollment is already complete")
                if db.execute("SELECT 1 FROM users WHERE username = ?", (data.username,)).fetchone():
                    raise HTTPException(409, "This username is already in use")
            setup_limit.reserve()
            if store_client:
                if data.setup_secret is not None:
                    raise HTTPException(422, "Store setup uses a Master enrollment code")
                if not data.enrollment_code or not data.trust_confirmed:
                    raise HTTPException(403, "Verify the Master trust settings and enter its Store enrollment code")
                assignment = store_client.status()["assignment"]
                # A retry after a local failure authenticates the already enrolled device to the same Master.
                store_client.contact(None, None if assignment else data.enrollment_code)
            else:
                verifier = read_verifier(storage.directory, runtime_mode) if workspace_mode == "live" else None
                if verifier is None or not data.setup_secret or not matches(verifier, data.setup_secret):
                    raise HTTPException(403, "Owner setup code was rejected. Check local provisioning.")
                if data.enrollment_code or data.trust_confirmed:
                    raise HTTPException(422, "Store enrollment is available only in the Store runtime")
            encoded = hash_password(data.password)
            with storage.transaction() as db:
                if enrolled(db):
                    raise HTTPException(409, "Owner enrollment is already complete")
                if db.execute("SELECT 1 FROM users WHERE username = ?", (data.username,)).fetchone():
                    raise HTTPException(409, "This username is already in use")
                user_id = add_user(db, data.username, encoded)
                db.execute("INSERT INTO user_roles VALUES (?, 'owner')", (user_id,))
                db.execute("INSERT INTO owner_enrollment(singleton) VALUES (1)")
                audit(db, "owner.enrolled", user_id, user_id)
                token = issue_session(db, user_id)
            if not store_client:
                try:
                    (storage.directory / FILENAME).unlink(missing_ok=True)
                except OSError:
                    pass  # The committed owner marker disables setup, even if local file cleanup fails.
        finally:
            setup_lock.release()
        session_cookie(response, token)
        return {"status": "signed_in"}

    @router.post("/auth/login")
    def login(data: Credentials, request: Request, response: Response):
        limit.reserve()
        with storage.read() as db:
            row = db.execute("SELECT id, password_hash FROM users WHERE username = ? AND enabled = 1",
                             (data.username,)).fetchone()
        valid = matches(row[1] if row else dummy_hash, data.password)
        with storage.transaction() as db:
            if row and valid and db.execute(
                "SELECT 1 FROM users WHERE id = ? AND password_hash = ? AND enabled = 1", row
            ).fetchone():
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (digest(request.cookies.get(COOKIE, "")),))
                token = issue_session(db, row[0])
                audit(db, "session.started", row[0], row[0])
            else:
                token = None
                audit(db, "login.failed")
        if token is None:
            raise HTTPException(401, "Invalid username or password")
        session_cookie(response, token)
        return {"status": "signed_in"}

    @router.post("/auth/logout")
    def logout(request: Request, response: Response):
        with storage.transaction() as db:
            row = db.execute("DELETE FROM sessions WHERE token_hash = ? RETURNING user_id",
                             (digest(request.cookies.get(COOKIE, "")),)).fetchone()
            if row:
                audit(db, "session.ended", row[0], row[0])
        clear_cookie(response)
        return {"status": "signed_out"}

    @router.post("/auth/password")
    def change_password(data: PasswordChange, request: Request, response: Response):
        with storage.read() as db:
            actor = principal(db, request)
            old = db.execute("SELECT password_hash FROM users WHERE id = ?", (actor.id,)).fetchone()[0]
        limit.reserve()
        if not matches(old, data.current_password):
            with storage.transaction() as db:
                audit(db, "password.rejected", actor.id, actor.id)
            raise HTTPException(403, "Current password is incorrect")
        new = hash_password(data.new_password)
        with storage.transaction() as db:
            principal(db, request)
            cursor = db.execute("UPDATE users SET password_hash = ? WHERE id = ? AND password_hash = ?",
                                (new, actor.id, old))
            if cursor.rowcount != 1:
                raise HTTPException(409, "Password already changed")
            drop_sessions(db, actor.id)
            audit(db, "password.changed", actor.id, actor.id)
        clear_cookie(response)
        return {"status": "signed_out"}

    @router.post("/auth/recovery/issue")
    def issue_recovery(data: RecoveryIssue, request: Request):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require("users.manage")
            current = db.execute("SELECT password_hash FROM users WHERE id = ?", (actor.id,)).fetchone()[0]
        limit.reserve()
        if not matches(current, data.current_password):
            raise HTTPException(403, "Current password is incorrect")
        credential = secrets.token_urlsafe(32)
        with storage.transaction() as db:
            principal(db, request).require("users.manage")
            if not db.execute("SELECT 1 FROM users WHERE id = ? AND password_hash = ?",
                              (actor.id, current)).fetchone():
                raise HTTPException(409, "Password already changed")
            db.execute("""INSERT INTO owner_recovery(user_id, token_hash) VALUES (?, ?)
                          ON CONFLICT(user_id) DO UPDATE SET token_hash = excluded.token_hash""",
                       (actor.id, digest(credential)))
            audit(db, "owner.recovery_issued", actor.id, actor.id)
        return {"credential": credential}

    @router.post("/auth/recovery/reset")
    def reset_owner(data: RecoveryReset, response: Response):
        recovery_limit.reserve()
        token_hash = digest(data.credential)
        query = """SELECT u.id FROM owner_recovery c JOIN users u ON u.id = c.user_id
                   JOIN user_roles r ON r.user_id = u.id
                   WHERE c.token_hash = ? AND u.enabled = 1 AND r.role_id = 'owner'"""
        with storage.read() as db:
            owner = db.execute(query, (token_hash,)).fetchone()
        if owner is None:
            raise HTTPException(403, "Recovery credential is invalid or has already been used")
        encoded = hash_password(data.password)
        with storage.transaction() as db:
            if not db.execute(query, (token_hash,)).fetchone():
                raise HTTPException(403, "Recovery credential is invalid or has already been used")
            db.execute("DELETE FROM owner_recovery WHERE user_id = ?", owner)
            db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (encoded, owner[0]))
            drop_sessions(db, owner[0])
            audit(db, "owner.recovered", owner[0], owner[0])
        clear_cookie(response)
        return {"status": "signed_out"}

    @router.get("/users")
    def users(request: Request):
        with storage.read() as db:
            principal(db, request).require("users.manage")
            return [
                {"id": uid, "username": username, "enabled": bool(enabled),
                 "roles": [row[0] for row in db.execute("SELECT role_id FROM user_roles WHERE user_id = ?", (uid,))],
                 "store_ids": [row[0] for row in db.execute("SELECT store_id FROM user_stores WHERE user_id = ?", (uid,))]}
                for uid, username, enabled in db.execute("SELECT id, username, enabled FROM users ORDER BY username")
            ]

    @router.post("/users", status_code=201)
    def create_user(data: NewUser, request: Request):
        with storage.read() as db:
            principal(db, request).require("users.manage")
        encoded = hash_password(data.password)
        with storage.transaction() as db:
            actor = principal(db, request)
            actor.require("users.manage")
            if db.execute("SELECT 1 FROM users WHERE username = ?", (data.username,)).fetchone():
                raise HTTPException(409, "This username is already in use")
            user_id = add_user(db, data.username, encoded)
            set_local_access(db, user_id, data)
            audit(db, "user.created", actor.id, user_id)
        return {"id": user_id}

    @router.put("/users/{user_id}")
    def update_user(user_id: str, data: UserUpdate, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            actor.require("users.manage")
            if not db.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone():
                raise HTTPException(404, "User not found")
            db.execute("UPDATE users SET enabled = ? WHERE id = ?", (data.enabled, user_id))
            set_local_access(db, user_id, data)
            if not db.execute("""SELECT 1 FROM users u JOIN user_roles r ON r.user_id = u.id
                                  WHERE u.enabled = 1 AND r.role_id = 'owner'""").fetchone():
                raise HTTPException(409, "Keep at least one active owner")
            drop_sessions(db, user_id)
            db.execute("DELETE FROM owner_recovery WHERE user_id = ?", (user_id,))
            audit(db, "user.access_changed", actor.id, user_id)
        if user_id == actor.id:
            return {"status": "signed_out"}
        return {"status": "updated"}

    @router.get("/stores")
    def stores(request: Request):
        with storage.read() as db:
            actor = principal(db, request)
            scope = actor.store_scope("analytics.read" if "analyst" in actor.roles else "retail.read")
            if runtime_mode == "store" and assigned_store(db) is None:
                return []
            if scope is None:
                rows = db.execute("SELECT id, code, name, city, region, active FROM stores ORDER BY code")
            else:
                rows = db.execute("""SELECT s.id, s.code, s.name, s.city, s.region, s.active FROM stores s
                                     JOIN user_stores us ON us.store_id = s.id
                                     WHERE us.user_id = ? ORDER BY s.code""", (actor.id,))
            return [store_data(row) for row in rows]

    @router.get("/stores/{store_id}")
    def store(store_id: StoreId, request: Request):
        with storage.read() as db:
            actor = principal(db, request)
            actor.require("analytics.read" if "analyst" in actor.roles else "retail.read", store_id)
            if runtime_mode == "store" and store_id != assigned_store(db):
                raise HTTPException(403, "This runtime only serves its enrolled Store")
            row = db.execute("SELECT id, code, name, city, region, active FROM stores WHERE id = ?", (store_id,)).fetchone()
            if row is None:
                raise HTTPException(404, "Store not found")
            return store_data(row)

    @router.post("/stores", status_code=201)
    def create_store(data: NewStore, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            actor.require("stores.manage")
            if runtime_mode == "store":
                raise HTTPException(403, "Store registration is managed by the Master")
            store_id = uuid4().hex
            try:
                db.execute("INSERT INTO stores(id, code, name, city, region, active) VALUES (?, ?, ?, ?, ?, ?)",
                           (store_id, data.code, data.name, data.city, data.region, data.active))
            except sqlite3.IntegrityError:
                raise HTTPException(409, "This store code is already in use") from None
            audit(db, "store.created", actor.id, store_id)
        return {"id": store_id}

    @router.put("/stores/{store_id}")
    def update_store(store_id: StoreId, data: NewStore, request: Request):
        with storage.transaction() as db:
            actor = principal(db, request)
            actor.require("stores.manage")
            if runtime_mode == "store":
                raise HTTPException(403, "Store configuration is managed by the Master")
            try:
                changed = db.execute("UPDATE stores SET code=?, name=?, city=?, region=?, active=? WHERE id=?",
                                     (data.code, data.name, data.city, data.region, data.active, store_id)).rowcount
            except sqlite3.IntegrityError:
                raise HTTPException(409, "This store code is already in use") from None
            if not changed:
                raise HTTPException(404, "Store not found")
            audit(db, "store.updated", actor.id, store_id)
        return {"id": store_id}

    return router


def store_data(row):
    sid, code, name, city, region, active = row
    return dict(id=sid, code=code, name=name, city=city, region=region, active=bool(active))
