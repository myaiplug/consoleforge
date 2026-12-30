"""Curated homebrew emulator catalog with live GitHub release resolution.

Only open-source / homebrew emulator packages are listed here.
No games, BIOSes, firmware, or copyrighted ROMs are ever downloaded.
"""
from __future__ import annotations

import fnmatch
import json
import re
import urllib.request
from pathlib import Path
from typing import Any

from .config import BASE_DIR
from .log import info, warn

CATALOG_FILE = BASE_DIR / "catalog.json"

DEFAULT_CATALOG: list[dict[str, Any]] = [
    {
        "id": "ps4-retroarchv",
        "console": "ps4",
        "name": "RetroArchV (114 PS4 cores, Vulkan)",
        "type": "pkg",
        "github_repo": "orbis-ports/RetroArch",
        "asset_glob": "*.pkg",
        "install_to": "/data/retroarch",
        "notes": "Installs title RTRV00001. First run: Online Updater -> Update Core Info Files.",
    },
    {
        "id": "ps4-m33",
        "console": "ps4",
        "name": "M33 / March33 (PPSSPP PSP frontend)",
        "type": "pkg",
        "github_repo": "iHaiDeeZ/M33",
        "asset_glob": "M33-*.pkg",
        "install_to": "/data/March33",
        "notes": "Games go in /data/March33/games (.iso/.cso/.chd).",
    },
    {
        "id": "ps4-ppsspp",
        "console": "ps4",
        "name": "PPSSPP PS4 (standalone)",
        "type": "pkg",
        "github_repo": "ps4-homebrew-dev/ppsspp",
        "asset_glob": "*.pkg",
        "install_to": "/download0/ppsspp",
        "notes": "Vulkan by default; Pro mode on PS4 Pro.",
    },
    {
        "id": "xboxone-retroarch-allcores",
        "console": "xbox_one",
        "name": "RetroArch Xbox One ANGLE (All Cores)",
        "type": "appx",
        "github_repo": "XboxEmulationHub/RetroArch",
        "asset_glob": "RetroArch-XboxOne-AllCores.appx",
        "notes": "Xbox One uses the ANGLE build, NOT the Series/Mesa build. Set App type -> Game in Dev Home.",
    },
    {
        "id": "xboxone-retroarch-lite",
        "console": "xbox_one",
        "name": "RetroArch Xbox One ANGLE (cores via Online Updater)",
        "type": "appx",
        "github_repo": "XboxEmulationHub/RetroArch",
        "asset_glob": "RetroArch-XboxOne.appx",
        "notes": "Smaller package; download cores inside RetroArch from its Online Updater.",
    },
    {
        "id": "ogxbox-local",
        "console": "og_xbox",
        "name": "Install OG Xbox emulator / dashboard from local folder or ZIP",
        "type": "xbe",
        "local_only": True,
        "notes": "Drop a ZIP or folder containing default.xbe into packages/og_xbox/, then click Install.",
    },
]


def load_catalog() -> list[dict[str, Any]]:
    if CATALOG_FILE.exists():
        try:
            return json.loads(CATALOG_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            warn(f"catalog.json invalid ({exc}); using built-in catalog")
    return DEFAULT_CATALOG


def _github_latest(repo: str) -> dict[str, Any]:
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "ConsoleForge/1.0"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def resolve_url(entry: dict[str, Any]) -> tuple[str, str] | None:
    """Return (download_url, filename) for a catalog entry, or None if manual."""
    if entry.get("url"):
        return entry["url"], Path(entry["url"].split("?")[0]).name
    if not entry.get("github_repo"):
        return None
    try:
        release = _github_latest(entry["github_repo"])
    except Exception as exc:
        warn(f"Could not query GitHub for {entry['id']}: {exc}")
        return None
    pattern = entry.get("asset_glob", "*")
    for asset in release.get("assets", []):
        name = asset.get("name", "")
        if fnmatch.fnmatch(name, pattern):
            return asset["browser_download_url"], name
    warn(f"No asset matching '{pattern}' in {entry['github_repo']} latest release")
    return None


def download(entry: dict[str, Any], dest_dir: Path, progress=None) -> Path:
    """Download a catalog entry (or local file copy) into dest_dir."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    if entry.get("local_only"):
        raise ValueError("This entry installs from a local folder/ZIP you supply")
    resolved = resolve_url(entry)
    if not resolved:
        raise RuntimeError(f"No download URL resolved for {entry['id']}")
    url, name = resolved
    dest = dest_dir / name
    if dest.exists() and dest.stat().st_size > 0:
        info(f"Using cached package: {dest.name}")
        return dest
    req = urllib.request.Request(url, headers={"User-Agent": "ConsoleForge/1.0"})
    info(f"Downloading {dest.name} from {entry['github_repo']} ...")
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while chunk := resp.read(1024 * 256):
            out.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(done, total)
    tmp.replace(dest)
    info(f"Downloaded {dest.name} ({dest.stat().st_size // 1048576} MB)")
    return dest


def find_local_packages(packages_dir: Path, console: str) -> list[Path]:
    """Find user-supplied package files for a console."""
    root = packages_dir / console
    if not root.exists():
        return []
    exts = {".pkg"} if console == "ps4" else (
        {".appx", ".appxbundle", ".msix", ".msixbundle", ".zip"} if console == "xbox_one"
        else {".zip", ".xbe"}
    )
    out = [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in exts]
    return sorted(out)


def core_keywords() -> dict[str, list[str]]:
    """Keywords to auto-match discovered core filenames to ROM systems."""
    return {
        "NES": ["fceumm", "nestopia", "nes"],
        "SNES": ["snes9x", "bsnes", "snes"],
        "GB": ["gambatte", "sameboy", "tgbdual", "gbx"],
        "GBC": ["gambatte", "sameboy", "gbx"],
        "GBA": ["mgba", "vbanext", "gpsp"],
        "N64": ["mupen64plus", "parallel_n64", "yabasanshiro"],
        "Genesis": ["genesis_plus_gx", "blastem", "picodrive"],
        "PS1": ["pcsx_rearmed", "pcsx", "swanstation"],
        "PSP": ["ppsspp"],
        "Arcade": ["fbneo", "fbalpha", "mame"],
        "Dreamcast": ["flycast", "reicast"],
    }
