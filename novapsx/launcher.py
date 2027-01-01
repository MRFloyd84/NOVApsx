# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import hashlib
import json
import math
import re
import os
import platform
import shutil
import signal
import select
import subprocess
import time
import logging
import sys
import fcntl
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from . import graphics, graphics_cards
from .multidisc import prepare_initial_disc, prepare_playlist_card
from .quickstates import QuickStateSession, QuickStateError, supported as quickstates_supported
from .ps1 import (
    PS1MediaError,
    normalize_controller_type,
    normalize_memory_card_mode,
    protect_memory_card_files,
    select_ps1_bios,
    validate_ps1_media,
)


class LaunchError(RuntimeError):
    pass


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BUNDLED_BIOS_SHA256 = {
    "scph1001.bin": "71af94d1e47a68c11e8fdb9f8368040601514a42a5a399cda48c7d3bff1e99d3",
}


@dataclass(frozen=True)
class EmulatorSpec:
    name: str
    frontend: str | None
    core_path: Path | None
    custom_template: tuple[str, ...] = ()

    @property
    def description(self) -> str:
        if self.custom_template:
            return "Benutzerdefinierter Emulator"
        if self.name == "duckstation":
            return "DuckStation"
        if self.core_path:
            return _friendly_core_name(self.core_path.name)
        return self.name


ARM_CORE_NAMES = (
    "pcsx_rearmed_libretro.so",
    "swanstation_libretro.so",
    "mednafen_psx_hw_libretro.so",
    "mednafen_psx_libretro.so",
    "duckstation_libretro.so",
)

DESKTOP_CORE_NAMES = (
    "swanstation_libretro.so",
    "mednafen_psx_hw_libretro.so",
    "mednafen_psx_libretro.so",
    "duckstation_libretro.so",
    "pcsx_rearmed_libretro.so",
)


DUCKSTATION_EXECUTABLE_NAMES = (
    "duckstation-qt",
    "duckstation",
    "duckstation-novapsx",
    "DuckStation-x64.AppImage",
    "DuckStation-arm64.AppImage",
    "DuckStation-arm32.AppImage",
)


def _friendly_core_name(filename: str) -> str:
    names = {
        "pcsx_rearmed_libretro.so": "PCSX-ReARMed",
        "swanstation_libretro.so": "SwanStation",
        "mednafen_psx_hw_libretro.so": "Beetle PSX HW",
        "mednafen_psx_libretro.so": "Beetle PSX",
        "duckstation_libretro.so": "DuckStation",
    }
    return names.get(filename, filename)


def core_search_directories(home: Path, extra: Iterable[str] = ()) -> list[Path]:
    raw = [
        *(Path(item).expanduser() for item in extra),
        home / ".config" / "retroarch" / "cores",
        home / ".var" / "app" / "org.libretro.RetroArch" / "config" / "retroarch" / "cores",
        Path("/usr/lib/libretro"),
        Path("/usr/lib64/libretro"),
        Path("/usr/local/lib/libretro"),
        Path("/usr/lib/aarch64-linux-gnu/libretro"),
        Path("/usr/lib/arm-linux-gnueabihf/libretro"),
        Path("/opt/retropie/libretrocores/lr-pcsx-rearmed"),
    ]
    result: list[Path] = []
    seen: set[Path] = set()
    for directory in raw:
        normalized = directory.expanduser()
        if normalized not in seen:
            result.append(normalized)
            seen.add(normalized)
    return result


def build_command(template: Iterable[str], game_path: Path) -> list[str]:
    parts = list(template)
    if not parts:
        raise LaunchError("Kein Emulator-Befehl konfiguriert.")
    if not any("{game}" in part for part in parts):
        raise LaunchError("Im Emulator-Befehl fehlt der Platzhalter {game}.")
    return [part.replace("{game}", str(game_path)) for part in parts]


def _detect_duckstation(
    settings: Mapping[str, object],
    home: Path,
    which: Callable[[str], str | None],
) -> str | None:
    configured = str(settings.get("duckstation_path") or "").strip()
    if configured:
        candidate = Path(configured).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        raise LaunchError(f"DuckStation wurde nicht gefunden oder ist nicht ausführbar: {candidate}")

    for name in DUCKSTATION_EXECUTABLE_NAMES:
        detected = which(name)
        if detected:
            return detected

    common_paths = (
        home / ".local" / "bin" / "DuckStation-x64.AppImage",
        home / ".local" / "bin" / "DuckStation-arm64.AppImage",
        home / ".local" / "bin" / "DuckStation-arm32.AppImage",
        home / "Applications" / "DuckStation-x64.AppImage",
        home / "Applications" / "DuckStation-arm64.AppImage",
        home / "Downloads" / "DuckStation-x64.AppImage",
        home / "Downloads" / "DuckStation-arm64.AppImage",
    )
    return next(
        (str(path) for path in common_paths if path.is_file() and os.access(path, os.X_OK)),
        None,
    )


def detect_emulator(
    settings: Mapping[str, object],
    *,
    which: Callable[[str], str | None] = shutil.which,
    home: Path | None = None,
    machine: str | None = None,
) -> EmulatorSpec:
    if graphics.enabled(settings):
        try:
            frontend, core = graphics.resolve_runtime(home or Path.home())
        except graphics.GraphicsError as exc:
            raise LaunchError(str(exc)) from exc
        return EmulatorSpec("retroarch", str(frontend), core)
    custom = tuple(str(part) for part in settings.get("command", []) or [])
    if custom:
        build_command(custom, Path("/tmp/novapsx-probe.chd"))
        return EmulatorSpec("custom", None, None, custom)

    selected_home = home or Path.home()
    architecture = (machine or platform.machine()).casefold()
    backend = str(settings.get("backend") or "auto").strip().casefold()
    if backend not in {"auto", "duckstation", "retroarch"}:
        raise LaunchError(f"Unbekanntes Emulator-Backend: {backend}")

    # Desktop Linux prefers DuckStation. ARM/Pi keeps RetroArch with
    # PCSX-ReARMed as the robust deployment default.
    arm = architecture in {"aarch64", "arm64", "armv7l", "armv8l"}
    if backend == "duckstation" or (backend == "auto" and not arm):
        duckstation = _detect_duckstation(settings, selected_home, which)
        if duckstation:
            return EmulatorSpec("duckstation", duckstation, None)
        if backend == "duckstation":
            raise LaunchError(
                "DuckStation wurde nicht gefunden. Bitte scripts/install-duckstation-cachyos.sh ausführen."
            )

    frontend_setting = str(settings.get("frontend") or "auto")
    if frontend_setting == "auto":
        frontend = which("retroarch")
    elif "/" in frontend_setting:
        candidate = Path(frontend_setting).expanduser()
        frontend = str(candidate) if candidate.is_file() else None
    else:
        frontend = which(frontend_setting)
    if not frontend:
        raise LaunchError("RetroArch wurde nicht gefunden.")

    search_dirs = core_search_directories(
        selected_home,
        [str(item) for item in settings.get("core_search_paths", []) or []],
    )
    core_setting = str(settings.get("core") or "auto")
    core_path: Path | None = None
    if core_setting != "auto":
        explicit = Path(core_setting).expanduser()
        candidates = [explicit] if explicit.is_absolute() else [directory / explicit for directory in search_dirs]
        core_path = next((path for path in candidates if path.is_file()), None)
        if core_path is None:
            raise LaunchError(f"Konfigurierter PS1-Core wurde nicht gefunden: {core_setting}")
    else:
        core_names = (
            ARM_CORE_NAMES
            if architecture in {"aarch64", "arm64", "armv7l", "armv8l"}
            else DESKTOP_CORE_NAMES
        )
        for core_name in core_names:
            core_path = next(
                (directory / core_name for directory in search_dirs if (directory / core_name).is_file()),
                None,
            )
            if core_path:
                break
    if core_path is None:
        raise LaunchError("Kein unterstützter PS1-Core wurde gefunden.")
    return EmulatorSpec("retroarch", frontend, core_path)


