import base64
import getpass
import http.client
import json
import re
import ssl
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

from .device_vault import Vault


def phone_number(value):
    compact = re.sub(r"[ ()-]", "", value.strip())
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", compact):
        raise ValueError("Use an international phone number with a country code")
    return compact


@dataclass(frozen=True)
class Outcome:
    status: str
    sid: str | None = None
    reason: str | None = None
    retry_after: int = 0


class Simulated:
    def send(self, phone, category, store):
        return Outcome("simulated")


class Twilio:
    def __init__(self, config, connection=http.client.HTTPSConnection):
        self.connection = connection
        self.account = config["account"]
        key, secret = config["key"], config["secret"]
        self.sender = "whatsapp:" + phone_number(config["sender"])
        self.template = config["template"]
        if (not re.fullmatch(r"AC[0-9a-fA-F]{32}", self.account)
                or not re.fullmatch(r"SK[0-9a-fA-F]{32}", key)
                or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", secret)
                or not re.fullmatch(r"HX[0-9a-fA-F]{32}", self.template)):
            raise ValueError("Invalid Twilio configuration")
        self.authorization = "Basic " + base64.b64encode(f"{key}:{secret}".encode("ascii")).decode("ascii")
        self.path = f"/2010-04-01/Accounts/{self.account}/Messages"

    def request(self, method, path, body=None):
        headers = {"Authorization": self.authorization, "Accept": "application/json"}
        if body:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        connection = self.connection("api.twilio.com", 443, timeout=4, context=ssl.create_default_context())
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            if response.status == 429:
                wait = response.getheader("Retry-After", "")
                return Outcome("retry", reason="Provider rate limit", retry_after=min(900, int(wait)) if re.fullmatch(r"[0-9]{1,6}", wait) else 0)
            if 400 <= response.status < 500:
                return Outcome("failed", reason=f"Provider rejected the request (HTTP {response.status})")
            if response.status != (201 if method == "POST" else 200):
                return Outcome("delivery_unknown", reason="Provider outcome could not be established")
            payload = json.loads(response.read(65537))
            sid, status = payload["sid"], payload["status"]
            if not re.fullmatch(r"SM[0-9a-fA-F]{32}", sid):
                raise ValueError("Invalid message identifier")
            if status in ("delivered", "read"):
                return Outcome("delivered", sid)
            if status in ("failed", "undelivered", "canceled"):
                return Outcome("failed", sid, "Provider reported non-delivery")
            if status in ("accepted", "queued", "sending", "sent", "scheduled"):
                return Outcome("provider_accepted", sid)
            return Outcome("delivery_unknown", sid, "Unrecognized provider status")
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
            return Outcome("delivery_unknown", reason="Provider outcome could not be established")
        finally:
            connection.close()

    def send(self, phone, category, store):
        return self.request("POST", self.path + ".json", urlencode({
            "From": self.sender, "To": "whatsapp:" + phone_number(phone), "ContentSid": self.template,
            "ContentVariables": json.dumps({"1": category, "2": store}),
        }))

    def lookup(self, sid):
        if not re.fullmatch(r"SM[0-9a-fA-F]{32}", sid):
            raise ValueError("Invalid message identifier")
        result = self.request("GET", f"{self.path}/{sid}.json")
        return result if result.sid == sid else Outcome("delivery_unknown", reason="Provider status unavailable")


def provider_vault(directory):
    return Vault(directory, filename="notification-provider.dpapi")


def provision():
    import argparse

    parser = argparse.ArgumentParser(description="Protect RetailOS Twilio credentials under the current Windows account")
    parser.add_argument("workspace", type=Path)
    directory = parser.parse_args().workspace.resolve(strict=True)
    if not (directory / "operations.sqlite3").is_file() or "synthetic-workspaces" in directory.parts:
        parser.error("Choose a dedicated initialized Standalone or Master workspace")
    from .storage import Storage
    with Storage(directory).read() as db:
        if db.execute("SELECT 1 FROM network_runtime WHERE mode='store'").fetchone():
            parser.error("Store runtimes cannot use a WhatsApp provider")
    fields = ("account", "key", "secret", "sender", "template")
    config = {field: getpass.getpass(f"Twilio {field}: ").strip() for field in fields}
    Twilio(config)
    provider_vault(directory).save(config)
    print("Protected Twilio configuration saved. Live delivery requires separate authorization.")


if __name__ == "__main__":
    provision()
