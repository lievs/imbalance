"""Durable delivery state and process lock for WB monitoring.

The state file contains message fingerprints and delivery metadata only; it
never contains Telegram credentials or report text.  Writes are atomic so a
crash cannot turn a delivered message back into an unknown state.
"""
from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile


class MonitoringAlreadyRunning(RuntimeError):
    """Another monitoring process owns the configured archive lock."""


def message_key(day, account, index, message):
    digest = hashlib.sha256(message.encode("utf-8")).hexdigest()[:24]
    return f"{day.isoformat()}:{account}:{index}:{digest}"


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                               delete=False) as stream:
            temporary = stream.name
            json.dump(value, stream, ensure_ascii=False, allow_nan=False,
                      sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


class DeliveryState:
    def __init__(self, directory):
        self.path = Path(directory) / "delivery-state.json"
        self.data = {"version": 1, "delivered": {}}
        try:
            with self.path.open(encoding="utf-8") as stream:
                loaded = json.load(stream)
            if loaded.get("version") == 1 and isinstance(loaded.get("delivered"), dict):
                self.data = loaded
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def delivered(self, key):
        return key in self.data["delivered"]

    def mark_delivered(self, key, message_ids):
        self.data["delivered"][key] = {
            "at": datetime.now(timezone.utc).isoformat(),
            "message_ids": [x for x in message_ids if x is not None],
        }
        _write_json(self.path, self.data)


@contextmanager
def process_lock(directory):
    """Hold an advisory lock for the complete collect/archive/deliver cycle."""
    path = Path(directory) / "monitoring.lock"
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = path.open("a+")
    try:
        try:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, ImportError):
            raise MonitoringAlreadyRunning("WB monitoring is already running") from None
        yield
    finally:
        try:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()
