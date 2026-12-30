"""Xbox One Developer Mode adapter via Xbox Device Portal REST API (:11443)."""
from __future__ import annotations

import base64
import http.cookiejar
import json
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from core.log import info, ok, warn
from core.roms import discover_core_map, sync_local_dir, write_retroarch_playlists


class DevicePortal:
    def __init__(self, cfg: dict[str, Any], timeout: int = 120) -> None:
        c = cfg["xbox_one"]
        self.base = f"https://{c['ip']}:{int(c['portal_port'])}"
        self.user = c.get("user", "")
        self.passwd = c.get("pass", "")
        self.timeout = timeout
        self.cookies = http.cookiejar.CookieJar()
        ctx = ssl._create_unverified_context()  # Xbox Device Portal uses a self-signed cert
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ctx),
            urllib.request.HTTPCookieProcessor(self.cookies),
        )
        token = base64.b64encode(f"{self.user}:{self.passwd}".encode("utf-8")).decode("ascii")
        self.auth = f"Basic {token}"
        self._csrf: str | None = None

    def _request(self, method: str, path: str, body: bytes | None = None,
                 content_type: str = "application/json", retry_csrf: bool = True) -> tuple[int, bytes]:
        url = self.base + path
        headers = {"Authorization": self.auth, "User-Agent": "ConsoleForge/1.0"}
        if body is not None:
            headers["Content-Type"] = content_type
        if self._csrf and method in ("POST", "DELETE", "PUT"):
            headers["CSRF-Token"] = self._csrf
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 403 and "CSRF-Token" not in headers and retry_csrf:
                self.refresh_csrf()
                return self._request(method, path, body, content_type, retry_csrf=False)
            raise

    def refresh_csrf(self) -> None:
        try:
            self._request("GET", "/api/app/packagemanager/packages", retry_csrf=False)
        except Exception as exc:
            warn(f"Device Portal CSRF fetch failed: {exc}", "xbox_one")
        for cookie in self.cookies:
            if "csrf" in cookie.name.lower():
                self._csrf = cookie.value
                break

    def packages(self) -> list[dict[str, Any]]:
        status, raw = self._request("GET", "/api/app/packagemanager/packages")
        if status == 200 and raw:
            try:
                data = json.loads(raw.decode("utf-8", errors="replace"))
                return data.get("InstalledPackages", [])
            except json.JSONDecodeError:
                return []
        return []

    def state(self) -> dict[str, Any]:
        status, raw = self._request("GET", "/api/app/packagemanager/state")
        if status == 200 and raw:
            try:
                return json.loads(raw.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                return {"raw": raw.decode("utf-8", errors="replace")}
        return {"status": status}


def _multipart(files: list[Path], boundary: str) -> bytes:
    buf = bytearray()
    for f in files:
        buf.extend(f"--{boundary}\r\n".encode("utf-8"))
        buf.extend(
            f'Content-Disposition: form-data; name="file"; filename="{f.name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
        )
        buf.extend(f.read_bytes())
        buf.extend(b"\r\n")
    buf.extend(f"--{boundary}--\r\n".encode("utf-8"))
    return bytes(buf)


def ping(cfg: dict[str, Any]) -> dict[str, Any]:
    c = cfg["xbox_one"]
    try:
        with socket.create_connection((c["ip"], int(c["portal_port"])), timeout=3):
            reachable = True
    except OSError:
        reachable = False
    result: dict[str, Any] = {
        "console": "xbox_one",
        "name": "Xbox One (Dev Mode)",
        "ip": c["ip"],
        "portal_11443": reachable,
    }
    if reachable:
        try:
            portal = DevicePortal(cfg, timeout=8)
            apps = portal.packages()
            result["installed_apps"] = len(apps)
            result["retroarch_installed"] = any(
                "retroarch" in str(a.get("Name", a.get("PackageFullName", ""))).lower() for a in apps
            )
        except Exception as exc:
            result["auth_error"] = str(exc)
    return result


def install_package(cfg: dict[str, Any], paths: list[Path]) -> dict[str, Any]:
    """Upload a UWP appx/msixbundle plus dependencies via Device Portal."""
    paths = [Path(p).resolve() for p in paths]
    if not paths or not all(p.is_file() for p in paths):
        raise FileNotFoundError("Package file(s) not found")
    portal = DevicePortal(cfg)
    portal.refresh_csrf()
    c = cfg["xbox_one"]
    main = paths[0]
    boundary = "----ConsoleForgeBoundary7MA4YWxkTrZu0gW"
    body = _multipart(paths, boundary)
    info(f"Deploying {main.name} (+{len(paths)-1} dependencies) to {c['ip']} ...", "xbox_one")
    status, raw = portal._request(
        "POST",
        "/api/app/packagemanager/package?package=" + urllib.parse.quote(main.name),
        body=body,
        content_type=f"multipart/form-data; boundary={boundary}",
    )
    info(f"Device Portal deploy response: {status} {raw.decode('utf-8', errors='replace')[:300]}", "xbox_one")
    state = portal.state()
    ok(f"Deploy accepted; package manager state: {state}", "xbox_one")
    return {"status": status, "response": raw.decode("utf-8", errors="replace"), "state": state}


def list_emulators(cfg: dict[str, Any]) -> list[str]:
    try:
        apps = DevicePortal(cfg, timeout=10).packages()
    except Exception as exc:
        warn(f"Could not list installed Xbox apps: {exc}", "xbox_one")
        return []
    keywords = ("retroarch", "xbsx2", "dolphin", "ppsspp", "scummvm", "citra", "melonds")
    names = []
    for app in apps:
        name = str(app.get("Name", app.get("PackageFullName", "")))
        if any(k in name.lower() for k in keywords):
            names.append(name)
    return sorted(set(names))


def sync_roms(cfg: dict[str, Any]) -> dict[str, Any]:
    """Copy ROM library to the Xbox One's NTFS USB / dev storage path and write playlists."""
    c = cfg["xbox_one"]
    target = Path(c["rom_path"])
    target.mkdir(parents=True, exist_ok=True)
    stats = sync_local_dir(Path(cfg["rom_root"]), target)
    cores_dir = Path(c.get("cores_path", target / "cores"))
    cores = [p.name for p in cores_dir.rglob("*") if p.is_file()] if cores_dir.exists() else []
    playlists = write_retroarch_playlists(
        Path(cfg["rom_root"]), cfg["systems"], target / "playlists",
        str(target).replace("\\", "/").rstrip("/"),
        discover_core_map(cores),
    )
    ok(f"Xbox One ROM sync complete: {stats['copied']} copied, {stats['skipped']} unchanged, "
       f"{len(playlists)} playlists", "xbox_one")
    return {**stats, "playlists": len(playlists), "target": str(target)}
