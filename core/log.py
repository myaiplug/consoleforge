"""Thread-safe console + file + ring-buffer logger for CLI and web dashboard."""
from __future__ import annotations

import datetime as dt
import threading
from collections import deque
from pathlib import Path

from .config import BASE_DIR

LOG_FILE = BASE_DIR / "logs" / "hub.log"
_ring: deque[dict[str, str]] = deque(maxlen=400)
_lock = threading.Lock()


def log(level: str, message: str, source: str = "hub") -> dict[str, str]:
    entry = {
        "time": dt.datetime.now().strftime("%H:%M:%S"),
        "level": level,
        "source": source,
        "message": message,
    }
    with _lock:
        _ring.append(entry)
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with LOG_FILE.open("a", encoding="utf-8") as fh:
                fh.write(f"[{entry['time']}] [{level}] [{source}] {message}\n")
        except OSError:
            pass
    print(f"[{entry['time']}] [{level}] [{source}] {message}", flush=True)
    return entry


def info(msg: str, source: str = "hub") -> None:
    log("INFO", msg, source)


def ok(msg: str, source: str = "hub") -> None:
    log("OK", msg, source)


def warn(msg: str, source: str = "hub") -> None:
    log("WARN", msg, source)


def error(msg: str, source: str = "hub") -> None:
    log("ERROR", msg, source)


def recent() -> list[dict[str, str]]:
    with _lock:
        return list(_ring)