def _quoted_config_value(path: Path) -> str:
    return str(path).replace("\\", "\\\\").replace('"', '\\"')


def find_shader(name: str) -> Path | None:
    if not name or name == "none":
        return None
    filenames = {
        "crt-pi": ("crt-pi.glslp", "crt-pi.slangp"),
    }.get(name, ())
    roots = (
        Path("/usr/share/libretro/shaders"),
        Path("/usr/share/retroarch/shaders"),
        Path.home() / ".config" / "retroarch" / "shaders",
    )
    for root in roots:
        for filename in filenames:
            try:
                match = next(root.rglob(filename), None) if root.is_dir() else None
            except OSError:
                match = None
            if match is not None:
                return match
    return None


def retroarch_playstation_bindings(
    layout: Mapping[str, object], player: int = 1
) -> list[str]:
    if not bool(layout.get("enabled", False)):
        return []
    if player not in {1, 2, 3, 4}:
        raise ValueError("NovaPSX unterstützt Spieler 1 bis 4.")
    player_prefix = f"input_player{player}"
    button_bindings = {
        "cross_button": f"{player_prefix}_b_btn",
        "circle_button": f"{player_prefix}_a_btn",
        "square_button": f"{player_prefix}_y_btn",
        "triangle_button": f"{player_prefix}_x_btn",
        "l1_button": f"{player_prefix}_l_btn",
        "r1_button": f"{player_prefix}_r_btn",
        "l2_button": f"{player_prefix}_l2_btn",
        "r2_button": f"{player_prefix}_r2_btn",
        "select_button": f"{player_prefix}_select_btn",
        "start_button": f"{player_prefix}_start_btn",
        "l3_button": f"{player_prefix}_l3_btn",
        "r3_button": f"{player_prefix}_r3_btn",
    }
    lines = [
        f'{player_prefix}_joypad_index = "{int(layout.get("player_index", player - 1))}"'
    ]
    for source, target in button_bindings.items():
        if source in layout:
            lines.append(f'{target} = "{int(layout[source])}"')

    for trigger in ("l2", "r2"):
        axis = str(layout.get(f"{trigger}_axis", ""))
        if re.fullmatch(r"[+-]\d+", axis):
            lines.append(f'{player_prefix}_{trigger}_axis = "{axis}"')

    if "dpad_x_axis" in layout and "dpad_y_axis" in layout:
        x_axis = int(layout["dpad_x_axis"])
        y_axis = int(layout["dpad_y_axis"])
        lines.extend(
            (
                f'{player_prefix}_left_axis = "-{x_axis}"',
                f'{player_prefix}_right_axis = "+{x_axis}"',
                f'{player_prefix}_up_axis = "-{y_axis}"',
                f'{player_prefix}_down_axis = "+{y_axis}"',
            )
        )

    for prefix, x_key, y_key in (
        ("l", "left_x_axis", "left_y_axis"),
        ("r", "right_x_axis", "right_y_axis"),
    ):
        if x_key not in layout or y_key not in layout:
            continue
        x_axis = int(layout[x_key])
        y_axis = int(layout[y_key])
        lines.extend(
            (
                f'{player_prefix}_{prefix}_x_minus_axis = "-{x_axis}"',
                f'{player_prefix}_{prefix}_x_plus_axis = "+{x_axis}"',
                f'{player_prefix}_{prefix}_y_minus_axis = "-{y_axis}"',
                f'{player_prefix}_{prefix}_y_plus_axis = "+{y_axis}"',
            )
        )
    return lines


def retroarch_autoconfig_profile(
    layout: Mapping[str, object],
    joypad_driver: str,
    hotkey: Mapping[str, object],
) -> list[str]:
    """Build a per-device RetroArch profile for controllers without a distro profile."""
    device_name = str(layout.get("device_name") or "").strip()
    if not bool(layout.get("enabled", False)) or not device_name:
        return []

    lines = [
        f'input_device = "{device_name.replace(chr(34), "")}"',
        f'input_driver = "{joypad_driver}"',
    ]
    for key in ("vendor_id", "product_id"):
        if key in layout:
            lines.append(f'input_{key} = "{int(layout[key])}"')

    button_bindings = {
        "cross_button": "input_b_btn",
        "circle_button": "input_a_btn",
        "square_button": "input_y_btn",
        "triangle_button": "input_x_btn",
        "l1_button": "input_l_btn",
        "r1_button": "input_r_btn",
        "l2_button": "input_l2_btn",
        "r2_button": "input_r2_btn",
        "select_button": "input_select_btn",
        "start_button": "input_start_btn",
        "l3_button": "input_l3_btn",
        "r3_button": "input_r3_btn",
    }
    for source, target in button_bindings.items():
        if source in layout:
            lines.append(f'{target} = "{int(layout[source])}"')

    for trigger in ("l2", "r2"):
        axis = str(layout.get(f"{trigger}_axis", ""))
        if re.fullmatch(r"[+-]\d+", axis):
            lines.append(f'input_{trigger}_axis = "{axis}"')

    if "dpad_hat" in layout:
        hat = int(layout["dpad_hat"])
        lines.extend(
            (
                f'input_left_btn = "h{hat}left"',
                f'input_right_btn = "h{hat}right"',
                f'input_up_btn = "h{hat}up"',
                f'input_down_btn = "h{hat}down"',
            )
        )
    elif "dpad_x_axis" in layout and "dpad_y_axis" in layout:
        x_axis = int(layout["dpad_x_axis"])
        y_axis = int(layout["dpad_y_axis"])
        lines.extend(
            (
                f'input_left_axis = "-{x_axis}"',
                f'input_right_axis = "+{x_axis}"',
                f'input_up_axis = "-{y_axis}"',
                f'input_down_axis = "+{y_axis}"',
            )
        )

    for prefix, x_key, y_key in (
        ("l", "left_x_axis", "left_y_axis"),
        ("r", "right_x_axis", "right_y_axis"),
    ):
        if x_key not in layout or y_key not in layout:
            continue
        x_axis = int(layout[x_key])
        y_axis = int(layout[y_key])
        lines.extend(
            (
                f'input_{prefix}_x_minus_axis = "-{x_axis}"',
                f'input_{prefix}_x_plus_axis = "+{x_axis}"',
                f'input_{prefix}_y_minus_axis = "-{y_axis}"',
                f'input_{prefix}_y_plus_axis = "+{y_axis}"',
            )
        )

    lines.extend(
        (
            f'input_enable_hotkey_btn = "{int(hotkey.get("enable_button", 8))}"',
            f'input_exit_emulator_btn = "{int(hotkey.get("exit_button", 9))}"',
        )
    )
    return lines


