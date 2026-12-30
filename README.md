# ConsoleForge — Local Console Automation Hub

One hub on your **Windows PC** to install homebrew emulators and sync your own ROM library across:

- **PS4 (GoldHEN)** — Remote Package Installer `:12800` + FTP `:2121`
- **Xbox One (Developer Mode)** — Xbox Device Portal REST API `:11443`
- **Original Xbox (softmod)** — dashboard FTP `:21` with automatic EEPROM backup

Zero pip installs: Python 3.10+ standard library only. Local web dashboard (`127.0.0.1:8500`) + CLI.

> **Legal & safety:** ConsoleForge installs open-source homebrew emulators and syncs **only the games/ROMs/BIOS files you already own and dumped yourself**. It never downloads, hosts, or distributes copyrighted ROMs, ISOs, BIOSes, or console firmware. Keep the dashboard bound to `127.0.0.1` and your consoles on a trusted LAN.

## Quick start (Windows)

1. Clone or download this repo to `C:\ConsoleForge` (or anywhere), then run **`.\setup.bat`** (in PowerShell 5.1, prefix local scripts with `.\`, or double-click the file in Explorer).
   It creates `config.local.json` and your `ROMs\`, `packages\`, `backups\` folders.
2. Edit `config.local.json` with your three console IPs and Xbox Device Portal username/password — or set the IPs right in the dashboard's **Network & Paths** panel (the Xbox password is edited in `config.local.json`).
3. Run **`.\start.bat`** and open **http://127.0.0.1:8500**.

Fresh clone in **PowerShell 5.1** (no `&&` operator):

```powershell
git clone https://github.com/myaiplug/consoleforge.git
cd consoleforge
.\setup.bat
```

CLI equivalents:

```bat
python hub.py init
python hub.py status
python hub.py catalog
python hub.py install ps4 --id ps4-retroarchv
python hub.py sync
python hub.py backup
python hub.py serve
```

## Console setup checklist

### PS4 — GoldHEN
- Have GoldHEN running with **Remote Package Install** open and **in focus** on the TV (port `12800`).
- GoldHEN FTP server is on port `2121` (anonymous login by default).
- One-click catalog installs: ConsoleForge hosts the `.pkg` from your PC on LAN port `8765` with proper **HTTP 206 Range** support (required by RPI), then calls `/api/install` + `/api/start_task`.
- First launch of **RetroArchV**: `Online Updater → Update Core Info Files`, then install the cores you want (or FTP `.prx` cores into `/data/retroarch/cores`).
- Sync puts ROMs in `/data/retroarch/roms/<System>`, BIOS in `/data/retroarch/system`, PSP games also in `/data/March33/games`, and generated `.lpl` playlists in `/data/retroarch/playlists`.

### Xbox One — Developer Mode
- Activate **Xbox Dev Mode**, enable **Xbox Device Portal** in Dev Home, and set a username/password there. Copy those credentials into `config.local.json` under `xbox_one` (`user`, `pass`).
- Portal URL is `https://<xbox-ip>:11443` (self-signed cert handled automatically).
- Catalog offers **RetroArch Xbox One ANGLE (All Cores)** — the Xbox One build, *not* the Series/Mesa build. After install, in Dev Home highlight RetroArch → **View → View details → App type: Game**, then restart.
- VC++ UWP dependencies: place `Microsoft.VCLibs.x64.14.00.appx` in `packages\xbox_one\deps\` if your chosen package requires it (they're uploaded together in the same deploy request).
- ROMs: point `xbox_one.rom_path` at your NTFS external USB drive folder (with UWP read/write permission enabled) or your Dev Mode storage path. `sync` copies your library there and writes `.lpl` playlists.
- Note: while in Developer Mode, retail Xbox games/apps do not run; leave Dev Mode to return to normal (uncheck "Delete side loaded games and apps" if you want to keep emulators).

### Original Xbox — softmod
- Dashboard FTP server running on port `21` (usually `xbox` / `xbox`).
- **Automatic safety step:** before any HDD sync, ConsoleForge downloads `E:\Backups\EEPROM` (or `E:\EEPROM`) into `backups\og_xbox\<timestamp>\EEPROM`. If the backup cannot be found, sync is **aborted** so you never lose your HDD key.
- **Install emulators:** drop a homebrew ZIP or folder containing `default.xbe` into `packages\og_xbox\`, then click **Install** in the catalog panel (`ogxbox-local`) or run `python hub.py install og_xbox --file "<path>"`. It verifies `default.xbe` and uploads to `E:\Emulators\<name>` or `E:\Apps\<name>`.
- **ROM folders** are mapped in `og_xbox.emulator_map` (e.g. `SNES → Emulators/Snes9x/roms`). Adjust those paths to match the emulators you actually installed; UnleashX / XBMC4Gamers pick them up from the standard `E:\Emulators` layout.

## Your ROM library layout

Put **your own dumps** under `ROMs\` using standard system folder names:

```
ROMs\
  NES\       SNES\      GB\       GBC\      GBA\      N64\
  Genesis\   PS1\       PSP\      Arcade\   Dreamcast\
  BIOS\      (user-supplied BIOS files only)
```

`sync` compares file sizes and skips unchanged files, so re-syncing is fast. RetroArch `.lpl` playlists are auto-generated with core filenames matched from the cores actually found on each console.

## Local package installs (offline / custom builds)

| Console | Drop into | Accepted |
|---|---|---|
| PS4 | `packages\ps4\` | `.pkg` |
| Xbox One | `packages\xbox_one\` (+ `deps\` for VCLibs) | `.appx`, `.msixbundle`, `.zip` |
| OG Xbox | `packages\og_xbox\` | `.zip` or folder with `default.xbe` |

Click **Install** next to any detected local package in the dashboard, or run `python hub.py install <console>` (auto-picks the newest staged file).

## CLI reference

| Command | Description |
|---|---|
| `hub.py init` | Create config + library folders |
| `hub.py status` | Ping all 3 consoles, show library & staged packages |
| `hub.py catalog` | List curated homebrew packages |
| `hub.py install <console> --id <id>` | Download + install a catalog package |
| `hub.py install <console> --file <path>` | Install a local package |
| `hub.py sync [console]` | Sync ROMs, BIOS, playlists |
| `hub.py playlists [console]` | Regenerate `.lpl` playlists locally |
| `hub.py backup` | Back up OG Xbox EEPROM |
| `hub.py serve` | Start local web dashboard |

## Troubleshooting

- **PS4 install never starts** → make sure GoldHEN's *Remote Package Install* app is the active app on the TV (it suspends in background) and Windows Firewall allows inbound TCP `8765` on your LAN profile.
- **PS4 RPI rejects the package URL** → verify `curl -I -H "Range: bytes=0-15" http://<PC-IP>:8765/<pkg>` returns `206 Partial Content`.
- **Xbox Device Portal 401 / 403** → re-check `user`/`pass` in `config.local.json`; the hub fetches the CSRF token automatically.
- **Xbox install fails with missing framework** → put the matching `Microsoft.VCLibs.x64.14.00.appx` in `packages\xbox_one\deps\`.
- **OG Xbox sync aborted** → back up `E:\Backups\EEPROM` manually first, or verify FTP credentials; never disable `backup_eeprom` unless you already have that backup.
- **Consoles show offline** → all three must be on the same LAN subnet as the PC; edit IPs in the dashboard or `config.local.json`.

License: MIT.
