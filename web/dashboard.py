"""Local-only web dashboard (127.0.0.1:8500) + PS4 PKG server (LAN :8765)."""
from __future__ import annotations

import http.server
import json
import time
from pathlib import Path
from typing import Any

from adapters import og_xbox, ps4
from core import catalog, config, jobs, log, tasks
from core.config import BASE_DIR

HTML_FILE = BASE_DIR / "web" / "index.html"
_pkg_server: ps4.PackageServer | None = None
_status_cache: dict[str, Any] = {"time": 0.0, "data": None}


def _payload(cfg: dict[str, Any]) -> dict[str, Any]:
    safe_cfg = {k: v for k, v in cfg.items() if k not in ("xbox_one", "ps4", "og_xbox")}
    safe_cfg["console_ips"] = {
        c: cfg.get(c, {}).get("ip", "") for c in ("ps4", "xbox_one", "og_xbox")
    }
    safe_cfg["xbox_one_rom_path"] = cfg.get("xbox_one", {}).get("rom_path", "")
    return {
        "status": tasks.status(cfg),
        "catalog": catalog.load_catalog(),
        "jobs": jobs.all_jobs()[-20:],
        "logs": log.recent()[-120:],
        "config": safe_cfg,
    }


def _run_action(cfg: dict[str, Any], action: str, data: dict[str, Any],
                pkg_server: ps4.PackageServer) -> Any:
    if action == "install_catalog":
        return tasks.install_catalog(cfg, str(data.get("entry_id", "")), pkg_server)
    if action == "install_local":
        return tasks.install_local(cfg, str(data.get("console", "")),
                                   Path(str(data.get("path", ""))), pkg_server)
    if action == "sync":
        return tasks.sync_console(cfg, str(data.get("console", "")))
    if action == "playlists":
        return tasks.generate_playlists(cfg, str(data.get("console", "")))
    if action == "backup_eeprom":
        return og_xbox.backup_eeprom(cfg)
    if action == "status":
        return tasks.status(cfg)
    raise ValueError(f"Unknown action: {action}")


def run_server(cfg: dict[str, Any]) -> int:
    global _pkg_server
    config.ensure_dirs(cfg)
    _pkg_server = ps4.PackageServer(Path(cfg["packages_dir"]) / "ps4",
                                    int(cfg["pkg_server_port"]), cfg["ps4"]["ip"])
    _pkg_server.start()
    host, port = cfg["dashboard_host"], int(cfg["dashboard_port"])

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _json(self, obj: Any, code: int = 200) -> None:
            body = json.dumps(obj, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def do_GET(self) -> None:
            path = self.path.split("?")[0]
            try:
                if path in ("/", "/index.html"):
                    body = HTML_FILE.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif path == "/api/status":
                    if _status_cache["data"] is None or time.time() - _status_cache["time"] > 4:
                        _status_cache["data"] = _payload(cfg)
                        _status_cache["time"] = time.time()
                    self._json(_status_cache["data"])
                elif path == "/api/health":
                    self._json({"ok": True})
                elif path == "/api/jobs":
                    self._json({"jobs": jobs.all_jobs()[-20:], "logs": log.recent()[-120:]})
                elif path == "/api/packages":
                    out = {}
                    for c in ("ps4", "xbox_one", "og_xbox"):
                        out[c] = [str(p) for p in catalog.find_local_packages(Path(cfg["packages_dir"]), c)]
                    self._json(out)
                else:
                    self.send_error(404)
            except Exception as exc:
                self._json({"error": str(exc)}, 500)

        def do_POST(self) -> None:
            path = self.path.split("?")[0]
            try:
                data = self._body()
                if path == "/api/job":
                    name = f"{data.get('action')}:{data.get('console', data.get('entry_id', ''))}"
                    job_id = jobs.start(name, lambda: _run_action(cfg, data["action"], data, _pkg_server))
                    _status_cache["time"] = 0.0
                    self._json({"job_id": job_id})
                elif path == "/api/config":
                    merged = json.loads(json.dumps(cfg))
                    for key, val in data.items():
                        if isinstance(val, dict) and isinstance(merged.get(key), dict):
                            for k2, v2 in val.items():
                                if v2 != "":
                                    merged[key][k2] = v2
                        elif val != "":
                            merged[key] = val
                    config.save_config(merged)
                    cfg.clear()
                    cfg.update(merged)
                    if _pkg_server is not None:
                        _pkg_server.allowed_ip = merged["ps4"]["ip"]
                    _status_cache["time"] = 0.0
                    self._json({"saved": True})
                else:
                    self.send_error(404)
            except Exception as exc:
                self._json({"error": str(exc)}, 500)

        def log_message(self, fmt, *args):
            pass

    httpd = http.server.ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}"
    log.ok(f"ConsoleForge dashboard: {url}", "web")
    log.info(f"PS4 package server on LAN port {cfg['pkg_server_port']} (Range 206)", "web")
    print(f"\n  Open {url} in your browser\n  Press Ctrl+C to stop\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        _pkg_server.stop()
    return 0
