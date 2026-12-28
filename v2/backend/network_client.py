import http.client
import json
import os
import secrets
import ssl
import threading
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import StringConstraints

from .accounts import Input, NewStore, StoreId
from .auth import audit
from .catalog import rows
from .device_vault import Vault
from .network_api import PREFIX, VERSION


Name = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class Identity(Input):
    protocol_version: Literal[1]
    bootstrap: Literal["pending"]
    organization_id: StoreId
    organization_name: Name
    master_id: StoreId
    store_id: StoreId
    store_name: Name
    store_code: Name
    city: str
    region: str
    device_id: StoreId
    runtime_id: StoreId


class RemoteError(Exception):
    def __init__(self, status):
        self.status = status


class MasterConnection:
    def __init__(self):
        self.address = os.environ.get("RETAILOS_MASTER_URL", "")
        trust = os.environ.get("RETAILOS_MASTER_CA", "")
        fingerprint = os.environ.get("RETAILOS_MASTER_CA_SHA256", "").lower()
        uri = urlsplit(self.address)
        if (uri.scheme != "https" or not uri.hostname or uri.username is not None or uri.password is not None
                or uri.path not in ("", "/") or uri.query or uri.fragment):
            raise ValueError("Configure an HTTPS Master origin without credentials or a path")
        self.port = uri.port if uri.port is not None else 443
        if self.port == 0:
            raise ValueError("Choose a valid Master port")
        self.host = uri.hostname
        bundle = Path(trust)
        if not bundle.is_absolute() or bundle.stat().st_size > 1_048_576:
            raise ValueError("Configure an absolute path to the verified Master CA bundle")
        pem = bundle.read_bytes()
        self.fingerprint = sha256(pem).hexdigest()
        if not secrets.compare_digest(fingerprint, self.fingerprint):
            raise ValueError("The Master CA bundle fingerprint does not match")
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.context.load_verify_locations(cadata=pem.decode("ascii"))

    def request(self, method, path, *, payload=None, token=None, max_response=8192):
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=4, context=self.context)
        headers = {"Accept": "application/json"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            conn.request(method, PREFIX + path, json.dumps(payload) if payload is not None else None, headers=headers)
            response = conn.getresponse()
            if response.status not in (200, 201):
                raise RemoteError(response.status)
            data = response.read(max_response + 1)
            if len(data) > max_response:
                raise ValueError("Invalid Master response")
            return json.loads(data)
        finally:
            conn.close()


class StoreClient:
    def __init__(self, storage):
        self.storage = storage
        self.master = MasterConnection()
        self.vault = Vault(storage.directory)
        self.lock = threading.Lock()

    def status(self):
        with self.storage.read() as db:
            assignment = rows(db.execute("""SELECT a.organization_id,a.organization_name,a.master_id,a.store_id,
                                                   a.device_id,s.name AS store_name,s.code AS store_code
                                            FROM network_assignment a JOIN stores s ON s.id=a.store_id"""))
        return {"address": self.master.address, "trust_sha256": self.master.fingerprint, "protocol_version": VERSION,
                "assignment": assignment[0] if assignment else None, "bootstrap": "pending"}

    def device_token(self):
        with self.storage.read() as db:
            runtime = db.execute("SELECT id FROM network_runtime").fetchone()[0]
        pending = self.vault.load()
        if not pending or pending.get("trust") != [self.master.address, self.master.fingerprint, runtime]:
            raise ValueError("The device vault does not match this runtime and Master")
        return pending["token"]

    def contact(self, actor, code=None):
        if not self.lock.acquire(blocking=False):
            raise HTTPException(409, "Another Store network request is in progress")
        try:
            return self._contact(actor, code)
        except RemoteError as exc:
            if exc.status == 429:
                raise HTTPException(429, "The Master is rate limiting enrollment. Wait before retrying.") from None
            if exc.status in (400, 401, 403):
                raise HTTPException(403, "The Master rejected the enrollment code or device credential.") from None
            raise HTTPException(503, "The Master returned an unexpected response.") from None
        except ssl.SSLCertVerificationError:
            raise HTTPException(502, "Master certificate validation failed. Verify the trusted CA and host name.") from None
        except (OSError, http.client.HTTPException, ValueError):
            raise HTTPException(503, "The Master connection or local device vault is unavailable.") from None
        finally:
            self.lock.release()

    def _contact(self, actor, code):
        previous = self.status()["assignment"]
        if previous and code:
            raise HTTPException(409, "This Store already has an assigned device")
        with self.storage.read() as db:
            runtime = db.execute("SELECT id FROM network_runtime").fetchone()[0]
        pending = self.vault.load()
        trust = [self.master.address, self.master.fingerprint, runtime]
        if pending and pending.get("trust") != trust:
            raise HTTPException(409, "Stored device credentials belong to other Master settings")
        if not pending:
            if previous or not code:
                raise HTTPException(409, "An enrollment code is required or the device vault is missing")
            pending = {"trust": trust, "token": secrets.token_urlsafe(32)}
            self.vault.save(pending)
            scope = self.enroll_remote(code, pending["token"], runtime)
        else:
            try:
                scope = self.master.request("POST", "/heartbeat", token=pending["token"])
            except RemoteError as exc:
                if exc.status != 401 or not code or previous:
                    raise
                scope = self.enroll_remote(code, pending["token"], runtime)
        assignment = Identity.model_validate(scope)
        if assignment.runtime_id != runtime or (previous and any(
            previous[field] != getattr(assignment, field)
            for field in ("organization_id", "master_id", "store_id", "device_id")
        )):
            raise HTTPException(403, "The authenticated Master scope changed")
        display = NewStore(code=assignment.store_code, name=assignment.store_name, city=assignment.city, region=assignment.region)
        with self.storage.transaction() as db:
            if not previous:
                db.execute("INSERT INTO stores(id,code,name,city,region) VALUES (?,?,?,?,?)",
                           (assignment.store_id, display.code, display.name, display.city, display.region))
                db.execute("INSERT INTO network_assignment VALUES (1,?,?,?,?,?)",
                           (assignment.organization_id, assignment.organization_name, assignment.master_id,
                            assignment.store_id, assignment.device_id))
                audit(db, "network.store_enrolled", actor.id if actor else None, assignment.device_id)
            else:
                db.execute("UPDATE stores SET code=?,name=?,city=?,region=? WHERE id=?",
                           (display.code, display.name, display.city, display.region, assignment.store_id))
        return {**self.status(), "connected": True}

    def enroll_remote(self, code, token, runtime):
        protocol = self.master.request("GET", "/protocol")
        if protocol != {"protocol_version": VERSION}:
            raise ValueError("Master network protocol is unsupported")
        return self.master.request("POST", "/enroll",
                                   payload={"enrollment_code": code, "device_key": token, "runtime_id": runtime})
