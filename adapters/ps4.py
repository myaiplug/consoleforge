"""PS4 GoldHEN adapter: Remote Package Installer (:12800) + FTP (:2121)."""
from __future__ import annotations

import ftplib
import http.server
import json
import re
import socket
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import quote

from core.config import hub_lan_ip
from core.log import error, info, ok, warn
from core.roms import (
    discover_core_map,
    ftp_file_size,
    ftp_mkdir_p,
    ftp_sync_dir,
    write_retroarch_playlists,
)


def _tcp_open(host: str, port: int, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def ping(cfg: dict[str, Any]) -> dict[str, Any]:
    c = cfg["ps4"]
    return {
        "console": "ps4",
        "name": "PS4 (GoldHEN)",
        "ip": c["ip"],
        "rpi_12800": _tcp_open(c["ip"], int(c["rpi_port"])),
        "ftp_2121": _tcp_open(c["ip"], int(c["ftp_port"])),
    }


def ftp_connect(cfg: dict[str, Any]) -> ftplib.FTP:
    c = cfg["ps4"]
    ftp = ftplib.FTP(timeout=20)
    ftp.set_pasv(True)
    ftp.connect(c["ip"], int(c["ftp_port"]), timeout=20)
    ftp.login(c.get("ftp_user", "anonymous") or "anonymous",
              c.get("ftp_pass", "") or "")
    return ftp


def _rpi_post(cfg: dict[str, Any], path: str, payload: dict[str, Any]) -> dict[str, Any]:
    c = cfg["ps4"]
    url = f"http://{c['ip']}:{int(c['rpi_port'])}{path}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    # Some RPI builds return literal 0x... error codes, which are not valid JSON
    raw = re.sub(r"\b0x[0-9a-fA-F]+\b", lambda m: str(int(m.group(), 16)), raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"raw": raw}


class PackageServer:
    """Range-capable HTTP server required by PS4 Remote Package Installer."""

    def __init__(self, root: Path, port: int, allowed_ip: str = "") -> None:
        self.root = root.resolve()
        self.port = port
        self.allowed_ip = allowed_ip
        self._httpd: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def _handler(self):
        root = self.root
        allowed = self.allowed_ip

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def _resolve(self) -> Path | None:
                if allowed and self.client_address[0] not in ("127.0.0.1", allowed):
                    return None
                name = self.path.lstrip("/").split("?")[0]
                try:
                    target = (root / name).resolve()
                except OSError:
                    return None
                if root not in target.parents and target != root:
                    return None
                return target if target.is_file() else None

            def _serve(self, head_only: bool) -> None:
                target = self._resolve()
                if target is None:
                    self.send_error(404)
                    return
                size = target.stat().st_size
                start, end = 0, size - 1
                partial = False
                rng = self.headers.get("Range", "")
                if rng.startswith("bytes="):
                    spec = rng[6:].split(",")[0]
                    a, _, b = spec.partition("-")
                    try:
                        start = int(a) if a else 0
                        end = min(int(b), size - 1) if b else size - 1
                        partial = 0 <= start <= end < size
                    except ValueError:
                        partial = False
                length = end - start + 1
                self.send_response(206 if partial else 200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                if partial:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                if head_only:
                    return
                with target.open("rb") as fh:
                    fh.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = fh.read(min(262144, remaining))
                        if not chunk:
                            break
                        try:
                            self.wfile.write(chunk)
                        except (BrokenPipeError, ConnectionResetError):
                            break
                        remaining -= len(chunk)

            def do_HEAD(self):
                self._serve(True)

            def do_GET(self):
                self._serve(False)

            def log_message(self, fmt, *args):
                pass

        return Handler

    def start(self) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        if self._httpd is None:
            self._httpd = http.server.ThreadingHTTPServer(("0.0.0.0", self.port), self._handler())
            self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
            self._thread.start()
            info(f"PS4 package server listening on port {self.port} (Range 206 enabled)", "ps4")
        return f"http://0.0.0.0:{self.port}"

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None


def install_pkg(cfg: dict[str, Any], pkg_path: Path, server: PackageServer | None = None) -> dict[str, Any]:
    """Serve local .pkg over LAN and tell PS4 RPI to download+install it."""
    pkg_path = Path(pkg_path).resolve()
    if not pkg_path.is_file():
        raise FileNotFoundError(pkg_path)
    c = cfg["ps4"]
    if not _tcp_open(c["ip"], int(c["rpi_port"])):
        raise RuntimeError(
            f"PS4 Remote Package Installer is not reachable at {c['ip']}:{c['rpi_port']}. "
            "On the PS4, open GoldHEN -> Remote Package Install and keep it in focus."
        )
    if server is None:
        server = PackageServer(pkg_path.parent, int(cfg["pkg_server_port"]), c["ip"])
    server.start()
    lan = hub_lan_ip(cfg)
    url = f"http://{lan}:{int(cfg['pkg_server_port'])}/{quote(pkg_path.name)}"
    info(f"Serving {pkg_path.name} -> {url}", "ps4")
    result = _rpi_post(cfg, "/api/install", {"type": "direct", "packages": [url]})
    info(f"RPI /api/install: {result}", "ps4")
    task_id = result.get("task_id")
    if task_id is not None:
        _rpi_post(cfg, "/api/start_task", {"task_id": task_id})
        ok(f"Install task {task_id} started on PS4", "ps4")
    return result


def install_url(cfg: dict[str, Any], url: str) -> dict[str, Any]:
    result = _rpi_post(cfg, "/api/install", {"type": "direct", "packages": [url]})
    task_id = result.get("task_id")
    if task_id is not None:
        _rpi_post(cfg, "/api/start_task", {"task_id": task_id})
    ok(f"Remote package install queued: {url}", "ps4")
    return result


def task_progress(cfg: dict[str, Any], task_id: int) -> dict[str, Any]:
    return _rpi_post(cfg, "/api/get_task_progress", {"task_id": task_id})


def wait_for_task(cfg: dict[str, Any], task_id: int, timeout: int = 900) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            p = task_progress(cfg, task_id)
            status = str(p.get("status", p.get("state", ""))).lower()
            if any(x in status for x in ("done", "complete", "success", "failed", "error", "cancel")):
                return p
            info(f"Task {task_id}: {p.get('percent', p.get('progress', '...'))}%", "ps4")
        except Exception as exc:
            warn(f"Progress poll: {exc}", "ps4")
        time.sleep(4)
    return {"status": "timeout", "task_id": task_id}


def discover_cores(cfg: dict[str, Any]) -> list[str]:
    c = cfg["ps4"]
    try:
        with ftp_connect(cfg) as ftp:
            ftp_mkdir_p(ftp, f"{c['retroarch_dir']}/cores")
            return [x.strip().split("/")[-1] for x in ftp.nlst() if x.lower().endswith((".prx", ".so"))]
    except Exception as exc:
        warn(f"Could not list PS4 cores: {exc}", "ps4")
        return []


def sync_cores(cfg: dict[str, Any], local_cores: Path) -> dict[str, int]:
    c = cfg["ps4"]
    with ftp_connect(cfg) as ftp:
        return ftp_sync_dir(ftp, local_cores, f"{c['retroarch_dir']}/cores")


def sync_roms(cfg: dict[str, Any]) -> dict[str, dict[str, int]]:
    """Upload ROMs, BIOS and playlists to RetroArchV (+ M33 for PSP if present)."""
    rom_root = Path(cfg["rom_root"])
    c = cfg["ps4"]
    ra = c["retroarch_dir"].rstrip("/")
    results: dict[str, dict[str, int]] = {}
    with ftp_connect(cfg) as ftp:
        for system in cfg["systems"]:
            local = rom_root / system
            if not local.exists():
                continue
            if system == "BIOS":
                remote = f"{ra}/system"
            else:
                remote = f"{ra}/roms/{system}"
            results[system] = ftp_sync_dir(ftp, local, remote)
            if system == "PSP":
                results["PSP->M33"] = ftp_sync_dir(ftp, local, c["m33_dir"])
        cores = []
        try:
            ftp.cwd("/")
            ftp_mkdir_p(ftp, f"{ra}/cores")
            cores = [x.strip().split("/")[-1] for x in ftp.nlst() if x.lower().endswith((".prx", ".so"))]
        except Exception:
            pass
        # Generate and upload RetroArch playlists
        tmp_dir = Path(cfg["backups_dir"]) / "playlists" / "ps4"
        playlists = write_retroarch_playlists(
            rom_root, cfg["systems"], tmp_dir, f"{ra}/roms", discover_core_map(cores)
        )
        pl_stats = {"uploaded": 0, "skipped": 0, "bytes": 0, "errors": 0}
        for pl in playlists:
            ftp.cwd("/")
            ftp_mkdir_p(ftp, f"{ra}/playlists")
            data = pl.read_bytes()
            try:
                if ftp_file_size(ftp, pl.name) == len(data):
                    pl_stats["skipped"] += 1
                else:
                    ftp.storbinary(f"STOR {pl.name}", io.BytesIO(data))
                    pl_stats["uploaded"] += 1
                pl_stats["bytes"] += len(data)
            except ftplib.all_errors as exc:
                warn(f"Playlist upload failed {pl.name}: {exc}", "ps4")
                pl_stats["errors"] += 1
        results["playlists"] = pl_stats
    return results
