"""Background job runner shared by the CLI and web dashboard."""
from __future__ import annotations

import threading
import traceback
import uuid
from typing import Any, Callable

from .log import error, info

_jobs: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


def start(name: str, fn: Callable[[], Any]) -> str:
    job_id = uuid.uuid4().hex[:8]
    with _lock:
        _jobs[job_id] = {"id": job_id, "name": name, "status": "running", "result": None, "error": None}

    def runner() -> None:
        info(f"Job started: {name} ({job_id})")
        try:
            result = fn()
            with _lock:
                _jobs[job_id]["status"] = "done"
                _jobs[job_id]["result"] = _safe(result)
            info(f"Job finished: {name} ({job_id})")
        except Exception as exc:
            msg = str(exc) or exc.__class__.__name__
            with _lock:
                _jobs[job_id]["status"] = "failed"
                _jobs[job_id]["error"] = msg
            error(f"Job failed: {name} ({job_id}): {msg}")
            error(traceback.format_exc().strip().splitlines()[-1])

    threading.Thread(target=runner, daemon=True, name=f"job-{job_id}").start()
    return job_id


def _safe(obj: Any) -> Any:
    if isinstance(obj, (str, int, float, bool, type(None))):
        return obj
    if isinstance(obj, dict):
        return {str(k): _safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_safe(x) for x in obj]
    if hasattr(obj, "__fspath__"):
        return str(obj)
    return str(obj)


def all_jobs() -> list[dict[str, Any]]:
    with _lock:
        return list(_jobs.values())


def get(job_id: str) -> dict[str, Any] | None:
    with _lock:
        return dict(_jobs.get(job_id, {}))