def retroarch_udev_layout(layout: Mapping[str, object], joypad_driver: str) -> dict[str, object]:
    """Translate the measured 8BitDo receiver layout for RetroArch's udev input.

    Nova's pygame wizard reads SDL button numbers, while RetroArch's udev
    backend reads evdev. The receiver's joystick axes 6/7 represent a D-pad
    hat to udev. Only the selected device name is translated; Nova's saved
    SDL layout remains unchanged for the menu.
    """
    result = dict(layout)
    if (
        joypad_driver != "udev"
        or result.get("device_name") != "8BitDo Ultimate Wireless / Pro 2 Wired Controller"
    ):
        return result

    result.pop("l2_button", None)
    result.pop("r2_button", None)
    result.update({
        "cross_button": 0,
        "circle_button": 1,
        "square_button": 2,
        "triangle_button": 3,
        "l1_button": 4,
        "r1_button": 5,
        "l2_axis": "+2",
        "r2_axis": "+5",
        "select_button": 6,
        "start_button": 7,
        "dpad_hat": 0,
        "left_x_axis": 0,
        "left_y_axis": 1,
        "right_x_axis": 3,
        "right_y_axis": 4,
        "l3_button": 9,
        "r3_button": 10,
    })
    result.pop("dpad_x_axis", None)
    result.pop("dpad_y_axis", None)
    return result


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def stage_bundled_bios(data_root: Path, source_dir: Path | None = None) -> list[Path]:
    source = source_dir or PROJECT_ROOT / "private" / "bios"
    target_dir = data_root / "bios"
    target_dir.mkdir(parents=True, exist_ok=True)
    staged: list[Path] = []
    for filename, expected_hash in BUNDLED_BIOS_SHA256.items():
        bundled = source / filename
        if not bundled.is_file():
            continue
        if file_sha256(bundled) != expected_hash:
            raise LaunchError(f"Mitgeliefertes BIOS ist beschädigt: {filename}")
        target = target_dir / filename
        if target.exists():
            if file_sha256(target) != expected_hash:
                raise LaunchError(
                    f"Vorhandenes {filename} hat eine unerwartete Prüfsumme; es wurde nicht überschrieben."
                )
            staged.append(target)
            continue
        temporary = target.with_suffix(".tmp")
        shutil.copyfile(bundled, temporary)
        temporary.replace(target)
        staged.append(target)
    return staged


def novapsx_data_root(settings: Mapping[str, object], home: Path | None = None) -> Path:
    selected_home = home or Path.home()
    configured = str(settings.get("data_root") or "").strip()
    return Path(configured).expanduser() if configured else selected_home / ".local" / "share" / "novapsx"


def bios_compatibility_warning(
    settings: Mapping[str, object],
    emulator_name: str,
    home: Path | None = None,
) -> str:
    selected_home = home or Path.home()
    data_root = (
        selected_home / ".local" / "share" / "duckstation"
        if emulator_name == "duckstation"
        else novapsx_data_root(settings, selected_home)
    )
    selection = select_ps1_bios(data_root / "bios", str(settings.get("ps1_region") or "auto"))
    if not selection.warning:
        return ""
    if graphics.enabled(settings):
        if not selection.available:
            return "NOVA Graphics benötigt ein lokales originales PS1-BIOS."
        return selection.warning
    if emulator_name == "retroarch" and selection.available:
        return selection.warning + " PCSX-ReARMed nutzt ersatzweise ein anderes originales PS1-BIOS."
    return selection.warning


def ps1_emulator_warnings(settings: Mapping[str, object], emulator_name: str) -> tuple[str, ...]:
    """Describe real backend limitations instead of silently pretending support."""
    warnings: list[str] = []
    if emulator_name == "retroarch" and graphics.enabled(settings):
        # The Lab uses its own core/card namespace; no cross-core state/card migration.
        return ()
    if emulator_name == "retroarch":
        card1 = normalize_memory_card_mode(settings.get("memory_card_1"), slot=1)
        card2 = normalize_memory_card_mode(settings.get("memory_card_2"), slot=2)
        if card1 != "per_game":
            warnings.append("PCSX-ReARMed führt Memory Card 1 immer pro Spiel.")
        if card2 == "per_game":
            warnings.append("PCSX-ReARMed kann Memory Card 2 nur gemeinsam für alle Spiele führen.")
    elif emulator_name == "duckstation":
        assignment_values: list[int] = []
        for player in range(1, 5):
            try:
                assignment_values.append(int(settings.get(f"controller_port_p{player}", player) or player))
            except (TypeError, ValueError):
                assignment_values.append(player)
        assignments = tuple(assignment_values)
        if assignments != (1, 2, 3, 4):
            warnings.append(
                "DuckStation behält seine eigenen physischen Controller-Zuordnungen; "
                "die Nova-Zuordnung gilt nur für RetroArch."
            )
    return tuple(warnings)


def prepare_bios_check(
    settings: Mapping[str, object],
    emulator_name: str,
    home: Path | None = None,
) -> str:
    """Stage Nova's verified BIOS, then assess the selected game's region."""
    selected_home = home or Path.home()
    data_root = (
        selected_home / ".local" / "share" / "duckstation"
        if emulator_name == "duckstation"
        else novapsx_data_root(settings, selected_home)
    )
    if bool(settings.get("install_bundled_bios", True)):
        stage_bundled_bios(data_root)
    warnings = [
        bios_compatibility_warning(settings, emulator_name, selected_home),
        *ps1_emulator_warnings(settings, emulator_name),
    ]
    return " ".join(warning for warning in warnings if warning)


