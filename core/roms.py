"""ROM library scanning, syncing, and RetroArch playlist generation.

Only syncs files the user already has in their own ROM library.
"""
from __future__ import annotations

import ftplib
import io
import json
import shutil
from pathlib import Path
from typing import Any, Callable

from .catalog import core_keywords
from .log import info, warn

ROM_EXTS = {
    ".nes", ".sfc", ".smc", ".gb", ".gbc", ".gba", ".z64", ".n64", ".v64",
    ".gen", ".md", ".bin", ".cue", ".chd", ".iso", ".cso", ".pbp", ".zip",
    ".7z", ".rar", ".gdi", ".rom", ".a26", ".fds", ".nds", ".dsk", ".adf",
}


def scan_library(rom_root: Path, systems: list[str]) -> dict[str, list[Path]]:
    result: dict[str, list[Path]] = {}
    for system in systems:
        folder = rom_root / system
        if not folder.exists():
            result[system] = []
            continue
        files = [p for p in folder.rglob("*") if p.is_file() and (
            p.suffix.lower() in ROM_EXTS or system == "BIOS"
        )]
        result[system] = sorted(files)
    return result


def library_summary(rom_root: Path, systems: list[str]) -> dict[str, dict[str, Any]]:
    scan = scan_library(rom_root, systems)
    return {
        system: {
            "count": len(files),
            "mb": round(sum(p.stat().st_size for p in files) / 1048576, 1),
        }
        for system, files in scan.items()
    }


# ---------- local sync --------------------------------------------------------
def sync_local_dir(src: Path, dst: Path, dry_run: bool = False) -> dict[str, int]:
    stats = {"copied": 0, "skipped": 0, "bytes": 0, "errors": 0}
    if not src.exists():
        return stats
    for item in sorted(src.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(src)
        target = dst / rel
        try:
            if target.exists() and target.stat().st_size == item.stat().st_size:
                stats["skipped"] += 1
                continue
            stats["bytes"] += item.stat().st_size
            if not dry_run:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)
            stats["copied"] += 1
        except OSError as exc:
            warn(f"Copy failed {rel}: {exc}")
            stats["errors"] += 1
    return stats


# ---------- FTP sync ----------------------------------------------------------
def ftp_mkdir_p(ftp: ftplib.FTP, remote_dir: str) -> None:
    remote_dir = remote_dir.replace("\\", "/").strip("/")
    if not remote_dir:
        ftp.cwd("/")
        return
    ftp.cwd("/")
    for part in remote_dir.split("/"):
        if not part or part == ".":
            continue
        try:
            ftp.cwd(part)
        except ftplib.error_perm:
            try:
                ftp.mkd(part)
                ftp.cwd(part)
            except ftplib.error_perm as exc:
                raise RuntimeError(f"FTP mkdir failed on '{part}' in '{remote_dir}': {exc}") from exc


def ftp_file_size(ftp: ftplib.FTP, name: str) -> int | None:
    try:
        return int(ftp.size(name))
    except (ftplib.error_perm, ftplib.error_proto, TypeError, ValueError):
        return None


def ftp_sync_dir(
    ftp: ftplib.FTP,
    local_dir: Path,
    remote_dir: str,
    dry_run: bool = False,
    on_file: Callable[[str], None] | None = None,
) -> dict[str, int]:
    stats = {"uploaded": 0, "skipped": 0, "bytes": 0, "errors": 0}
    if not local_dir.exists():
        return stats
    if not dry_run:
        ftp_mkdir_p(ftp, remote_dir)
        ftp.cwd("/")  # reset; ftp_mkdir_p changed dir
    for item in sorted(local_dir.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(local_dir).as_posix()
        remote_path = remote_dir.rstrip("/") + "/" + rel
        try:
            if not dry_run:
                # Ensure subfolder exists
                parent = remote_path.rsplit("/", 1)[0]
                ftp_mkdir_p(ftp, parent)
                size = ftp_file_size(ftp, rel)
                if size == item.stat().st_size:
                    stats["skipped"] += 1
                    continue
                with item.open("rb") as fh:
                    ftp.storbinary(f"STOR {rel}", fh, blocksize=65536)
            stats["bytes"] += item.stat().st_size
            stats["uploaded"] += 1
            if on_file:
                on_file(rel)
        except (OSError, ftplib.all_errors) as exc:
            warn(f"FTP upload failed {remote_path}: {exc}")
            stats["errors"] += 1
    return stats


def ftp_download_dir(ftp: ftplib.FTP, remote_dir: str, local_dir: Path) -> int:
    """Recursive FTP download (used for OG Xbox EEPROM backup)."""
    count = 0
    local_dir.mkdir(parents=True, exist_ok=True)
    ftp.cwd("/")
    ftp_mkdir_p(ftp, remote_dir)
    lines: list[str] = []
    try:
        ftp.retrlines("NLST", lines.append)
    except ftplib.all_errors:
        return 0
    for line in lines:
        name = line.strip().split("/")[-1]
        if not name or name in (".", ".."):
            continue
        local = local_dir / name
        try:
            with local.open("wb") as fh:
                ftp.retrbinary(f"RETR {name}", fh.write)
            count += 1
        except ftplib.all_errors as exc:
            try:
                ftp.cwd(name)
                count += ftp_download_dir(ftp, remote_dir + "/" + name, local)
                ftp.cwd("..")
            except ftplib.all_errors:
                warn(f"Could not download {remote_dir}/{name}: {exc}")
    return count


# ---------- RetroArch playlists -----------------------------------------------
def discover_core_map(cores: list[str]) -> dict[str, str]:
    """Match core filenames (e.g. fceumm_libretro_ps4.prx) to system names."""
    mapping: dict[str, str] = {}
    lowered = [c.lower() for c in cores]
    for system, keywords in core_keywords().items():
        for keyword in keywords:
            for original, low in zip(cores, lowered):
                if keyword in low:
                    mapping[system] = original
                    break
            if system in mapping:
                break
    return mapping


def write_retroarch_playlists(
    rom_root: Path,
    systems: list[str],
    out_dir: Path,
    remote_rom_base: str,
    core_map: dict[str, str] | None = None,
) -> list[Path]:
    """Generate .lpl playlists referencing ROMs at remote_rom_base on the console."""
    out_dir.mkdir(parents=True, exist_ok=True)
    core_map = core_map or {}
    keywords = core_keywords()
    written: list[Path] = []
    base = remote_rom_base.rstrip("/")
    for system, files in scan_library(rom_root, systems).items():
        if system == "BIOS" or not files:
            continue
        core = core_map.get(system, "")
        core_name = core.replace("_libretro_ps4.prx", "").replace("_libretro.dll", "") \
                        .replace("_libretro.so", "").replace("_libretro", "") if core else ""
        items = []
        for p in files:
            rel = p.relative_to(rom_root / system).as_posix()
            label = p.stem
            items.append({
                "path": f"{base}/{system}/{rel}",
                "label": label,
                "core_path": core,
                "core_name": core_name,
                "crc32": "00000000|crc",
                "db_name": f"{system}.lpl",
            })
        payload = {
            "version": "1.5",
            "default_core_path": core,
            "default_core_name": core_name,
            "base_directory": base,
            "label_display_mode": 0,
            "right_thumbnail_mode": 0,
            "left_thumbnail_mode": 0,
            "sort_mode": 0,
            "items": items,
        }
        out = out_dir / f"{system}.lpl"
        out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        written.append(out)
        info(f"Playlist {system}.lpl: {len(items)} entries (core: {core or 'auto in RetroArch'})")
    return written
