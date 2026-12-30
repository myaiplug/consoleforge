#!/usr/bin/env python3
"""ConsoleForge CLI -- local emulator + ROM automation hub for PS4, Xbox One, OG Xbox."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from adapters import og_xbox, ps4
from core import catalog, config, jobs, tasks
from core.log import info, ok, warn


def cmd_init(args: argparse.Namespace) -> int:
    cfg = config.default_config()
    config.ensure_dirs(cfg)
    if not config.CONFIG_FILE.exists():
        config.save_config(cfg)
        ok(f"Created {config.CONFIG_FILE} -- edit IPs / credentials there")
    else:
        ok(f"Config already exists: {config.CONFIG_FILE}")
    ok("Library folders ready:")
    for system in cfg["systems"]:
        print(f"   - {Path(cfg['rom_root']) / system}")
    print(f"   - {Path(cfg['packages_dir']) / 'ps4'}")
    print(f"   - {Path(cfg['packages_dir']) / 'xbox_one'}")
    print(f"   - {Path(cfg['packages_dir']) / 'og_xbox'}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    cfg = config.load_config()
    st = tasks.status(cfg)
    print("\n=== Consoles ===")
    for c in st["consoles"]:
        if c["console"] == "ps4":
            print(f"  PS4        {c['ip']:15} RPI(12800): {'ONLINE' if c['rpi_12800'] else 'offline':7} "
                  f"FTP(2121): {'ONLINE' if c['ftp_2121'] else 'offline'}")
        elif c["console"] == "xbox_one":
            extra = f"apps={c.get('installed_apps', '?')} retroarch={c.get('retroarch_installed', '?')}" if c["portal_11443"] else c.get("auth_error", "")
            print(f"  Xbox One   {c['ip']:15} Portal(11443): {'ONLINE' if c['portal_11443'] else 'offline':7} {extra}")
        else:
            print(f"  OG Xbox    {c['ip']:15} FTP(21): {'ONLINE' if c['ftp_21'] else 'offline':7} {c.get('error', '')}")
    print("\n=== Your ROM library (user-supplied) ===")
    total = 0
    for system, info_dict in st["library"].items():
        if info_dict["count"]:
            print(f"  {system:12} {info_dict['count']:4} files   {info_dict['mb']:8.1f} MB")
            total += info_dict["count"]
    print(f"  TOTAL: {total} files")
    print(f"\nLocal packages waiting: {st['local_packages']}")
    print(f"Catalog entries: {st['catalog_size']}")
    return 0


def cmd_catalog(args: argparse.Namespace) -> int:
    for e in catalog.load_catalog():
        print(f"[{e['console']:9}] {e['id']:30} {e['name']}")
        print(f"             {e.get('notes', '')}")
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    cfg = config.load_config()
    config.ensure_dirs(cfg)
    server = ps4.PackageServer(Path(cfg["packages_dir"]) / "ps4",
                               int(cfg["pkg_server_port"]), cfg["ps4"]["ip"])
    if args.file:
        result = tasks.install_local(cfg, args.console, Path(args.file), server)
    elif args.id:
        result = tasks.install_catalog(cfg, args.id, server)
    else:
        # Auto-pick the latest locally staged package for that console
        found = catalog.find_local_packages(Path(cfg["packages_dir"]), args.console)
        if not found:
            warn(f"No local package in {Path(cfg['packages_dir']) / args.console}; use --id <catalog-id> or --file")
            return 1
        info(f"Installing local package: {found[-1]}")
        result = tasks.install_local(cfg, args.console, found[-1], server)
    print(json.dumps(result, indent=2, default=str))
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    cfg = config.load_config()
    config.ensure_dirs(cfg)
    consoles = [args.console] if args.console else ["ps4", "xbox_one", "og_xbox"]
    for console in consoles:
        info(f"Syncing {console} ...")
        result = tasks.sync_console(cfg, console)
        print(f"  {console}: {json.dumps(result, default=str)[:600]}")
    return 0


def cmd_playlists(args: argparse.Namespace) -> int:
    cfg = config.load_config()
    consoles = [args.console] if args.console else ["ps4", "xbox_one", "og_xbox"]
    for console in consoles:
        files = tasks.generate_playlists(cfg, console)
        print(f"  {console}: {len(files)} playlists written")
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    cfg = config.load_config()
    config.ensure_dirs(cfg)
    dest = og_xbox.backup_eeprom(cfg)
    return 0 if dest else 1


def cmd_serve(args: argparse.Namespace) -> int:
    from web.dashboard import run_server
    cfg = config.load_config()
    config.ensure_dirs(cfg)
    return run_server(cfg)


def main() -> int:
    parser = argparse.ArgumentParser(prog="hub.py", description="ConsoleForge local console automation hub")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="Create config.local.json and ROM library folders").set_defaults(func=cmd_init)
    sub.add_parser("status", help="Check all 3 consoles and show ROM library").set_defaults(func=cmd_status)
    sub.add_parser("catalog", help="List available homebrew emulator packages").set_defaults(func=cmd_catalog)

    p = sub.add_parser("install", help="Install an emulator package on a console")
    p.add_argument("console", choices=["ps4", "xbox_one", "og_xbox"])
    p.add_argument("--id", help="Catalog entry id (see: hub.py catalog)")
    p.add_argument("--file", help="Local .pkg / .appx / .zip / folder path")
    p.set_defaults(func=cmd_install)

    p = sub.add_parser("sync", help="Sync your ROM library and playlists")
    p.add_argument("console", nargs="?", choices=["ps4", "xbox_one", "og_xbox"])
    p.set_defaults(func=cmd_sync)

    p = sub.add_parser("playlists", help="Generate RetroArch .lpl playlists")
    p.add_argument("console", nargs="?", choices=["ps4", "xbox_one", "og_xbox"])
    p.set_defaults(func=cmd_playlists)

    sub.add_parser("backup", help="Back up original Xbox EEPROM before HDD changes").set_defaults(func=cmd_backup)
    sub.add_parser("serve", help="Start the local web dashboard").set_defaults(func=cmd_serve)

    args = parser.parse_args()
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        warn(str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