def prepare_runtime_config(settings: Mapping[str, object], home: Path | None = None) -> Path:
    selected_home = home or Path.home()
    nova_graphics = graphics.enabled(settings)
    if nova_graphics:
        settings = graphics.launch_settings(settings)
    data_root = novapsx_data_root(settings, selected_home)
    config_root = selected_home / ".config" / "novapsx"
    directories = {
        "savefile_directory": data_root / "saves",
        "savestate_directory": data_root / "states",
        "screenshot_directory": data_root / "screenshots",
        "system_directory": data_root / "bios",
    }
    config_root.mkdir(parents=True, exist_ok=True)
    for directory in directories.values():
        directory.mkdir(parents=True, exist_ok=True)
    if bool(settings.get("install_bundled_bios", True)):
        stage_bundled_bios(data_root)

    if settings.get("_quick_state_directory"):
        directories["savestate_directory"] = Path(str(settings["_quick_state_directory"]))
        directories["savestate_directory"].mkdir(parents=True, exist_ok=True)

    hotkey = settings.get("exit_hotkey") or {}
    if not isinstance(hotkey, Mapping):
        hotkey = {}
    joypad_driver = str(settings.get("joypad_driver") or "udev")
    player_layouts = tuple(
        (player, retroarch_udev_layout(layout, joypad_driver) if isinstance(layout, Mapping) else {})
        for player, key in (
            (1, "playstation_layout"),
            (2, "player2_layout"),
            (3, "player3_layout"),
            (4, "player4_layout"),
        )
        for layout in (settings.get(key) or {},)
    )
    original_p1 = settings.get("playstation_layout") or {}
    translated_p1 = player_layouts[0][1]
    if (
        isinstance(original_p1, Mapping)
        and original_p1.get("device_name") == "8BitDo Ultimate Wireless / Pro 2 Wired Controller"
        and translated_p1.get("select_button") == 6
        and translated_p1.get("start_button") == 7
        and "select_button" in original_p1
        and "start_button" in original_p1
        and int(hotkey.get("enable_button", 8)) == int(original_p1["select_button"])
        and int(hotkey.get("exit_button", 9)) == int(original_p1["start_button"])
    ):
        enable_button, exit_button = 6, 7
    else:
        enable_button = int(hotkey.get("enable_button", 8))
        exit_button = int(hotkey.get("exit_button", 9))
    runtime_hotkey = {**hotkey, "enable_button": enable_button, "exit_button": exit_button}
    audio_driver = str(settings.get("audio_driver") or "alsa")
    audio_device = str(settings.get("audio_device") or "plughw:0,0")
    input_driver = str(settings.get("input_driver") or "udev")
    video_smooth = "true" if bool(settings.get("video_smooth", False)) else "false"
    video_vsync = "true" if bool(settings.get("video_vsync", True)) else "false"
    video_scale_integer = "true" if bool(settings.get("video_scale_integer", False)) else "false"
    input_poll_type = "2" if bool(settings.get("low_latency", False)) else "1"
    runahead_frames = max(0, min(2, int(settings.get("runahead_frames", 0))))
    game_volume = max(0, min(100, int(settings.get("game_volume", 100))))
    audio_db = -80.0 if game_volume == 0 else max(-80.0, 20.0 * math.log10(game_volume / 100.0))
    shader = find_shader(str(settings.get("shader") or "none"))
    live_performance = bool(settings.get("live_performance", True))
    output_width = max(640, int(settings.get("output_width", 0) or 0))
    output_height = max(480, int(settings.get("output_height", 0) or 0))
    output_refresh = max(30.0, min(240.0, float(settings.get("output_refresh_hz", 60.0))))
    audio_latency = max(32, min(256, int(settings.get("audio_latency_ms", 64))))
    controller_types = tuple(
        normalize_controller_type(
            settings.get(f"controller_type_p{player}", settings.get("controller_type", "digital"))
        )
        for player in range(1, 5)
    )
    active_players = settings.get("_controller_active_players")
    libretro_devices = tuple(
        0 if active_players is not None and player not in active_players
        else (1 if kind == "digital" else 5)
        for player, kind in enumerate(controller_types, start=1)
    )
    vibration_enabled = bool(settings.get("vibration", True)) and any(
        kind == "dualshock" for kind in controller_types
    )
    disc_layout = next(
        (layout for player, layout in player_layouts if player == 1 and isinstance(layout, Mapping)),
        {},
    )
    lines = [
        'config_save_on_exit = "false"',
        'sort_savefiles_enable = "true"',
        'sort_savefiles_by_content_enable = "false"',
        'savefiles_in_content_dir = "false"',
        'video_fullscreen = "true"',
        'video_windowed_fullscreen = "true"',
        'pause_nonactive = "false"',
        f'video_smooth = "{video_smooth}"',
        f'video_vsync = "{video_vsync}"',
        f'video_scale_integer = "{video_scale_integer}"',
        f'input_poll_type_behavior = "{input_poll_type}"',
        f'run_ahead_enabled = "{"true" if runahead_frames else "false"}"',
        f'run_ahead_frames = "{runahead_frames}"',
        f'audio_volume = "{audio_db:.2f}"',
        f'audio_driver = "{audio_driver}"',
        f'audio_device = "{audio_device}"',
        f'audio_latency = "{audio_latency}"',
        'audio_sync = "true"',
        f'input_driver = "{input_driver}"',
        f'input_joypad_driver = "{joypad_driver}"',
        'input_autodetect_enable = "true"',
        f'input_libretro_device_p1 = "{libretro_devices[0]}"',
        f'input_libretro_device_p2 = "{libretro_devices[1]}"',
        f'input_libretro_device_p3 = "{libretro_devices[2]}"',
        f'input_libretro_device_p4 = "{libretro_devices[3]}"',
        f'input_rumble_gain = "{100 if vibration_enabled else 0}"',
        'input_exit_emulator = "escape"',
        f'input_enable_hotkey_btn = "{enable_button}"',
        f'input_exit_emulator_btn = "{exit_button}"',
        'menu_enable_widgets = "true"',
        'notification_show_autoconfig = "false"',
        'notification_show_fast_forward = "false"',
        'notification_show_disk_control = "true"',
        'video_font_enable = "true"',
        f'fps_show = "{"true" if live_performance else "false"}"',
        'fps_update_interval = "30"',
        'memory_show = "false"',
        'block_sram_overwrite = "true"',
        'autosave_interval = "10"',
    ]
    if settings.get("output_width") and settings.get("output_height"):
        lines.extend(
            (
                f'video_fullscreen_x = "{output_width}"',
                f'video_fullscreen_y = "{output_height}"',
                f'video_refresh_rate = "{output_refresh:.3f}"',
            )
        )
    # The Nova overlay is RetroArch's own KMS-safe OSD. Select remains the
    # modifier: L1/R1 selects the previous/next disc, Triangle opens/closes
    # the virtual tray, and Start exits back to NovaPSX.
    if bool(disc_layout.get("enabled", False)):
        if "l1_button" in disc_layout:
            lines.append(f'input_disk_prev_btn = "{int(disc_layout["l1_button"])}"')
        if "r1_button" in disc_layout:
            lines.append(f'input_disk_next_btn = "{int(disc_layout["r1_button"])}"')
        if "triangle_button" in disc_layout:
            lines.append(
                f'input_disk_eject_toggle_btn = "{int(disc_layout["triangle_button"])}"'
            )
    if settings.get("_quick_state_directory"):
        lines.extend((
            # PCSX-ReARMed is selected/verified by the Nova session above.
            # Minimal Pi installs may have no .info, which otherwise rejects
            # saving before the core's real serialize function is called.
            'core_info_savestate_bypass = "true"',
            'auto_overrides_enable = "false"',
            'savestate_auto_save = "true"',
            f'savestate_auto_load = "{"true" if settings.get("_quick_auto_load") else "false"}"',
            'savestate_auto_index = "false"',
            'savestate_file_compression = "false"',
            'savestate_thumbnail_enable = "false"',
            'sort_savestates_enable = "false"',
            'sort_savestates_by_content_enable = "false"',
            'savestates_in_content_dir = "false"',
            'state_slot = "0"',
            'notification_show_save_state = "true"',
            'input_state_slot_increase = "nul"',
            'input_state_slot_decrease = "nul"',
            'input_state_slot_increase_btn = "nul"',
            'input_state_slot_decrease_btn = "nul"',
        ))
        # Keep Select+L1/R1 and Triangle exclusively for disc operations.
        # Use the same translated driver namespace as the gameplay bindings.
        used = {enable_button, exit_button}
        used.update(int(disc_layout[k]) for k in ('l1_button','r1_button','triangle_button') if k in disc_layout)
        for key, button in (("input_save_state_btn", "square_button"), ("input_load_state_btn", "circle_button")):
            value = disc_layout.get(button) if disc_layout.get("enabled") else None
            if isinstance(value, int) and value >= 0 and value not in used:
                lines.append(f'{key} = "{value}"')
                used.add(value)
            else:
                lines.append(f'{key} = "nul"')
    if shader is not None:
        lines.extend((
            'video_shader_enable = "true"',
            f'video_shader = "{_quoted_config_value(shader)}"',
        ))
    else:
        lines.append('video_shader_enable = "false"')
    for player, layout in player_layouts:
        if isinstance(layout, Mapping):
            lines.extend(retroarch_playstation_bindings(layout, player))
    autoconfig_root = selected_home / ".config" / "retroarch" / "autoconfig"
    lines.append(f'joypad_autoconfig_dir = "{_quoted_config_value(autoconfig_root)}"')
    for player, layout in player_layouts:
        if not isinstance(layout, Mapping):
            continue
        profile = retroarch_autoconfig_profile(
            layout, joypad_driver, runtime_hotkey if player == 1 else hotkey
        )
        if profile:
            driver_dir = autoconfig_root / joypad_driver
            driver_dir.mkdir(parents=True, exist_ok=True)
            device_name = str(layout.get("device_name") or "Controller")
            safe_name = "".join(char if char.isalnum() or char in " ._-" else "_" for char in device_name)
            profile_target = driver_dir / f"{safe_name or 'Controller'}.cfg"
            profile_temporary = profile_target.with_suffix(".tmp")
            profile_temporary.write_text("\n".join(profile) + "\n", encoding="utf-8")
            profile_temporary.replace(profile_target)
    core_options = config_root / ("nova-graphics-core-options.cfg" if nova_graphics else "core-options-generated.cfg")
    core_options_temporary = core_options.with_suffix(".tmp")
    show_bios_logo = "disabled" if bool(settings.get("skip_emulator_boot", True)) else "enabled"
    frameskip = max(0, min(5, int(settings.get("frameskip", 0))))
    widescreen = "enabled" if bool(settings.get("widescreen", False)) else "disabled"
    enhancement = "enabled" if str(settings.get("internal_resolution", "native")) == "2x" else "disabled"
    frameskip_type = "fixed_interval" if frameskip else "disabled"
    region = str(settings.get("ps1_region") or "auto").casefold()
    core_region = "PAL" if region == "pal" else ("NTSC" if region in {"ntsc", "ntsc-u", "ntsc-j"} else "auto")
    multitap = str(settings.get("multitap") or "disabled").casefold()
    if multitap not in {"disabled", "port 1 only", "port 2 only", "both"}:
        multitap = "disabled"
    memory_card_2 = normalize_memory_card_mode(settings.get("memory_card_2"), slot=2)
    core_options_temporary.write_text(
        "\n".join(
            (
                f'pcsx_rearmed_show_bios_bootlogo = "{show_bios_logo}"',
                'pcsx_rearmed_bios = "auto"',
                f'pcsx_rearmed_region = "{core_region}"',
                f'pcsx_rearmed_memcard2 = "{"enabled" if memory_card_2 != "disabled" else "disabled"}"',
                f'pcsx_rearmed_multitap = "{multitap}"',
                f'pcsx_rearmed_vibration = "{"enabled" if vibration_enabled else "disabled"}"',
                f'pcsx_rearmed_frameskip_type = "{frameskip_type}"',
                f'pcsx_rearmed_frameskip_interval = "{frameskip}"',
                f'pcsx_rearmed_widescreen_hack = "{widescreen}"',
                f'pcsx_rearmed_neon_enhancement_enable = "{enhancement}"',
                "",
            )
        ),
        encoding="utf-8",
    )
    if nova_graphics:
        core_options_temporary.write_text(
            "".join(f'{key} = "{value}"\n' for key, value in graphics.core_options(settings).items()),
            encoding="utf-8",
        )
    core_options_temporary.replace(core_options)
    lines.append(f'core_options_path = "{_quoted_config_value(core_options)}"')
    for key, directory in directories.items():
        lines.append(f'{key} = "{_quoted_config_value(directory)}"')
    if nova_graphics:
        try:
            overrides = graphics.runtime_overrides(settings, data_root, selected_home)
        except graphics.GraphicsError as exc:
            raise LaunchError(str(exc)) from exc
        # Avoid duplicate keys (RetroArch's treatment of repeats depends on parser).
        override_keys = set(overrides) | {"video_shader"}
        lines = [line for line in lines if line.split("=", 1)[0].strip() not in override_keys]
        lines.extend(f'{key} = "{_quoted_config_value(Path(value)) if key.endswith("_directory") or key == "video_shader" else value}"'
                     for key, value in overrides.items())
    target = config_root / ("nova-graphics-retroarch.cfg" if nova_graphics else "retroarch-generated.cfg")
    temporary = target.with_suffix(".tmp")
    temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
    temporary.replace(target)
    return target


