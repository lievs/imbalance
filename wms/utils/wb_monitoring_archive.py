"""Private atomic daily snapshot archive; never stores credentials."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from datetime import date, datetime, timezone
from dataclasses import asdict


def save_snapshot(directory, day, reports):
    root = Path(directory)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    payload = {"version": 1, "day": day.isoformat(),
               "collected_at": datetime.now(timezone.utc).isoformat(),
               "accounts": [asdict(report) for report in reports]}
    target = root / (day.isoformat() + ".json")
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete=False) as stream:
            temporary = stream.name
            json.dump(payload, stream, ensure_ascii=False, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def available_days(directory):
    days = []
    for path in Path(directory).glob("*.json"):
        try:
            day = date.fromisoformat(path.stem)
            if path.stem == day.isoformat():
                days.append(day)
        except ValueError:
            continue
    return sorted(days, reverse=True)


def read_snapshot(directory, day):
    with (Path(directory) / (day.isoformat() + ".json")).open(encoding="utf-8") as stream:
        result = json.load(stream)
    if result["version"] != 1 or result["day"] != day.isoformat() or not isinstance(result["accounts"], list):
        raise ValueError("Invalid archive snapshot")
    return result
