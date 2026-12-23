"""Measure local analytics latency with either the build or bundled interpreter."""

import json
import secrets
import statistics
import tempfile
from pathlib import Path
from time import perf_counter
from urllib.parse import urlencode

from test_accounts import Client, PASSWORD
from test_foundation import running


def measure(port, key):
    client = Client(port, key)
    assert client.call("/auth/enroll", "POST", {"username": "owner", "password": PASSWORD})[0] == 201
    status, demo, _ = client.call("/analytics/demo", "POST")
    assert status == 200 and demo["created"]
    assert client.call("/data/warehouse/publish", "POST")[0] == 200
    route = "/analytics?" + urlencode({name: demo[name] for name in ("start", "end")})
    samples = []
    for sample in range(8):
        start = perf_counter()
        status, report, _ = client.call(route)
        elapsed = (perf_counter() - start) * 1000
        assert status == 200 and report["report"]["summary"]["orders"] == 7
        if sample:
            samples.append(elapsed)
    return {"orders": 7, "months": 4, "samples": len(samples),
            "min_ms": round(min(samples), 1), "median_ms": round(statistics.median(samples), 1),
            "max_ms": round(max(samples), 1)}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        key = secrets.token_hex(32)
        with running(Path(directory), RETAILOS_DESKTOP_KEY=key) as port:
            print(json.dumps(measure(port, key)))