def prepare_duckstation_runtime(settings: Mapping[str, object], home: Path | None = None) -> Path:
    selected_home = home or Path.home()
    data_root = selected_home / ".local" / "share" / "duckstation"
    for directory in ("bios", "memcards", "savestates", "screenshots"):
        (data_root / directory).mkdir(parents=True, exist_ok=True)
    if bool(settings.get("install_bundled_bios", True)):
        stage_bundled_bios(data_root)
    if bool(settings.get("duckstation_direct_exit", True)):
        configure_duckstation_hotkeys(data_root / "settings.ini")
    configure_duckstation_profile(data_root / "settings.ini", settings)
    return data_root


def _update_ini_values(settings_path: Path, desired: Mapping[str, Mapping[str, str]]) -> None:
    """Update selected INI values while preserving unrelated DuckStation data."""
    try:
        original = settings_path.read_text(encoding="utf-8") if settings_path.exists() else ""
    except OSError as exc:
        raise LaunchError(f"DuckStation-Konfiguration konnte nicht gelesen werden: {exc}") from exc

    remaining = {
        section.casefold(): {key.casefold(): (key, value) for key, value in values.items()}
        for section, values in desired.items()
    }
    output: list[str] = []
    current = ""
    for line in original.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if current in remaining and remaining[current]:
                output.extend(f"{key} = {value}" for key, value in remaining[current].values())
                remaining[current].clear()
            current = stripped[1:-1].strip().casefold()
            output.append(line)
            continue
        if current in remaining and "=" in line and not stripped.startswith(("#", ";")):
            key = line.split("=", 1)[0].strip().casefold()
            replacement = remaining[current].pop(key, None)
            if replacement:
                output.append(f"{replacement[0]} = {replacement[1]}")
                continue
        output.append(line)
    if current in remaining and remaining[current]:
        output.extend(f"{key} = {value}" for key, value in remaining[current].values())
        remaining[current].clear()
    for section, values in desired.items():
        pending = remaining.get(section.casefold(), {})
        if not pending:
            continue
        if output and output[-1].strip():
            output.append("")
        output.append(f"[{section}]")
        output.extend(f"{key} = {value}" for key, value in pending.values())
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = settings_path.with_suffix(".tmp")
    try:
        temporary.write_text("\n".join(output) + "\n", encoding="utf-8")
        temporary.replace(settings_path)
    except OSError as exc:
        raise LaunchError(f"DuckStation-Konfiguration konnte nicht gespeichert werden: {exc}") from exc


