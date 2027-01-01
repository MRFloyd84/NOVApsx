# NovaPSX

NovaPSX is a dedicated PlayStation 1 console shell, primarily for Raspberry Pi 5 with 4 GB RAM and a controller-operated television interface.

**Version 0.25.0 — public source preview, not a certified 1.0 release candidate.** No other console systems are supported or planned.

## Public distribution

This package contains source code, configuration, scripts, documentation and tests. It contains **no BIOS firmware, games or private media**. Original public NOVApsx branding is bundled in [branding/](branding/README.md). Supply your own legally obtained game images and BIOS dumps. Tests use generated synthetic bytes, never executable firmware.

The NovaPSX code is licensed under **GPL-3.0-only**; see [LICENSE](LICENSE), [NOTICE.md](NOTICE.md) and [THIRD_PARTY.md](THIRD_PARTY.md). GPL permits commercial distribution. External emulators and libraries retain their own licenses.

## Features

- PS1 library with CHD, CUE/BIN, ISO, IMG, PBP and M3U; launch BIN tracks through their CUE sheet.
- DuckStation or RetroArch / PCSX-ReARMed, depending on platform availability.
- Regional BIOS identification by known checksums, game profiles, digital/analog controller settings and Multitap configuration where supported by the selected emulator.
- Memory Cards, Savestates, file backups and restore verification; PS1 block/icon inspection.
- Multi-disc grouping, playlists and disc-change controls.
- Controller mapping, Bluetooth tools, recent games, statistics, covers, Game Room, performance management and session logging.
- Automatic PS1 game details, region/serial-aware matching, local gamelist cover import, background cover queue and year sorting. See [game information](docs/GAME_INFORMATION.md).
- German and English menus. Choose **Start → System → Sprache / Language**; the choice persists.

Implementation does not guarantee every game, controller or emulator version works. See [hardware tests](docs/HARDWARE_TESTS.md) and [release notes](docs/RELEASE-v0.21.22.md).

## Desktop preview and software tests

