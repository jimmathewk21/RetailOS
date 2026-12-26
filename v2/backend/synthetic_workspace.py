import json
import os
import stat
from contextlib import contextmanager
from pathlib import Path


SYNTHETIC_SOURCE = "synthetic:"
SLOTS = ("dataset-a", "dataset-b")
MARKER = "retailos-synthetic.json"
SLOT_FILES = {MARKER, "operations.sqlite3", "operations.sqlite3-wal",
              "operations.sqlite3-shm", "analytics.duckdb", "analytics.duckdb.wal", "truth.jsonl",
              "backend.log", "backend.log.1"}


def safe_path(path: Path, *, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (not expected(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or (not directory and info.st_nlink != 1)):
        raise ValueError("Synthetic workspace contains an unexpected file or link")
    return True


def read_json(path):
    if not safe_path(path):
        return None
    if path.stat().st_size > 65536:
        raise ValueError("Synthetic metadata exceeds its size limit")
    with path.open(encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise ValueError("Invalid synthetic workspace metadata")
    return value


def write_json(path, value):
    scratch = path.with_suffix(".pending")
    safe_path(path)
    safe_path(scratch)
    with scratch.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, ensure_ascii=True, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(scratch, path)


class Workspace:
    def __init__(self, base, *, force_live=False):
        self.base = base.resolve()
        self.root = self.base / "synthetic-workspaces"
        self.control = self.root / "workspace.json"
        self.force_live = force_live
        self.mode = "live"
        self.directory = self.base
        self.marker = None

    @contextmanager
    def lock(self):
        self.base.mkdir(parents=True, exist_ok=True)
        lock_path = self.base / "workspace.lock"
        safe_path(lock_path)
        with lock_path.open("a+b") as stream:
            try:
                if os.name == "nt":
                    import msvcrt

                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError("Another RetailOS backend is using this workspace") from exc
            yield

    def state(self):
        if not safe_path(self.root, directory=True):
            return {}
        state = read_json(self.control) or {}
        if state.get("current") not in (None, *SLOTS) or state.get("next") not in (None, "live", "synthetic"):
            raise ValueError("Invalid synthetic workspace selection")
        return state

    def save(self, state):
        if not safe_path(self.root, directory=True):
            self.root.mkdir()
        write_json(self.control, state)

    def select(self):
        if self.force_live:
            return
        state = self.state()
        if state.get("next") == "synthetic":
            slot = state.get("current")
            if slot not in SLOTS:
                raise ValueError("No completed synthetic dataset is available")
            directory = self.root / slot
            if not safe_path(directory, directory=True):
                raise ValueError("The selected synthetic dataset is missing")
            marker = read_json(directory / MARKER)
            if not marker or marker.get("kind") != "retailos-synthetic" or marker.get("status") != "ready":
                raise ValueError("The selected synthetic dataset is incomplete")
            for name in ("operations.sqlite3", "analytics.duckdb"):
                if not safe_path(directory / name):
                    raise ValueError("The selected synthetic database is missing")
            for name in SLOT_FILES:
                safe_path(directory / name)
            self.mode, self.directory, self.marker = "synthetic", directory, marker

    def prepare(self, slot, run_id):
        if self.mode != "live" or slot not in SLOTS or slot == self.state().get("current"):
            raise RuntimeError("Refusing to overwrite the selected dataset")
        directory = self.root / slot
        if safe_path(directory, directory=True):
            files = tuple(directory.iterdir())
            marker = read_json(directory / MARKER)
            if files and (not marker or marker.get("kind") != "retailos-synthetic"):
                raise ValueError("Replacement slot is missing its RetailOS marker")
            if any(child.name not in SLOT_FILES | {"retailos-synthetic.pending"} or not safe_path(child)
                   for child in files):
                raise ValueError("Replacement slot contains unexpected files")
            # Keep the marker until all known data files are gone, so an interrupted cleanup can be retried.
            for child in files:
                if child.name != MARKER:
                    child.unlink()
        else:
            directory.mkdir()
        write_json(directory / MARKER, {"kind": "retailos-synthetic", "run_id": run_id, "status": "building"})
        return directory