def configure_duckstation_profile(settings_path: Path, settings: Mapping[str, object]) -> None:
    """Apply Nova's complete common per-game profile to DuckStation."""
    resolution_name = str(settings.get("internal_resolution", "native")).casefold()
    resolution = {"native": 1, "2x": 2, "3x": 3, "4x": 4}.get(resolution_name, 1)
    renderer = str(settings.get("duckstation_renderer", "Automatic"))
    if renderer.casefold() == "auto":
        renderer = "Automatic"
    smooth = bool(settings.get("video_smooth", False))
    integer_scaling = bool(settings.get("video_scale_integer", False))
    low_latency = bool(settings.get("low_latency", False))
    runahead_frames = max(0, min(2, int(settings.get("runahead_frames", 0))))
    audio_latency = max(32, min(256, int(settings.get("audio_latency_ms", 64))))
    volume = max(0, min(100, int(settings.get("game_volume", 100))))
    region = str(settings.get("ps1_region") or "auto").strip().casefold()
    duckstation_region = {
        "pal": "PAL",
        "ntsc-u": "NTSC-U",
        "ntsc-j": "NTSC-J",
    }.get(region, "Auto")
    multitap = str(settings.get("multitap") or "disabled").strip().casefold()
    duckstation_multitap = {
        "port 1 only": "Port1Only",
        "port 2 only": "Port2Only",
        "both": "BothPorts",
    }.get(multitap, "Disabled")
    controller_names = {
        "digital": "DigitalController",
        "dual_analog": "AnalogJoystick",
        "dualshock": "AnalogController",
    }
    controller_types = tuple(
        normalize_controller_type(
            settings.get(f"controller_type_p{player}", settings.get("controller_type", "digital"))
        )
        for player in range(1, 5)
    )
    players = max(1, min(4, int(settings.get("players", 1) or 1)))
    # DuckStation numbers the extra Port-1 Multitap sockets as Pad3–Pad5.
    pad_order = (1, 3, 4, 5) if duckstation_multitap == "Port1Only" else (1, 2, 3, 4)
    memory_card_1 = normalize_memory_card_mode(settings.get("memory_card_1"), slot=1)
    memory_card_2 = normalize_memory_card_mode(settings.get("memory_card_2"), slot=2)
    card_names = {"per_game": "PerGameTitle", "shared": "Shared", "disabled": "None"}
    profile = {
        "Main": {
            "PauseOnControllerDisconnection": "false",
            "SaveStateOnExit": "false",
            "CreateSaveStateBackups": "true",
            "RunaheadFrameCount": str(runahead_frames),
        },
        "Console": {"Region": duckstation_region},
        "GPU": {
            "Renderer": renderer,
            "ResolutionScale": str(resolution),
            "WidescreenHack": "true" if bool(settings.get("widescreen", False)) else "false",
            "TextureFilter": "Bilinear" if smooth else "Nearest",
            "SpriteTextureFilter": "Bilinear" if smooth else "Nearest",
            "PGXPEnable": "true" if bool(settings.get("duckstation_pgxp", False)) else "false",
        },
        "Display": {
            "VSync": "true" if bool(settings.get("video_vsync", True)) else "false",
            # DuckStation separates texture filtering from final display
            # scaling.  Nova's global integer-scaling switch must therefore
            # set Display/Scaling as well as the GPU texture filters above.
            "Scaling": (
                "BilinearInteger"
                if integer_scaling and smooth
                else "NearestInteger"
                if integer_scaling
                else "BilinearSmooth"
                if smooth
                else "Nearest"
            ),
            # DuckStation only enables pre-frame sleep together with optimal
            # frame pacing.  Keep both behind Nova's explicit low-latency
            # switch because the emulator warns that tight timing can drop
            # frames on slower/irregular systems.
            "OptimalFramePacing": "true" if low_latency else "false",
            "PreFrameSleep": "true" if low_latency else "false",
            "PreFrameSleepBuffer": "2.0",
        },
        "Audio": {
            "OutputVolume": str(volume),
            "FastForwardVolume": str(volume),
            "OutputMuted": "true" if volume == 0 else "false",
            "BufferMS": str(audio_latency),
        },
        "BIOS": {
            "PatchFastBoot": "true" if bool(settings.get("skip_emulator_boot", True)) else "false",
        },
        "ControllerPorts": {"MultitapMode": duckstation_multitap},
        "MemoryCards": {
            "Card1Type": card_names[memory_card_1],
            "Card2Type": card_names[memory_card_2],
            "UsePlaylistTitle": "true",
            "FastForwardAccess": "false",
        },
    }
    for player, pad in enumerate(pad_order, start=1):
        profile[f"Pad{pad}"] = {
            "Type": (controller_names[controller_types[player - 1]]
                     if player <= players and (settings.get("_controller_active_players") is None
                                               or player in settings["_controller_active_players"])
                     else "None")
        }

    data_root = settings_path.parent
    bios = select_ps1_bios(data_root / "bios", region)
    profile["BIOS"]["SearchDirectory"] = str(data_root / "bios")
    for candidate in bios.available:
        profile["BIOS"].setdefault(
            {"NTSC-J": "PathNTSCJ", "NTSC-U": "PathNTSCU", "PAL": "PathPAL"}[candidate.region],
            candidate.path.name,
        )
    _update_ini_values(settings_path, profile)


def configure_duckstation_hotkeys(settings_path: Path) -> None:
    """Make Escape leave DuckStation cleanly without opening its pause menu.

    DuckStation owns this INI file, so only the two NovaPSX hotkeys are changed;
    every unrelated setting and comment is preserved.
    """
    try:
        original = settings_path.read_text(encoding="utf-8") if settings_path.exists() else ""
    except OSError as exc:
        raise LaunchError(f"DuckStation-Hotkeys konnten nicht gelesen werden: {exc}") from exc

    desired = {
        "openpausemenu": "OpenPauseMenu =",
        "poweroff": "PowerOff = Keyboard/Escape",
    }
    lines = original.splitlines()
    updated: list[str] = []
    written: set[str] = set()
    in_hotkeys = False
    found_hotkeys = False

    def append_missing() -> None:
        for key, line in desired.items():
            if key not in written:
                updated.append(line)
                written.add(key)

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_hotkeys:
                append_missing()
            in_hotkeys = stripped[1:-1].strip().casefold() == "hotkeys"
            found_hotkeys = found_hotkeys or in_hotkeys
            updated.append(line)
            continue

        if in_hotkeys and "=" in line and not stripped.startswith(("#", ";")):
            key = line.split("=", 1)[0].strip().casefold()
            if key in desired:
                if key not in written:
                    updated.append(desired[key])
                    written.add(key)
                continue
        updated.append(line)

    if in_hotkeys:
        append_missing()
    elif not found_hotkeys:
        if updated and updated[-1].strip():
            updated.append("")
        updated.append("[Hotkeys]")
        append_missing()

    settings_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = settings_path.with_suffix(".tmp")
    try:
        temporary.write_text("\n".join(updated) + "\n", encoding="utf-8")
        temporary.replace(settings_path)
    except OSError as exc:
        raise LaunchError(f"DuckStation-Hotkeys konnten nicht gespeichert werden: {exc}") from exc


def build_launch_command(
    emulator: EmulatorSpec,
    game_path: Path,
    runtime_config: Path | None = None,
    skip_emulator_boot: bool = True,
    log_path: Path | None = None,
    shader_path: Path | None = None,
) -> list[str]:
    if emulator.custom_template:
        return build_command(emulator.custom_template, game_path)
    if emulator.name == "duckstation":
        if not emulator.frontend:
            raise LaunchError("Die DuckStation-Konfiguration ist unvollständig.")
        command = [emulator.frontend, "-batch", "-nogui", "-fullscreen"]
        if skip_emulator_boot:
            command.append("-fastboot")
        return [*command, "--", str(game_path)]
    if not emulator.frontend or not emulator.core_path or runtime_config is None:
        raise LaunchError("Die RetroArch-Konfiguration ist unvollständig.")
    command = [
        emulator.frontend,
        "--config",
        str(runtime_config),
        "-L",
        str(emulator.core_path),
    ]
    if shader_path is not None:
        command.append("--set-shader=" + str(shader_path))
    if log_path is not None:
        command.extend(("--verbose", "--log-file", str(log_path)))
    command.append(str(game_path))
    return command


