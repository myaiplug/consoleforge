"""High-level operations invoked by both CLI and web dashboard."""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path
from typing import Any

from adapters import og_xbox, ps4, xbox_one
from core import catalog
from core.config import BASE_DIR
from core.log import info, warn
from core.roms import library_summary, write_retroarch_playlists, discover_core_map

PKG_EXTS = {".pkg", ".appx", ".appxbundle", ".msix", ".msixbundle", ".zip", ".xbe"}


def status(cfg: dict[str, Any]) -> dict[str, Any]:
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(fn, cfg) for fn in (ps4.ping, xbox_one.ping, og_xbox.ping)]
        consoles = [f.result() for f in futs]
    return {
        "consoles": consoles,
        "library": library_summary(Path(cfg["rom_root"]), cfg["systems"]),
        "local_packages": {
            c: len(catalog.find_local_packages(Path(cfg["packages_dir"]), c))
            for c in ("ps4", "xbox_one", "og_xbox")
        },
        "catalog_size": len(catalog.load_catalog()),
        "base_dir": str(BASE_DIR),
    }


def _xbox_package_files(path: Path, cfg: dict[str, Any]) -> list[Path]:
    """Expand a ZIP if needed and include VC++ UWP dependency packages."""
    if path.suffix.lower() == ".zip":
        out_dir = Path(cfg["packages_dir"]) / "xbox_one" / "_extracted" / path.stem
        if out_dir.exists():
            shutil.rmtree(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path) as zf:
            zf.extractall(out_dir)
        candidates = sorted(p for p in out_dir.rglob("*")
                            if p.is_file() and p.suffix.lower() in {".appx", ".appxbundle", ".msix", ".msixbundle"})
        if not candidates:
            raise RuntimeError(f"No UWP appx/msix package found inside {path.name}")
        main = next((p for p in candidates if "vclibs" not in p.name.lower()), candidates[0])
        deps = [p for p in candidates if p != main]
        return [main, *deps]
    deps_dir = Path(cfg["packages_dir"]) / "xbox_one" / "deps"
    deps = sorted(p for p in deps_dir.rglob("*")
                  if p.is_file() and "vclibs" in p.name.lower()
                  and p.suffix.lower() in {".appx", ".msix"}) if deps_dir.exists() else []
    return [path, *deps]


def install_local(cfg: dict[str, Any], console: str, path: Path,
                  package_server: ps4.PackageServer | None = None) -> Any:
    path = Path(path).resolve()
    if not path.exists():
        raise FileNotFoundError(path)
    if console == "ps4":
        if path.suffix.lower() != ".pkg":
            raise ValueError("PS4 installs require a .pkg file")
        return ps4.install_pkg(cfg, path, package_server)
    if console == "xbox_one":
        if path.suffix.lower() not in {".appx", ".appxbundle", ".msix", ".msixbundle", ".zip"}:
            raise ValueError("Xbox One Dev Mode requires a UWP .appx/.msixbundle package (or .zip containing one)")
        return xbox_one.install_package(cfg, _xbox_package_files(path, cfg))
    if console == "og_xbox":
        return og_xbox.install_xbe(cfg, path)
    raise ValueError(f"Unknown console: {console}")


def install_catalog(cfg: dict[str, Any], entry_id: str,
                    package_server: ps4.PackageServer | None = None) -> Any:
    entry = next((e for e in catalog.load_catalog() if e["id"] == entry_id), None)
    if not entry:
        raise KeyError(f"Unknown catalog entry: {entry_id}")
    if entry.get("local_only"):
        folder = Path(cfg["packages_dir"]) / "og_xbox"
        found = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in {".zip", ".xbe"})
        if not found:
            raise RuntimeError(
                "Drop your OG Xbox emulator ZIP or folder (containing default.xbe) into "
                f"{folder} first, then install it from the Local Packages panel."
            )
        return install_local(cfg, "og_xbox", found[-1])
    dest_dir = Path(cfg["packages_dir"]) / entry["console"]
    downloaded = catalog.download(entry, dest_dir)
    return install_local(cfg, entry["console"], downloaded, package_server)


def sync_console(cfg: dict[str, Any], console: str) -> Any:
    if console == "ps4":
        return ps4.sync_roms(cfg)
    if console == "xbox_one":
        return xbox_one.sync_roms(cfg)
    if console == "og_xbox":
        return og_xbox.sync_roms(cfg)
    raise ValueError(f"Unknown console: {console}")


def generate_playlists(cfg: dict[str, Any], console: str) -> Any:
    out = Path(cfg["backups_dir"]) / "playlists" / console
    rom_root = Path(cfg["rom_root"])
    if console == "ps4":
        base = cfg["ps4"]["retroarch_dir"].rstrip("/") + "/roms"
        core_map = discover_core_map(ps4.discover_cores(cfg))
    elif console == "xbox_one":
        base = str(cfg["xbox_one"]["rom_path"]).replace("\\", "/").rstrip("/")
        cores_dir = Path(cfg["xbox_one"].get("cores_path", Path(cfg["xbox_one"]["rom_path"]) / "cores"))
        core_map = discover_core_map([p.name for p in cores_dir.rglob("*") if p.is_file()]) if cores_dir.exists() else {}
    else:
        base = "/E/Emulators"
        core_map = {}
    return [str(p) for p in write_retroarch_playlists(rom_root, cfg["systems"], out, base, core_map)]
