"""Original Xbox softmod adapter: FTP (:21) with mandatory EEPROM backup."""
from __future__ import annotations

import datetime as dt
import ftplib
import shutil
import socket
import zipfile
from pathlib import Path
from typing import Any

from core.log import error, info, ok, warn
from core.roms import ftp_download_dir, ftp_mkdir_p, ftp_sync_dir

XBOX_FTP_ROOT = "/E"


def ftp_connect(cfg: dict[str, Any]) -> ftplib.FTP:
    c = cfg["og_xbox"]
    ftp = ftplib.FTP(timeout=20)
    ftp.set_pasv(True)
    ftp.connect(c["ip"], int(c["ftp_port"]), timeout=20)
    ftp.login(c.get("ftp_user", "xbox"), c.get("ftp_pass", "xbox"))
    return ftp


def ping(cfg: dict[str, Any]) -> dict[str, Any]:
    c = cfg["og_xbox"]
    result = {"console": "og_xbox", "name": "Original Xbox (softmod)", "ip": c["ip"], "ftp_21": False}
    try:
        with socket.create_connection((c["ip"], int(c["ftp_port"])), timeout=1.5):
            pass
        with ftp_connect(cfg) as ftp:
            result["ftp_21"] = True
            result["drive"] = c.get("drive", "E")
            result["e_drive"] = ftp.pwd()
    except Exception as exc:
        result["error"] = str(exc)
    return result


def backup_eeprom(cfg: dict[str, Any]) -> Path | None:
    """Back up E:\\Backups\\EEPROM (or E:\\EEPROM) to the PC before touching the Xbox."""
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = Path(cfg["backups_dir"]) / "og_xbox" / stamp / "EEPROM"
    dest.mkdir(parents=True, exist_ok=True)
    with ftp_connect(cfg) as ftp:
        for remote in ("/E/Backups/EEPROM", "/E/EEPROM"):
            try:
                ftp.cwd("/")
                ftp_mkdir_p(ftp, remote)
                count = ftp_download_dir(ftp, remote, dest)
                if count > 0:
                    ok(f"EEPROM backup saved: {dest} ({count} file(s))", "og_xbox")
                    return dest
            except Exception as exc:
                warn(f"EEPROM path {remote} unavailable: {exc}", "og_xbox")
    warn("EEPROM backup not found on console! Check E:\\Backups\\EEPROM before modifying the HDD.", "og_xbox")
    return None


def _find_default_xbe(folder: Path) -> Path | None:
    for p in folder.rglob("*"):
        if p.is_file() and p.name.lower() == "default.xbe":
            return p
    return None


def install_xbe(cfg: dict[str, Any], source: Path, dest_subdir: str = "") -> str:
    """Upload a local folder / ZIP / .xbe containing a default.xbe to the Xbox."""
    source = Path(source).resolve()
    if not source.exists():
        raise FileNotFoundError(source)
    work = Path(cfg["backups_dir"]) / "_staging" / source.stem
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)

    if source.is_dir():
        shutil.copytree(source, work / "payload")
        payload = work / "payload"
    elif source.suffix.lower() == ".zip":
        with zipfile.ZipFile(source) as zf:
            zf.extractall(work / "payload")
        payload = work / "payload"
        # Many archives wrap everything in one top-level folder
        children = list(payload.iterdir())
        if len(children) == 1 and children[0].is_dir():
            payload = children[0]
    elif source.suffix.lower() == ".xbe":
        payload = work / "payload"
        payload.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, payload / "default.xbe")
    else:
        raise ValueError("Expected a folder, .zip, or .xbe file")

    xbe = _find_default_xbe(payload)
    if xbe is None:
        raise RuntimeError(
            f"No default.xbe found in {source.name}. Xbox dashboards require a default.xbe launcher."
        )

    name = dest_subdir or source.stem
    kind = "Emulators" if any(k in name.lower() for k in ("emu", "snes", "nestopia", "genplus", "fba", "mame")) else "Apps"
    remote = f"/E/{kind}/{name}"
    with ftp_connect(cfg) as ftp:
        ftp.cwd("/")
        ftp_mkdir_p(ftp, remote)
        stats = ftp_sync_dir(ftp, payload, remote)
    ok(f"Installed {name} -> {remote} ({stats['uploaded']} files; default.xbe verified)", "og_xbox")
    return f"{remote} (default.xbe OK)"


def sync_roms(cfg: dict[str, Any], dry_run: bool = False) -> dict[str, dict[str, int]]:
    c = cfg["og_xbox"]
    if c.get("backup_eeprom", True) and not dry_run:
        if backup_eeprom(cfg) is None:
            raise RuntimeError("EEPROM backup failed or not found. Set backup_eeprom=false only if you have a backup elsewhere.")
    rom_root = Path(cfg["rom_root"])
    drive = c.get("drive", "E").strip("/\\:")
    mapping: dict[str, str] = c.get("emulator_map", {})
    results: dict[str, dict[str, int]] = {}
    with ftp_connect(cfg) as ftp:
        for system, rel_path in mapping.items():
            local = rom_root / system
            if not local.exists():
                continue
            remote = f"/{drive}/{rel_path.replace('\\', '/').strip('/')}"
            results[system] = ftp_sync_dir(ftp, local, remote, dry_run=dry_run)
            info(f"OG Xbox {system} -> {remote}: {results[system]}", "og_xbox")
    return results