def _read_process_sample(pid: int) -> dict[str, float | None]:
    """Read one real process/system sample without an optional dependency."""
    sample: dict[str, float | None] = {
        "cpu_seconds": None,
        "rss_mb": None,
        "system_memory_percent": None,
        "temperature_c": None,
    }
    try:
        # The process name in /proc/PID/stat can contain spaces and parentheses.
        fields = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()
        ticks = os.sysconf("SC_CLK_TCK")
        sample["cpu_seconds"] = (int(fields[11]) + int(fields[12])) / float(ticks)
    except (OSError, ValueError, IndexError):
        pass
    try:
        memory: dict[str, int] = {}
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            key, value = line.split(":", 1)
            memory[key] = int(value.strip().split()[0])
        sample["system_memory_percent"] = (
            1.0 - memory["MemAvailable"] / memory["MemTotal"]
        ) * 100.0
    except (OSError, ValueError, KeyError, ZeroDivisionError):
        pass
    try:
        status = Path(f"/proc/{pid}/status").read_text(encoding="utf-8")
        match = next((line for line in status.splitlines() if line.startswith("VmRSS:")), "")
        sample["rss_mb"] = int(match.split()[1]) / 1024.0 if match else None
    except (OSError, ValueError, IndexError):
        pass
    try:
        sample["temperature_c"] = (
            int(Path("/sys/class/thermal/thermal_zone0/temp").read_text().strip()) / 1000.0
        )
    except (OSError, ValueError):
        pass
    return sample


def _process_group_active(pgid: int, proc_root: Path = Path("/proc")) -> bool:
    """Only cleanup polls /proc. Zombies cannot own DRM/audio resources."""
    try:
        namespace = None
        if proc_root == Path("/proc"):
            visible_pid = int((proc_root / "self/stat").read_text().split("(", 1)[0])
            if visible_pid != os.getpid():
                # procfs can be mounted from an outer PID namespace. Numeric
                # host process groups must never be compared with local PIDs.
                namespace = os.readlink(proc_root / "self/ns/pid")
        for directory in proc_root.iterdir():
            if not directory.name.isdigit():
                continue
            try:
                # comm may contain spaces or ')'; fields after the LAST ')' are
                # state, ppid, pgrp and session (proc_pid_stat(5)).
                fields = (directory / "stat").read_text().rsplit(")", 1)[1].split()
                group = int(fields[2])
                if namespace is not None:
                    if os.readlink(directory / "ns/pid") != namespace:
                        continue
                    status = (directory / "status").read_text()
                    groups = next(line for line in status.splitlines() if line.startswith("NSpgid:"))
                    group = int(groups.split()[-1])
                if group == pgid and fields[0] not in {"Z", "X"}:
                    return True
            except (OSError, ValueError, IndexError, StopIteration):
                continue
        return False
    except OSError:
        # Non-Linux/unavailable procfs: conservative bounded existence check.
        try:
            os.killpg(pgid, 0)
            return True
        except ProcessLookupError:
            return False
        except OSError:
            return True


def _terminate_process_group(process: subprocess.Popen[Any]) -> bool:
    """Stop our launch group even after its leader exited; reap the leader.

    The pgid is the PID of a child created with start_new_session=True. Never
    signal the frontend's own group or a persisted/global emulator PID list.
    """
    pgid = process.pid
    if not isinstance(pgid, int) or pgid <= 1 or pgid == os.getpgrp():
        return False
    if process.poll() is not None and not _process_group_active(pgid):
        return True

    def send(sig):
        try:
            os.killpg(pgid, sig)
        except OSError:
            if process.poll() is None:
                try:
                    process.terminate() if sig == signal.SIGTERM else process.kill()
                except OSError:
                    pass

    leader_done = process.poll() is not None

    def wait_until(deadline):
        nonlocal leader_done
        if not leader_done:
            try:
                process.wait(timeout=max(0.01, deadline - time.monotonic()))
                leader_done = True
            except (OSError, subprocess.TimeoutExpired):
                pass
        while _process_group_active(pgid) and time.monotonic() < deadline:
            time.sleep(0.05)
        return leader_done and not _process_group_active(pgid)

    send(signal.SIGTERM)
    if wait_until(time.monotonic() + 3.0):
        return True
    send(signal.SIGKILL)
    return wait_until(time.monotonic() + 1.0)


def _open_emulator_pidfd(pid: int) -> int | None:
    """Linux: wait for child exit without repeatedly polling waitpid()."""
    try:
        return os.pidfd_open(pid)
    except (AttributeError, OSError):
        return None


def _wait_for_emulator(process: subprocess.Popen[Any], interval: float, pidfd: int | None) -> int:
    if pidfd is None:
        return process.wait(timeout=interval)
    poller = select.poll()
    poller.register(pidfd, select.POLLIN)
    if not poller.poll(math.ceil(interval * 1000)):
        raise subprocess.TimeoutExpired(process.args, interval)
    return process.wait()