Python 3.11 or newer is required. These commands do not install the console service:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m novapsx --windowed
.venv/bin/python -m unittest discover -s tests -q
.venv/bin/python scripts/check-public-source.py
```

Desktop previews cannot validate Raspberry Pi display timing, wireless latency, Rumble or console focus recovery.

## First-run guide and Raspberry Pi image

Fresh configurations open a nine-page, controller-operated setup guide. Existing profiles do not reopen it on update. The guide includes language, Controller 1, direct Bluetooth pairing, Wi-Fi, optional SSH, regional BIOS, game drives, saves/backups and audio. Wi-Fi and SSH credentials can be entered with a controller-operated on-screen keyboard. SSH requires a personal password entered twice; there is no shared default password. Connections can be reopened from System → Connections. It opens existing settings and only records completion after a successful atomic save. Finishing acknowledges guidance; it does not certify BIOS, storage, controller or hardware readiness.

Reopen using **Start → System → Nova Centre → Setup Guide**. A desktop preview can use `python -m novapsx --windowed --setup`. Do not start a second instance alongside the console service. See [PI_IMAGE.md](docs/PI_IMAGE.md) for the clean image build recipe and release gates. This ZIP contains the recipe, **not a built or boot-tested IMG**.

## Menu software updates

See [Software updates](docs/SOFTWARE_UPDATES.md) for the new update menu and the one-time bootstrap for existing v0.21.22 installations. Runtime updates do not replace the emulator or OS.

## Raspberry Pi installation

Use a 64-bit Debian/Raspberry Pi OS installation. The installer requires networking, downloads packages and, if absent, an ARM64 PCSX-ReARMed nightly build. **It modifies console boot, installs system helpers and replaces the tty1 login with NovaPSX.** Do not run it on your laptop.

Laptop, after downloading the **Source code (zip)** archive from the v0.22.2 release (not the small runtime-update ZIP):

```bash
scp ~/Downloads/NOVApsx-0.22.2.zip pi@PI_IP:/home/pi/
```

Pi; replace the example address/user if yours differs:

```bash
cd /home/pi
unzip -q NOVApsx-0.22.2.zip
cd NOVApsx-0.22.2
sudo bash scripts/install-debian.sh
sudo systemctl status novapsx --no-pager -l
```

The service runs as `novapsx`. Existing configuration and save data under `/home/novapsx` are retained. The installer copies over `/opt/novapsx`; it does not purge private assets left by older installations. The **distributed source archive** is clean, not necessarily an already-used installation directory.

## BIOS and games

RetroArch uses `/home/novapsx/.local/share/novapsx/bios/` by default. DuckStation uses `/home/novapsx/.local/share/duckstation/bios/`. The BIOS page reports detected PAL, NTSC-U and NTSC-J firmware and the active directory. Renaming a file does not make it valid: content hashes must match supported firmware.

Example for installing your own PAL dump on the Pi after copying it into `/home/pi/scph5502.bin`:

```bash
sudo install -d -o novapsx -g novapsx -m 0755 /home/novapsx/.local/share/novapsx/bios
sudo install -o novapsx -g novapsx -m 0644 /home/pi/scph5502.bin /home/novapsx/.local/share/novapsx/bios/scph5502.bin
```

Use the library/storage menu for your existing game drive. Do not format a populated drive. Generated playlists are stored in the NovaPSX data directory; changing a game or playlist name can affect save identity, so preserve existing names and backups.

## Controllers, discs and saves

Assign your intended device to Controller 1 and complete its mapping. A single physical controller must not be assigned to both players. Existing mappings are retained; different connection modes may expose different device identities. The multiplayer check in Controller settings and each game profile previews the configured SDL/udev mappings and reports disconnected or duplicate assignments and game-specific Multitap settings. It does not remap devices or certify gameplay. The button test shows the originating device and configured PlayStation button; hold Circle for 1.2 seconds to exit.

PCSX-ReARMed direct disc selection uses the complete M3U plus RetroArch disc-index state; it does not imply the game can begin at a later story section. Metal Gear Solid Disc 2 can boot its menu, but a new game requests Disc 1. Save compatibility depends on region and game edition. Emulator Savestates are not portable between cores.

Memory Card 2 may be shared depending on emulator settings. Back up before restoring, renaming or transferring cards. UI backups concern whole files. A custom `novapsx-backup.timer` from an existing installation is not created by this public installer; verify it separately. Keep an additional backup on another device: a backup on the game SSD does not protect against SSD failure.

Optional covers may be downloaded. Clean installations include an original public intro, logo, game-start intro and ambient menu loop. Optional separately verified personal media take priority. The source ZIP grants no rights to personal media.

## Development and publication

See [CONTRIBUTING.md](CONTRIBUTING.md), [publication steps](docs/PUBLICATION.md) and [CHANGELOG.md](CHANGELOG.md). The public repository is [MRFloyd84/NOVApsx](https://github.com/MRFloyd84/NOVApsx); GitHub Actions checks code and builds stable runtime updates.

## Quick saves (RetroArch / PCSX-ReARMed)

Select + Square saves, Select + Circle loads the independent quick slot. Normal exit
with Select + Start writes an automatic state. Next launch offers compatible last,
manual and previous states or a normal boot. Memory Cards remain separate.
See [Quick saves / Schnellspeichern](docs/QUICK_SAVES.md) for safeguards, limits
and the short Raspberry Pi test. Native RetroArch .cfg overrides are disabled
only while this feature is active; NovaPSX profiles remain active.

## Game start intro

Independent optional Nova video before launches, including resume. Cross/X skips
it; Menu graphics → Game start intro toggles it. Boot intro and menu logo remain
separate. See [game start intro](docs/GAME_START_INTRO.md) for media installation,
failure handling and hardware checks.


## Optional NOVA Graphics per game (0.25.0)

In the Game Room, open Game Profile and enable **NOVA GRAPHICS** only for
chosen games. The tested Lab runtime is reused; HDMI output, internal
resolution, PGXP, True Color, texture filtering and NOVA Sharp can be changed
individually. Old profiles are opt-out by default, Safe Mode bypasses it,
and save files remain in a separate namespace. Existing matching PCSX-ReARMed
memory cards can be imported safely, with backup and confirmation for occupied targets. See [NOVA_GRAPHICS.md](docs/NOVA_GRAPHICS.md)
for installation, limitations and the hardware test procedure.

**v0.25.0:** NOVA Graphics Manager in Nova Centre checks existing builds and can compile missing components on an ARM64 Pi 5 with explicit confirmation. No separate Lab installation needed. Fresh installer option: `sudo bash scripts/install-debian.sh --with-graphics` (dependencies only). See [NOVA_GRAPHICS.md](docs/NOVA_GRAPHICS.md).
