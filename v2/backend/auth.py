import hashlib
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException


COOKIE = "retailos_session"
SESSION_SECONDS = 8 * 60 * 60
PASSWORDS = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
HASH_SLOTS = threading.BoundedSemaphore(2)


def hash_password(password):
    with HASH_SLOTS:
        return PASSWORDS.hash(password)


def matches(encoded, password):
    with HASH_SLOTS:
        try:
            return PASSWORDS.verify(encoded, password)
        except (InvalidHashError, VerificationError):
            return False


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def audit(db, action, actor=None, entity=None):
    db.execute("INSERT INTO audit_events(id, actor_id, action, entity_id) VALUES (?, ?, ?, ?)",
               (uuid4().hex, actor, action, entity))


def enrolled(db):
    return db.execute("SELECT 1 FROM owner_enrollment").fetchone() is not None


def add_user(db, username, encoded):
    user_id = uuid4().hex
    db.execute("INSERT INTO users(id, username, password_hash) VALUES (?, ?, ?)",
               (user_id, username, encoded))
    return user_id


def drop_sessions(db, user_id):
    db.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def issue_session(db, user_id):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
    db.execute("INSERT INTO sessions VALUES (?, ?, ?)", (digest(token), user_id, now + SESSION_SECONDS))
    return token


def session_cookie(response, token):
    response.set_cookie(COOKIE, token, httponly=True, secure=True, samesite="strict", path="/api")


def clear_cookie(response):
    response.delete_cookie(COOKIE, httponly=True, secure=True, samesite="strict", path="/api")


@dataclass(frozen=True)
class Principal:
    id: str
    username: str
    roles: tuple[str, ...]
    permissions: tuple[str, ...]
    store_ids: tuple[str, ...]

    def require(self, permission, store_id=None):
        """All store-specific handlers must supply the target store, including writes."""
        if "owner" in self.roles:
            return
        if (permission in {"users.manage", "stores.manage"} or permission not in self.permissions
                or (store_id is not None and store_id not in self.store_ids)):
            raise HTTPException(403, "You do not have access to this operation")

    def store_scope(self, permission):
        """None means all stores for owners. An empty tuple permits no rows."""
        self.require(permission)
        return None if "owner" in self.roles else self.store_ids


def principal(db, request):
    token = request.cookies.get(COOKIE, "")
    user = db.execute("""SELECT u.id, u.username FROM sessions s JOIN users u ON u.id = s.user_id
                         WHERE s.token_hash = ? AND s.expires_at > ? AND u.enabled = 1""",
                      (digest(token), int(time.time()))).fetchone()
    if user is None:
        raise HTTPException(401, "Sign in to continue")
    user_id, username = user
    roles = db.execute("SELECT role_id FROM user_roles WHERE user_id = ? ORDER BY role_id", (user_id,))
    permissions = db.execute("""SELECT DISTINCT rp.permission_id FROM user_roles ur
                                JOIN role_permissions rp ON rp.role_id = ur.role_id
                                WHERE ur.user_id = ? ORDER BY rp.permission_id""", (user_id,))
    stores = db.execute("SELECT store_id FROM user_stores WHERE user_id = ? ORDER BY store_id", (user_id,))
    return Principal(user_id, username, tuple(row[0] for row in roles),
                     tuple(row[0] for row in permissions), tuple(row[0] for row in stores))


class AttemptLimit:
    """A single local sidecar shares one bounded login-attempt window."""
    def __init__(self, maximum=10, seconds=60):
        self.maximum = maximum
        self.seconds = seconds
        self.attempts = deque()
        self.lock = threading.Lock()

    def reserve(self):
        with self.lock:
            now = time.monotonic()
            while self.attempts and now - self.attempts[0] >= self.seconds:
                self.attempts.popleft()
            if len(self.attempts) >= self.maximum:
                wait = int(self.seconds - (now - self.attempts[0])) + 1
                raise HTTPException(429, "Too many attempts. Try again shortly.",
                                    headers={"Retry-After": str(wait)})
            self.attempts.append(now)