def _launch_game_locked(
    emulator: EmulatorSpec,
    settings: Mapping[str, object],
    game_path: Path,
    log_path: Path | None = None,
    telemetry: dict[str, object] | None = None,
    telemetry_path: Path | None = None,
) -> int:
    preparation_started = time.monotonic()
    pidfd = None
    if graphics.enabled(settings):
        settings = graphics.launch_settings(settings)
        settings["_nova_graphics_game_id"] = graphics.save_identity(game_path)
    try:
        validate_ps1_media(game_path)
    except PS1MediaError as exc:
        raise LaunchError(str(exc)) from exc
    if emulator.name == "duckstation":
        data_root = prepare_duckstation_runtime(settings)
        runtime_config = None
    else:
        runtime_config = None if emulator.custom_template else prepare_runtime_config(settings)
        data_root = novapsx_data_root(settings)
    warning = prepare_bios_check(settings, emulator.name)
    if warning and bool(settings.get("require_region_bios", False)):
        raise LaunchError(warning)
    if telemetry is not None and warning:
        telemetry["bios_warning"] = warning
    try:
        protected_cards = protect_memory_card_files(data_root)
    except PS1MediaError as exc:
        raise LaunchError(str(exc)) from exc
    if telemetry is not None:
        telemetry["memory_cards_protected"] = len(protected_cards)
    if graphics.enabled(settings):
        imported = graphics_cards.auto_import(data_root, game_path,
                    unique=settings.get("_nova_graphics_import_unique") is True)
        if telemetry is not None:
            telemetry["nova_graphics_card_import"] = imported
    if (game_path.suffix.casefold() == ".m3u" and emulator.name == "retroarch"
            and emulator.core_path and "pcsx_rearmed" in emulator.core_path.name
            and not emulator.custom_template):
        try:
            prepare_playlist_card(game_path, data_root / "saves" / "PCSX-ReARMed")
        except (OSError, PS1MediaError) as exc:
            raise LaunchError(str(exc)) from exc
    if settings.get("_initial_disc_path"):
        if (emulator.name != "retroarch" or emulator.custom_template
                or not emulator.core_path or "pcsx_rearmed" not in emulator.core_path.name
                or game_path.suffix.casefold() != ".m3u"):
            raise LaunchError("Direkte Disc-Auswahl ist mit diesem Emulator nicht verfügbar.")
        try:
            prepare_initial_disc(game_path, Path(str(settings["_initial_disc_path"])),
                                 data_root / "saves" / "PCSX-ReARMed")
        except (OSError, PS1MediaError) as exc:
            raise LaunchError(str(exc)) from exc
    shader_args = {}
    if graphics.enabled(settings) and graphics.values(settings)["nova_graphics_sharpen"]:
        shader_args["shader_path"] = graphics.stage_shader(Path.home())
    command = build_launch_command(
        emulator,
        game_path,
        runtime_config,
        skip_emulator_boot=bool(settings.get("skip_emulator_boot", True)),
        log_path=log_path,
        **shader_args,
    )
    try:
        process = subprocess.Popen(command, start_new_session=True)
        session_started = time.monotonic()
        if telemetry is not None:
            telemetry["emulator_prepare_seconds"] = round(session_started - preparation_started, 3)
        peak_rss = 0.0
        peak_system_memory: float | None = None
        peak_temperature: float | None = None
        cpu_total = 0.0
        cpu_elapsed = 0.0
        peak_cpu: float | None = None
        sample_count = 0
        previous_cpu: float | None = None
        previous_time: float | None = None
        trace_samples: list[dict[str, float | int | None]] = []
        monitoring = bool(settings.get("telemetry_enabled", True))
        interval = max(
            1.0,
            min(30.0, float(settings.get("telemetry_interval_seconds", 5.0))),
        )
        trace_enabled = bool(settings.get("telemetry_trace", False))
        if monitoring:
            pidfd = _open_emulator_pidfd(process.pid)
            if telemetry is not None:
                telemetry["monitor_wait"] = "pidfd" if pidfd is not None else "wait-timeout"
            while True:
                try:
                    code = _wait_for_emulator(process, interval, pidfd)
                    break
                except subprocess.TimeoutExpired:
                    now = time.monotonic()
                    sample = _read_process_sample(process.pid)
                    rss = sample.get("rss_mb")
                    if rss is not None:
                        peak_rss = max(peak_rss, float(rss))
                    system_memory = sample.get("system_memory_percent")
                    if system_memory is not None:
                        peak_system_memory = (
                            float(system_memory)
                            if peak_system_memory is None
                            else max(peak_system_memory, float(system_memory))
                        )
                    temperature = sample.get("temperature_c")
                    if temperature is not None:
                        peak_temperature = (
                            float(temperature)
                            if peak_temperature is None
                            else max(peak_temperature, float(temperature))
                        )
                    cpu_seconds = sample.get("cpu_seconds")
                    cpu_percent: float | None = None
                    if cpu_seconds is not None and previous_cpu is not None and previous_time is not None:
                        elapsed = now - previous_time
                        if elapsed > 0:
                            cpu_percent = max(
                                0.0,
                                (float(cpu_seconds) - previous_cpu) / elapsed * 100.0,
                            )
                            cpu_total += max(0.0, float(cpu_seconds) - previous_cpu)
                            cpu_elapsed += elapsed
                            peak_cpu = cpu_percent if peak_cpu is None else max(peak_cpu, cpu_percent)
                    if cpu_seconds is not None:
                        previous_cpu = float(cpu_seconds)
                        previous_time = now
                    sample_count += 1
                    if trace_enabled:
                        trace_samples.append(
                            {
                                "second": round(now - session_started, 1),
                                "cpu_percent": None
                                if cpu_percent is None
                                else round(cpu_percent, 1),
                                "rss_mb": None if rss is None else round(float(rss), 1),
                                "system_memory_percent": None
                                if system_memory is None
                                else round(float(system_memory), 1),
                                "temperature_c": temperature,
                            }
                        )
        else:
            code = process.wait()
        runtime_seconds = max(0.0, time.monotonic() - session_started)
        trace_written = False
        if telemetry_path is not None and trace_samples:
            telemetry_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = telemetry_path.with_suffix(".tmp")
            temporary.write_text(
                "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in trace_samples),
                encoding="utf-8",
            )
            temporary.replace(telemetry_path)
            trace_written = True
        if telemetry is not None:
            telemetry["runtime_seconds"] = round(runtime_seconds, 1)
            telemetry["emulator_exit_code"] = int(code)
            telemetry["telemetry_interval_seconds"] = interval if monitoring else None
            telemetry["peak_rss_mb"] = round(peak_rss, 1) if peak_rss else None
            telemetry["peak_system_memory_percent"] = (
                round(peak_system_memory, 1) if peak_system_memory is not None else None
            )
            telemetry["peak_temperature_c"] = peak_temperature
            telemetry["sample_count"] = sample_count
            telemetry["average_cpu_percent"] = (
                round(cpu_total / cpu_elapsed * 100.0, 1) if cpu_elapsed else None
            )
            telemetry["peak_cpu_percent"] = round(peak_cpu, 1) if peak_cpu is not None else None
            if trace_written:
                telemetry["trace_path"] = str(telemetry_path)
        return code
    except (KeyboardInterrupt, SystemExit):
        raise
    except FileNotFoundError as exc:
        raise LaunchError(f"Emulator nicht gefunden: {command[0]}") from exc
    except OSError as exc:
        raise LaunchError(f"Emulator konnte nicht gestartet werden: {exc}") from exc
    except Exception:
        raise

    finally:
        if pidfd is not None:
            os.close(pidfd)
        if "process" in locals():
            was_failing = sys.exc_info()[0] is not None
            try:
                cleaned = _terminate_process_group(process)
            except Exception:
                logging.getLogger(__name__).exception("Emulator-Cleanup fehlgeschlagen")
                cleaned = False
            if telemetry is not None:
                telemetry["emulator_group_cleaned"] = cleaned
            if not cleaned:
                if not was_failing:
                    raise LaunchError("Emulator-Prozesse konnten nicht vollständig beendet werden.")


@contextmanager
def _launch_lock(data_root: Path):
    """One emulator per data root. The OS releases this lock on process exit."""
    data_root.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(data_root / ".emulator-session.lock",
                         os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise LaunchError("Eine NovaPSX-Spielsitzung läuft bereits.") from exc
        yield
    finally:
        os.close(descriptor)


def import_graphics_card(root: Path, game: Path, plan: graphics_cards.CardImportPlan,
                         *, unique: bool = True) -> dict[str, object]:
    """Apply an explicitly confirmed menu transfer under the same game lock."""
    try:
        with _launch_lock(root):
            return graphics_cards.apply(root, game, plan,
                        replace_occupied=plan.status == "conflict", unique=unique)
    except (OSError, ValueError, graphics_cards.CardImportError) as exc:
        raise LaunchError(f"Memory-Card-Übernahme nicht möglich: {exc}") from exc


def launch_game(
    emulator: EmulatorSpec,
    settings: Mapping[str, object],
    game_path: Path,
    log_path: Path | None = None,
    telemetry: dict[str, object] | None = None,
    telemetry_path: Path | None = None,
) -> int:
    try:
        with _launch_lock(novapsx_data_root(settings)):
            quick_session = None
            code = -1
            session_telemetry = telemetry if telemetry is not None else {}
            try:
                if settings.get("quick_save_enabled", False) and quickstates_supported(emulator, settings):
                    validate_ps1_media(game_path)
                    quick_session = QuickStateSession(emulator, settings, game_path, novapsx_data_root(settings))
                    settings = quick_session.settings
                    quick_session.export_log = log_path
                    log_path = quick_session.stage / "retroarch.log"
                    quick_session.log_path = log_path
                code = _launch_game_locked(emulator, settings, game_path, log_path,
                                           session_telemetry, telemetry_path)
                return code
            finally:
                if quick_session is not None:
                    # _launch_game_locked has already waited and cleaned the
                    # process group. Never publish a file a live process owns.
                    try:
                        if session_telemetry.get("emulator_group_cleaned") is False:
                            raise QuickStateError("Emulator läuft noch; Schnellspeicherstand wurde nicht übernommen.")
                        result = quick_session.finish(code)
                        if telemetry is not None:
                            telemetry.update(result)
                    except (OSError, QuickStateError) as exc:
                        logging.getLogger(__name__).warning("Schnellspeichern: %s", exc)
                        if telemetry is not None:
                            telemetry["quick_state_warning"] = str(exc)
    except (OSError, QuickStateError, PS1MediaError) as exc:
        raise LaunchError(f"Spielsitzung konnte nicht vorbereitet werden: {exc}") from exc

