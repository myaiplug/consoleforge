"""Configuration loading, defaults, and LAN helpers for ConsoleForge."""
from __future__ import annotations

import json
import os
import socket
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_FILE = BASE_DIR / "config.local.json"
EXAMPLE_FILE = BASE_DIR / "config.example.json"


def default_config() -> dict[str, Any]:
    return {
        "rom_root": str(BASE_DIR / "ROMs"),
        "packages_dir": str(BASE_DIR / "packages"),
        "backups_dir": str(BASE_DIR / "backups"),
        "dashboard_host": "127.0.0.1",
        "dashboard_port": 8500,
        "pkg_server_port": 8765,
        "ps4": {
            "ip": "192.168.1.20",
            "ftp_port": 2121,
            "ftp_user": "anonymous",
            "ftp_pass": "",
            "rpi_port": 12800,
            "retroarch_dir": "/data/retroarch",
            "m33_dir": "/data/March33/games",
            "ppsspp_dir": "/download0/ppsspp",
        },
        "xbox_one": {
            "ip": "192.168.1.30",
            "portal_port": 11443,
            "user": "devuser",
            "pass": "changeme",
            "rom_path": str(BASE_DIR / "XboxOneUSB" / "Emulation" / "ROMs"),
        },
        "og_xbox": {
            "ip": "192.168.1.40",
            "ftp_port": 21,
            "ftp_user": "xbox",
            "ftp_pass": "xbox",
            "drive": "E",
            "backup_eeprom": True,
            "emulator_map": {
                "NES": "Emulators/Nestopia/roms",
                "SNES": "Emulators/Snes9x/roms",
                "Genesis": "Emulators/Genplus/roms",
                "GB": "Emulators/Gameboy/roms",
                "GBA": "Emulators/GBA/roms",
                "Arcade": "Emulators/FBA/roms",
            },
        },
        "systems": ["NES", "SNES", "GB", "GBC", "GBA", "N64", "Genesis",
                    "PS1", "PSP", "Arcade", "Dreamcast", "BIOS"],
    }


def load_config() -> dict[str, Any]:
    cfg = default_config()
    path = CONFIG_FILE if CONFIG_FILE.exists() else EXAMPLE_FILE
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            _merge(cfg, data)
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Invalid config JSON in {path}: {exc}") from exc
    return cfg


def save_config(cfg: dict[str, Any]) -> Path:
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return CONFIG_FILE


def _merge(base: dict[str, Any], override: dict[str, Any]) -> None:
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v


def ensure_dirs(cfg: dict[str, Any]) -> None:
    for key in ("rom_root", "packages_dir", "backups_dir"):
        Path(cfg[key]).mkdir(parents=True, exist_ok=True)
    for system in cfg.get("systems", []):
        if system != "BIOS":
            (Path(cfg["rom_root"]) / system).mkdir(parents=True, exist_ok=True)
    (Path(cfg["rom_root"]) / "BIOS").mkdir(parents=True, exist_ok=True)
    (BASE_DIR / "logs").mkdir(parents=True, exist_ok=True)
    (BASE_DIR / "web").mkdir(parents=True, exist_ok=True)


def lan_ip(peer_host: str = "8.8.8.8") -> str:
    """Best-effort local LAN IP of this PC (used for PS4 RPI package URLs)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((peer_host, 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def hub_lan_ip(cfg: dict[str, Any]) -> str:
    """LAN IP selected by routing toward the PS4, so RPI can reach the pkg server."""
    ps4_ip = cfg.get("ps4", {}).get("ip", "192.168.1.20")
    return lan_ip(ps4_ip)
