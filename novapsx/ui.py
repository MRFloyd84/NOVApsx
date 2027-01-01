# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import calendar
import copy
import logging
import math
import queue
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import graphics, graphics_cards
from .graphics_manager_ui import GraphicsManagerMixin, GRAPHICS_MANAGER_STATES
from .library_info_ui import LibraryInfoMixin, INFO_STATES
from .update_ui import UpdateMixin
from .game_intro import controller_identity, play_game_intro
from .quickstates import available_states, QuickStateError, supported as quickstates_supported
from .artwork import fetch_libretro_cover, find_cover
from .catalog import NovaCatalog, game_key, parse_performance_log
from .maintenance import session_settings
from .public_branding import public_asset
from .maintenance_ui import MaintenanceMixin, MAINTENANCE_STATES
from .system_setup_ui import SystemSetupMixin, SYSTEM_STATES
from .first_run import PAGES as SETUP_PAGES, needs_setup, complete_setup
from .config import USER_CONFIG_PATH, save_config
from .controller_devices import ControllerDeviceError, enumerate_udev_pads, resolve_udev_index
from .drives import Drive, discover_drives, mount_drive, read_cache
from .games import Game, collapse_game_variants, library_scan_required, scan_games
from .launcher import (
    EmulatorSpec,
    LaunchError,
    detect_emulator,
    launch_game,
    import_graphics_card,
    novapsx_data_root,
    prepare_bios_check,
)
from .health import SystemHealth, read_system_health
from .memorycards import MemoryCardError, read_memory_card, memory_overview
from .memorycard_ui import draw_card_browser
from .manuals import ManualDocument, find_manual, open_manual, render_manual_page
from .i18n import DisplayText, normalize_language, translator
from .multidisc import disc_number, ensure_runtime_playlist, playlist_legacy_warning, related_discs
from .performance import PerformanceManager
from .ps1 import inspect_ps1_bios, PS1MediaError, prepare_ps1_launch_settings, validate_ps1_media
from .savegames import (
    adopt_legacy_backup,
    verify_backup,
    BackupEntry,
    SaveEntry,
    choose_backup_root,
    create_backup,
    format_size,
    free_space,
    move_to_trash,
    restore_backup,
    scan_backups,
    scan_savegames,
    used_ps1_blocks,
)
from .session import GameplayWorkGate
from .services import (
    AUDIO_OUTPUTS,
    BluetoothDevice,
    BluetoothError,
    BluetoothManager,
    MenuMusic,
    request_power_action,
)
from .smart import SmartReport, read_smart_reports


BG = (4, 7, 18)
GRID = (20, 43, 78)
GRID_LIGHT = (12, 24, 48)
TEXT = (235, 242, 255)
MUTED = (137, 156, 190)
WHITE = (251, 253, 255)
BLUE = (20, 112, 205)
BLUE_DARK = (75, 211, 255)
RED = (255, 91, 118)
GREEN = (75, 225, 177)
SHADOW = (0, 0, 0)
VIOLET = (186, 76, 255)
PANEL = (9, 17, 37)
PANEL_ALT = (12, 25, 51)
PANEL_SELECTED = (17, 67, 120)
LOGICAL_SIZE = (960, 720)
SETTINGS_COUNT = 10
AUDIO_COUNT = 4
MENU_GRAPHICS_COUNT = 6
GAME_GRAPHICS_COUNT = 9
MEMORY_ACTION_COUNT = 5
CONTROLLER_MENU_COUNT = 7
HOME_COUNT = 3
HUB_COUNT = 9
GAME_ROOM_COUNT = 12
GAME_PROFILE_COUNT = 32 + len(graphics.FIELDS)
METADATA_COUNT = 8
GAME_MEDIA_COUNT = 4
NAVIGATION_AXES = {
    0: (1, 0),
    1: (0, 1),
    6: (1, 0),
    7: (0, 1),
}
PLAYSTATION_BUTTON_STEPS = (
    ("cross_button", "KREUZ / X"),
    ("circle_button", "KREIS"),
    ("square_button", "QUADRAT"),
    ("triangle_button", "DREIECK"),
    ("l1_button", "L1"),
    ("r1_button", "R1"),
    ("l2_button", "L2"),
    ("r2_button", "R2"),
    ("select_button", "SELECT"),
    ("start_button", "START"),
    ("l3_button", "L3 / LINKEN STICK DRÜCKEN"),
    ("r3_button", "R3 / RECHTEN STICK DRÜCKEN"),
)


def axis_navigation_delta(
    axis: int,
    value: float,
    previous_direction: int,
    deadzone: float = 0.55,
) -> tuple[int, int, int]:
    """Translate left-stick or axis-style D-pad motion into one menu step."""
    vector = NAVIGATION_AXES.get(axis)
    if vector is None:
        return 0, 0, 0
    if value <= -deadzone:
        direction = -1
    elif value >= deadzone:
        direction = 1
    else:
        direction = 0
    if direction == 0 or direction == previous_direction:
        return 0, 0, direction
    return vector[0] * direction, vector[1] * direction, direction


def playstation_button_conflict(button: int, captured: dict[str, int]) -> bool:
    """Every physical PlayStation control must have its own button number."""
    return button in captured.values()


def launch_joypad_index(
    player: int, live_index: int, configured_port: int, *, per_game_override: bool = False
) -> int:
    """Prefer the connected controller unless a port was explicitly selected."""
    if per_game_override or configured_port != player:
        return max(0, min(3, configured_port - 1))
    return max(0, live_index)


@dataclass(frozen=True)
class _RefreshResult:
    drives: list[Drive]
    roots: tuple[tuple[str, str], ...]
    games: list[Game]
    scanned: bool
    scanned_at: float
    status: str
    error: str = ""


class NovaPSXApp(SystemSetupMixin, LibraryInfoMixin, UpdateMixin, MaintenanceMixin, GraphicsManagerMixin):
    def __init__(
        self,
        pygame: Any,
        config: dict[str, Any],
        force_windowed: bool = False,
        config_path: Path | None = None,
    ):
        self.pg = pygame
        self.config = config
        self.pg.init()
        # The menu currently has no sounds. Keeping pygame's mixer open would
        # unnecessarily reserve the ALSA device and can make RetroArch silent
        # on a minimal Raspberry Pi installation.
        if self.pg.mixer.get_init():
            self.pg.mixer.quit()
        self.pg.joystick.init()
        width = int(config["display"].get("width", 1280))
        height = int(config["display"].get("height", 720))
        self.display_size = (width, height)
        self.fullscreen = bool(config["display"].get("fullscreen", True)) and not force_windowed
        self.display = self._open_display()
        self.screen = self.pg.Surface(LOGICAL_SIZE).convert()
        self.pg.display.set_caption("NovaPSX")
        self.pg.mouse.set_visible(bool(config["display"].get("show_mouse", False)))
        self.clock = self.pg.time.Clock()
        self.font_title = self.pg.font.SysFont("DejaVu Sans", 44, bold=True)
        self.font_large = self.pg.font.SysFont("DejaVu Sans", 30, bold=True)
        self.font = self.pg.font.SysFont("DejaVu Sans", 23)
        self.font_small = self.pg.font.SysFont("DejaVu Sans", 17)
        self.font_tiny = self.pg.font.SysFont("DejaVu Sans", 14)
        self.background = self._build_background()
        self._scanline_cache: dict[int, Any] = {}
        self._panel_cache: dict[tuple[int, int, bool], Any] = {}
        self.home_logo = self._load_home_logo()
        self.state = "home"
        self._init_connectivity()
        self._init_library_info()
        self._init_update()
        self._init_maintenance()
        self._init_graphics_manager()
        self.setup_page = 0
        self.setup_selection = 1
        self.setup_active = False
        self.selection = 0
        self.game_selection = 0
        self.recent_selection = 0
        self.recent_games: list[Game] = []
        self.scroll = 0
        self.settings_selection = 0
        self.audio_selection = 0
        self.audio_output_selection = 0
        self.menu_graphics_selection = 0
        self.game_graphics_selection = 0
        self.save_selection = 0
        self.save_scroll = 0
        self.memory_action_selection = 0
        self.backup_selection = 0
        self.savegames: list[SaveEntry] = []
        self.memory_backups: list[BackupEntry] = []
        self.backup_root = Path()
        self.backup_label = "LOKALER SPEICHER"
        self.backup_free_space: int | None = None
        self.selected_save_blocks: int | None = None
        self.memory_pending = ""
        self.memory_return_state = "home"
        self.memory_slots: list[SaveEntry | None] = [None, None]
        self.memory_card_views = [None, None]
        self.memory_card_errors = ["", ""]
        self.memory_icon_cache: dict[bytes, Any] = {}
        self.memory_slot = 0
        self.memory_block = 0
        self.memory_focus = "grid"
        self.memory_button = 0
        self.memory_overview = True
        self.memory_overview_items = ()
        self.memory_page = 0
        self.controller_selection = 0
        self.controller_device_selection = 0
        self.controller_device_player = 1
        self.last_active_controller_instance_id = -1
        self.controller_wizard_player = 1
        self.controller_wizard_instance_id = -1
        self.power_selection = 0
        self.power_pending = ""
        self.settings_return_state = "home"
        self.controller_wizard_step = 0
        self.controller_wizard_buttons: dict[str, int | str] = {}
        self.controller_wizard_axis_rest: dict[int, float] = {}
        self.controller_wizard_device = ""
        self.controller_wizard_guid = ""
        self.player_joysticks: dict[int, Any] = {}
        self.bluetooth_selection = 0
        self.bluetooth_devices: list[BluetoothDevice] = []
        self.bluetooth_busy = False
        self.bluetooth_manager = BluetoothManager()
        catalog_setting = str(config.get("library", {}).get("catalog_path") or "").strip()
        self.catalog = NovaCatalog(Path(catalog_setting).expanduser() if catalog_setting else None)
        self.today_then_text = self.catalog.today_then(())
        self.room_game: Game | None = None
        self.room_return_state = "games"
        self.room_selection = 0
        self.profile_selection = 0
        self.metadata_selection = 0
        self.disc_selection = 0
        self.media_selection = 0
        self.room_discs: list[Game] = []
        self.manual_document: ManualDocument | None = None
        self.manual_page = 0
        self.manual_surface: Any | None = None
        self.hub_selection = 0
        self.health: SystemHealth = read_system_health()
        self.health_refresh_at = time.monotonic() + 2.0
        self._drive_health_cache = "NICHT BEREIT"
        self._drive_health_refresh_at = 0.0
        self.smart_reports: list[SmartReport] = []
        self.smart_busy = False
        self.background_work = GameplayWorkGate()
        self.cover_cache: dict[str, Any | None] = {}
        self.cover_downloads: set[str] = set()
        self.cover_failures: set[str] = set()
        self.cover_candidate_key = ""
        self.cover_candidate_since = 0.0
        self.controller_refresh_pending = False
        self.controller_test_message = "Taste, Stick oder Steuerkreuz bewegen"
        self.held_controller_buttons: dict[tuple[int, int], float] = {}
        self.axis_directions: dict[tuple[int, int], int] = {}
        self.axis_repeat_at: dict[tuple[int, int], float] = {}
        self.held_hats: dict[tuple[int, int], tuple[int, int]] = {}
        self.hat_repeat_at: dict[tuple[int, int], float] = {}
        self.config_path = config_path or USER_CONFIG_PATH
        self.drives: list[Drive] = []
        self.games: list[Game] = []
        self.library_games: list[Game] = []
        self.library_variant_counts: dict[str, int] = {}
        self.busy = False
        self._refresh_results: queue.SimpleQueue[_RefreshResult] = queue.SimpleQueue()
        self._refresh_force_pending = False
        self._library_roots: tuple[tuple[str, str], ...] = ()
        self._library_scan_complete = False
        self._library_last_scan = 0.0
        self.status = "Laufwerke werden gesucht …"
        self.error = self.catalog.warning
        self.emulator: EmulatorSpec | None = None
        self.emulator_error = ""
        self.joysticks: list[Any] = []
        self._open_joysticks()
        self._migrate_controller_profile_name()
        current_audio = str(self.config.get("emulator", {}).get("audio_device") or "plughw:0,0")
        self.audio_output_selection = next(
            (index for index, (_, device) in enumerate(AUDIO_OUTPUTS) if device == current_audio),
            0,
        )
        self.menu_music = MenuMusic(self.config.get("menu_music", {}), current_audio)
        poll_seconds = max(2.0, float(self.config.get("storage", {}).get("poll_seconds", 5)))
        self.drive_poll_seconds = poll_seconds
        self.library_rescan_seconds = max(
            30.0, float(self.config.get("library", {}).get("rescan_seconds", 120))
        )
        self.next_drive_refresh = time.monotonic() + poll_seconds
        cached, cached_error = read_cache()
        if cached:
            self.drives = cached
            self.status = f"{len(cached)} Spielelaufwerk(e) erkannt"
        if cached_error:
            self.error = cached_error
        self._detect_emulator()
        self.refresh_async()
        self.menu_music.start()
        if needs_setup(self.config):
            self._open_setup()

    def _start_background_task(self, name: str, target: Any) -> bool:
        """Start tracked menu work only while the gameplay gate is open."""
        if not self.background_work.begin(name):
            return False

        def tracked() -> None:
            try:
                target()
            finally:
                self.background_work.finish(name)

        threading.Thread(target=tracked, name=f"novapsx-{name}", daemon=True).start()
        return True

    def _open_display(self) -> Any:
        flags = self.pg.FULLSCREEN if self.fullscreen else self.pg.RESIZABLE
        return self.pg.display.set_mode(self.display_size, flags)

    def _load_home_logo(self) -> Any | None:
        """Load installed home-screen artwork once at startup."""
        media_dir = Path(__file__).resolve().parent.parent / "media"
        for filename, size in (("novapsx_logo.png", (275, 275)), ("playstation_logo.png", (190, 190))):
            try:
                logo = self.pg.image.load(str(media_dir / filename)).convert_alpha()
                return self.pg.transform.smoothscale(logo, size)
            except (OSError, self.pg.error):
                continue
        try:
            fallback = public_asset("novapsx_logo.png", media_dir.parent)
            logo = self.pg.image.load(str(fallback)).convert_alpha()
            return self.pg.transform.smoothscale(logo, (275, 275))
        except (OSError, self.pg.error):
            return None

    def _build_background(self) -> Any:
        """Pre-render the Nova Dark backdrop so the Pi only blits it per frame."""
        surface = self.pg.Surface(LOGICAL_SIZE).convert()
        width, height = LOGICAL_SIZE
        for y in range(height):
            blend = y / max(1, height - 1)
            color = (
                4 + int(3 * blend),
                7 + int(8 * blend),
                18 + int(18 * blend),
            )
            self.pg.draw.line(surface, color, (0, y), (width, y))
        # Deterministic stars avoid random flicker and are virtually free at runtime.
        for index in range(72):
            x = (index * 149 + 37) % width
            y = (index * 83 + 29) % (height - 70)
            radius = 2 if index % 17 == 0 else 1
            color = (91, 174, 255) if index % 5 == 0 else (112, 128, 174)
            self.pg.draw.circle(surface, color, (x, y), radius)
        glow = self.pg.Surface(LOGICAL_SIZE, self.pg.SRCALPHA)
        self.pg.draw.ellipse(glow, (18, 116, 255, 18), (-230, 350, 850, 480), 7)
        self.pg.draw.ellipse(glow, (183, 56, 255, 14), (420, -210, 760, 520), 6)
        surface.blit(glow, (0, 0))
        # The lower perspective grid is static. Drawing it into the cached
        # background avoids allocating and compositing a new full-screen
        # alpha surface on every frame.
        horizon = int(height * 0.71)
        grid = self.pg.Surface(LOGICAL_SIZE, self.pg.SRCALPHA)
        for y in range(horizon, height, 34):
            alpha = max(6, 24 - (y - horizon) // 9)
            self.pg.draw.line(grid, (*GRID, alpha), (0, y), (width, y), 1)
        for x in range(-120, width + 121, 80):
            self.pg.draw.line(grid, (*GRID_LIGHT, 18), (width // 2, horizon), (x, height), 1)
        surface.blit(grid, (0, 0))
        return surface

    def _detect_emulator(self) -> None:
        try:
            self.emulator = detect_emulator(self.config["emulator"])
            self.emulator_error = ""
        except LaunchError as exc:
            self.emulator = None
            self.emulator_error = str(exc)

    def _open_joysticks(self) -> None:
        for joystick in getattr(self, "joysticks", []):
            try:
                joystick.quit()
            except Exception:
                pass
        self.joysticks.clear()
        for index in range(self.pg.joystick.get_count()):
            joystick = self.pg.joystick.Joystick(index)
            joystick.init()
            self.joysticks.append(joystick)
        self._sync_controller_assignments()

    @staticmethod
    def _joystick_guid(joystick: Any) -> str:
        try:
            return str(joystick.get_guid() or "").strip().casefold()
        except (AttributeError, TypeError):
            return ""

    def _matching_joystick(self, layout: dict[str, Any], used: set[int]) -> Any | None:
        configured_guid = str(layout.get("device_guid") or "").strip().casefold()
        configured_name = str(layout.get("device_name") or "").strip()
        try:
            preferred_index = int(layout.get("player_index", 0))
        except (TypeError, ValueError):
            preferred_index = -1
        candidates: list[tuple[int, int, Any]] = []
        for index, joystick in enumerate(self.joysticks):
            instance_id = int(joystick.get_instance_id())
            if instance_id in used:
                continue
            guid = self._joystick_guid(joystick)
            name = joystick.get_name()
            # A stale numerical index must never select an unrelated device.
            if configured_guid and guid != configured_guid:
                continue
            if not configured_guid and configured_name and name != configured_name:
                continue
            score = 0
            if configured_guid and guid == configured_guid:
                score += 100
            if configured_name and name == configured_name:
                score += 40
            if index == preferred_index:
                score += 10
            if score:
                candidates.append((score, -index, joystick))
        if not candidates:
            return None
        return max(candidates, key=lambda item: (item[0], item[1]))[2]

    def _sync_controller_assignments(self) -> None:
        if not hasattr(self, "config"):
            return
        self.player_joysticks = {}
        used: set[int] = set()
        emulator = self.config.get("emulator", {})
        for player, key in self._controller_layout_keys():
            layout = emulator.get(key, {})
            if not isinstance(layout, dict) or not layout.get("enabled"):
                continue
            joystick = self._matching_joystick(layout, used)
            if joystick is None:
                continue
            instance_id = int(joystick.get_instance_id())
            index = self.joysticks.index(joystick)
            used.add(instance_id)
            self.player_joysticks[player] = joystick
            # This in-memory value is consumed when RetroArch's launch config
            # is generated. The persistent identity remains name + GUID.
            layout["player_index"] = index

    def _joystick_for_player(self, player: int) -> Any | None:
        assigned = self.player_joysticks.get(player)
        if assigned is not None:
            return assigned
        fallback = player - 1
        return self.joysticks[fallback] if fallback < len(self.joysticks) else None

    def _layout_for_instance(self, instance_id: int) -> dict[str, Any] | None:
        emulator = self.config.get("emulator", {})
        for player, key in self._controller_layout_keys():
            joystick = self.player_joysticks.get(player)
            layout = emulator.get(key, {})
            if joystick is not None and int(joystick.get_instance_id()) == instance_id and isinstance(layout, dict):
                return layout
        return None

    def _migrate_controller_profile_name(self) -> None:
        """Add stable identities to profiles created by older NovaPSX versions."""
        changed = False
        emulator = self.config.get("emulator", {})
        for player, key in self._controller_layout_keys():
            layout = emulator.get(key, {})
            if not isinstance(layout, dict) or not layout.get("enabled"):
                continue
            joystick = self._joystick_for_player(player)
            if joystick is None:
                continue
            if not layout.get("device_name"):
                layout["device_name"] = joystick.get_name()
                changed = True
            if not layout.get("device_guid"):
                guid = self._joystick_guid(joystick)
                if guid:
                    layout["device_guid"] = guid
                    changed = True
            if "dpad_hat" not in layout:
                layout["dpad_hat"] = 0
                changed = True
        if not changed:
            return
        try:
            save_config(self.config, self.config_path)
        except RuntimeError as exc:
            self.error = str(exc)

    @staticmethod
    def _controller_layout_keys() -> tuple[tuple[int, str], ...]:
        return (
            (1, "playstation_layout"),
            (2, "player2_layout"),
            (3, "player3_layout"),
            (4, "player4_layout"),
        )

    def refresh_async(self, clear_error: bool = True, force_library_scan: bool = True) -> None:
        if self.background_work.paused:
            self._refresh_force_pending |= force_library_scan
            return
        if self.busy:
            self._refresh_force_pending |= force_library_scan
            return
        self.busy = True
        if clear_error:
            self.error = ""
        self._detect_emulator()
        self.status = "SSD und Spiele werden gesucht …"
        started = self._start_background_task(
            "library",
            lambda: self._refresh_worker(
                force_library_scan,
                self._library_roots,
                self._library_scan_complete,
                self._library_last_scan,
                list(self.games),
            ),
        )
        if not started:
            self.busy = False
            self._refresh_force_pending |= force_library_scan

    def _refresh_worker(
        self,
        force_library_scan: bool,
        previous_roots: tuple[tuple[str, str], ...],
        previous_scan_complete: bool,
        previous_scan_at: float,
        previous_games: list[Game],
    ) -> None:
        drives: list[Drive] = []
        roots: list[tuple[Path, str]] = []
        mount_errors: list[str] = []
        try:
            storage = self.config["storage"]
            drives = discover_drives(storage.get("preferred_labels", []))
            if storage.get("auto_mount", True):
                for drive in drives:
                    if not drive.mountpoint:
                        try:
                            mount_drive(drive, bool(storage.get("mount_read_only", False)))
                        except RuntimeError as exc:
                            mount_errors.append(str(exc))
                drives = discover_drives(storage.get("preferred_labels", []))
            roots = [
                (Path(drive.mountpoint), drive.display_name)
                for drive in drives
                if drive.mountpoint
            ]
            for raw_path in storage.get("extra_game_paths", []):
                path = Path(raw_path).expanduser()
                roots.append((path, path.name or str(path)))
            root_signature = tuple(
                sorted((str(path.absolute()), drive_name) for path, drive_name in roots)
            )
            now = time.monotonic()
            should_scan = library_scan_required(
                force=force_library_scan,
                scan_complete=previous_scan_complete,
                previous_roots=previous_roots,
                current_roots=root_signature,
                previous_scan_at=previous_scan_at,
                now=now,
                rescan_seconds=self.library_rescan_seconds,
            )
            games = (
                scan_games(roots, self.config["library"].get("extensions", []))
                if should_scan
                else previous_games
            )
            visible_count = len(collapse_game_variants(games))
            if drives:
                status = (
                    f"{visible_count} Spiele auf {len(drives)} Laufwerk(en)"
                    + (f" · {len(games)} Dateien" if len(games) != visible_count else "")
                )
            elif roots:
                status = f"{visible_count} Spiele in festen Pfaden"
            else:
                status = "Kein Spielelaufwerk gefunden"
            self._refresh_results.put(
                _RefreshResult(
                    drives=drives,
                    roots=root_signature,
                    games=games,
                    scanned=should_scan,
                    scanned_at=now if should_scan else previous_scan_at,
                    status=status,
                    error=" · ".join(mount_errors),
                )
            )
        except Exception as exc:
            self._refresh_results.put(
                _RefreshResult(
                    drives=drives,
                    roots=previous_roots,
                    games=previous_games,
                    scanned=False,
                    scanned_at=previous_scan_at,
                    status="Laufwerkserkennung fehlgeschlagen",
                    error=str(exc),
                )
            )

    def _apply_refresh_results(self) -> None:
        """Commit worker results on the UI thread as one consistent snapshot."""
        applied = False
        while True:
            try:
                result = self._refresh_results.get_nowait()
            except queue.Empty:
                break
            applied = True
            try:
                self.drives = result.drives
                self._drive_health_refresh_at = 0.0
                self.games = result.games
                self.library_games = collapse_game_variants(result.games)
                variant_counts: dict[str, int] = {}
                for game in result.games:
                    key = game.title.casefold()
                    variant_counts[key] = variant_counts.get(key, 0) + 1
                self.library_variant_counts = variant_counts
                self.game_selection = min(
                    self.game_selection, max(0, len(self.library_games) - 1)
                )
                self.scroll = max(0, self.game_selection - 5)
                if result.scanned:
                    self._library_roots = result.roots
                    self._library_scan_complete = True
                    self._library_last_scan = result.scanned_at
                    self.catalog.sync(result.games)
                    if hasattr(self,"metadata_pending"):
                        self._sort_library()
                        if not self._finish_game_info_scan(scanned=result.scanned, error=result.error):
                            self._schedule_library_info()
                if not result.scanned and hasattr(self,"metadata_full_scan_requested"):
                    self._finish_game_info_scan(scanned=False, error=result.error)
                self.recent_games = self.catalog.recent(self.library_games)
                self.today_then_text = self.catalog.today_then(self.library_games)
                self.status = result.status
                if result.error:
                    self.error = result.error
            except Exception as exc:
                self.error = str(exc)
                self.status = "Bibliothek konnte nicht aktualisiert werden"
                if hasattr(self,"metadata_full_scan_requested"):
                    self._finish_game_info_scan(scanned=False, error=str(exc))
            finally:
                self.busy = False
        if applied and self._refresh_force_pending and not self.busy:
            self._refresh_force_pending = False
            self.refresh_async(clear_error=False, force_library_scan=True)

    def run(self) -> int:
        running = True
        while running:
            if self._update_tick():
                break
            self._maintenance_tick()
            self._graphics_manager_tick()
            self._apply_refresh_results()
            self._apply_connectivity_results()
            self._apply_library_info_results()
            self._advance_library_info()
            for event in self.pg.event.get():
                if event.type == self.pg.QUIT:
                    running = False
                elif event.type == self.pg.JOYDEVICEADDED or event.type == self.pg.JOYDEVICEREMOVED:
                    self._open_joysticks()
                    self.held_controller_buttons.clear()
                    self.axis_directions.clear()
                    self.axis_repeat_at.clear()
                    self.held_hats.clear()
                    self.hat_repeat_at.clear()
                    if self.state == "controller_check":
                        self._refresh_controller_check()
                    elif self.state == "controller_test":
                        self.controller_test_message = "Controller-Verbindung geändert"
                        self.controller_test_device = ""
                        self.controller_test_exit = None
                    if self.state == "bluetooth" and not self.bluetooth_busy:
                        self._refresh_bluetooth_async(scan=False)
                elif event.type == self.pg.KEYDOWN:
                    if not self._maintenance_note_key(event) and not self._system_text_key(event):
                        running = self._handle_key(event.key)
                elif event.type == self.pg.JOYHATMOTION:
                    if self.state == "controller_test":
                        self._controller_test_event(event, f"HAT {event.hat}: {event.value}")
                        continue
                    x, y = event.value
                    key = (int(getattr(event, "instance_id", -1)), int(getattr(event, "hat", 0)))
                    direction = (int(x), -int(y))
                    previous = self.held_hats.get(key, (0, 0))
                    if direction == (0, 0):
                        self.held_hats.pop(key, None)
                        self.hat_repeat_at.pop(key, None)
                    else:
                        self.held_hats[key] = direction
                        if direction != previous:
                            self._move(*direction)
                            self.hat_repeat_at[key] = time.monotonic() + self._menu_repeat_delay()
                elif event.type == self.pg.JOYAXISMOTION:
                    if self.state == "controller_test":
                        if abs(float(event.value)) >= 0.25:
                            self._controller_test_event(event, f"ACHSE {event.axis}: {float(event.value):+.2f}")
                        continue
                    if self.state == "controller_wizard":
                        if int(getattr(event, "instance_id", -1)) == self.controller_wizard_instance_id:
                            self._capture_controller_axis(int(event.axis), float(event.value))
                        continue
                    instance_id = int(getattr(event, "instance_id", -1))
                    axis = int(event.axis)
                    key = (instance_id, axis)
                    previous = self.axis_directions.get(key, 0)
                    deadzone = float(self.config.get("input", {}).get("axis_deadzone", 0.55))
                    dx, dy, direction = axis_navigation_delta(axis, float(event.value), previous, deadzone)
                    if direction:
                        self.axis_directions[key] = direction
                        if direction != previous:
                            self.axis_repeat_at[key] = time.monotonic() + self._menu_repeat_delay()
                    else:
                        self.axis_directions.pop(key, None)
                        self.axis_repeat_at.pop(key, None)
                    if dx or dy:
                        self._move(dx, dy)
                elif event.type == self.pg.JOYBUTTONDOWN:
                    instance_id = int(getattr(event, "instance_id", -1))
                    self.last_active_controller_instance_id = instance_id
                    self.held_controller_buttons[(instance_id, event.button)] = time.monotonic()
                    if self.state == "controller_test":
                        input_settings = self.config.get("input", {})
                        layout = self._layout_for_instance(instance_id) or {}
                        back_button = int(layout.get("circle_button", input_settings.get("back_button", 1)))
                        self._controller_test_event(event, f"BUTTON {event.button}", layout)
                        if event.button == back_button:
                            self.controller_test_exit = (instance_id, event.button)
                        continue
                    if self.state == "controller_wizard":
                        if instance_id == self.controller_wizard_instance_id:
                            self._capture_controller_button(event.button)
                        continue
                    input_settings = self.config.get("input", {})
                    layout = self._layout_for_instance(instance_id) or {}
                    settings_button = int(layout.get("start_button", input_settings.get("settings_button", 7)))
                    confirm_button = int(layout.get("cross_button", input_settings.get("confirm_button", 0)))
                    back_button = int(layout.get("circle_button", input_settings.get("back_button", 1)))
                    if event.button == settings_button:
                        self._open_settings()
                    elif event.button == confirm_button:
                        self._confirm()
                    elif event.button == back_button:
                        running = self._back()
                    elif self.state == "games" and event.button == int(layout.get("select_button", input_settings.get("select_button", 6))):
                        self._toggle_library_sort()
                elif event.type == self.pg.JOYBUTTONUP:
                    instance_id = int(getattr(event, "instance_id", -1))
                    self.held_controller_buttons.pop((instance_id, event.button), None)
                    if self.state == "controller_test" and self.controller_test_exit == (instance_id, event.button):
                        self.controller_test_exit = None
            self._controller_test_tick()
            self._check_settings_hold()
            self._repeat_navigation()
            if self.controller_refresh_pending:
                self.controller_refresh_pending = False
                self._open_joysticks()
            now = time.monotonic()
            if now >= self.next_drive_refresh and self.state != "launching":
                self.next_drive_refresh = now + self.drive_poll_seconds
                self.refresh_async(clear_error=False, force_library_scan=False)
            self._draw()
            self._present()
            self.pg.display.flip()
            self._update_after_frame()
            self.clock.tick(60)
        self._graphics_manager_shutdown()
        self.menu_music.stop()
        self.pg.quit()
        return 0

    def _handle_key(self, key: int) -> bool:
        if key == self.pg.K_F5:
            self.refresh_async()
        elif key == self.pg.K_F1:
            self._open_settings()
        elif self.state == "games" and key == self.pg.K_TAB:
            self._toggle_library_sort()
        elif key == self.pg.K_F10:
            self._toggle_fullscreen()
        elif key in {self.pg.K_LEFT, self.pg.K_a}:
            self._move(-1, 0)
        elif key in {self.pg.K_RIGHT, self.pg.K_d}:
            self._move(1, 0)
        elif key in {self.pg.K_UP, self.pg.K_w}:
            self._move(0, -1)
        elif key in {self.pg.K_DOWN, self.pg.K_s}:
            self._move(0, 1)
        elif key in {self.pg.K_RETURN, self.pg.K_SPACE}:
            self._confirm()
        elif key in {self.pg.K_ESCAPE, self.pg.K_BACKSPACE}:
            return self._back()
        elif key == self.pg.K_q and self.state == "home":
            return False
        return True

    def _move(self, dx: int, dy: int) -> None:
        if self.state in GRAPHICS_MANAGER_STATES:
            self._graphics_manager_move(dx, dy)
        elif self.state in MAINTENANCE_STATES:
            self._maintenance_move(dx, dy)
        elif self.state in {"updates", "update_confirm", "update_rollback", "update_notes"}:
            self._update_move(dx, dy)
        elif self.state == "resume_game":
            self.resume_selection = (self.resume_selection + (dy or dx)) % len(self.resume_options)
        elif self.state in INFO_STATES:
            self._info_move(dx, dy)
        elif self.state in SYSTEM_STATES:
            self._system_move(dx, dy)
        elif self.state == "setup":
            self.setup_selection = (self.setup_selection + (dy or dx)) % 2
        elif self.state == "home":
            if dx:
                self.selection = (self.selection + dx) % HOME_COUNT
        elif self.state == "games" and self.library_games:
            delta = dy or dx
            self.game_selection = max(0, min(len(self.library_games) - 1, self.game_selection + delta))
            self.scroll = max(0, self.game_selection - 5)
        elif self.state == "recent" and self.recent_games:
            delta = dy or dx
            self.recent_selection = max(0, min(len(self.recent_games) - 1, self.recent_selection + delta))
        elif self.state == "gameroom":
            delta = dy or dx
            if delta:
                self.room_selection = (self.room_selection + delta) % GAME_ROOM_COUNT
        elif self.state == "nova_card_import":
            delta = dy or dx
            if delta:
                self.card_import_selection = (self.card_import_selection + delta) % 2
        elif self.state == "game_profile":
            if dy:
                self.profile_selection = (self.profile_selection + dy) % GAME_PROFILE_COUNT
            elif dx:
                self._adjust_game_profile(dx)
        elif self.state == "game_metadata":
            if dy:
                self.metadata_selection = (self.metadata_selection + dy) % METADATA_COUNT
            elif dx:
                self._adjust_game_metadata(dx)
        elif self.state == "game_discs" and self.room_discs:
            delta = dy or dx
            self.disc_selection = max(0, min(len(self.room_discs) - 1, self.disc_selection + delta))
        elif self.state == "game_media":
            delta = dy or dx
            if delta:
                self.media_selection = (self.media_selection + delta) % GAME_MEDIA_COUNT
        elif self.state == "manual" and dx:
            self._change_manual_page(dx)
        elif self.state == "hub":
            delta = dy or dx
            if delta:
                self.hub_selection = (self.hub_selection + delta) % HUB_COUNT
        elif self.state == "memory":
            self._move_memory_card(dx, dy)
        elif self.state == "memory_files" and self.savegames:
            delta = dy or dx
            self.save_selection = max(0, min(len(self.savegames) - 1, self.save_selection + delta))
            self.save_scroll = max(0, self.save_selection - 6)
            self._update_selected_save_blocks()
        elif self.state == "memory_actions":
            delta = dy or dx
            if delta:
                self.memory_action_selection = (self.memory_action_selection + delta) % MEMORY_ACTION_COUNT
        elif self.state == "memory_backups" and self.memory_backups:
            delta = dy or dx
            self.backup_selection = max(0, min(len(self.memory_backups) - 1, self.backup_selection + delta))
        elif self.state == "settings":
            delta = dy or dx
            if delta:
                self.settings_selection = (self.settings_selection + delta) % SETTINGS_COUNT
        elif self.state == "controller":
            delta = dy or dx
            if delta:
                self.controller_selection = (self.controller_selection + delta) % CONTROLLER_MENU_COUNT
        elif self.state == "controller_devices":
            delta = dy or dx
            if delta:
                count = len(self.joysticks) + 1
                self.controller_device_selection = (self.controller_device_selection + delta) % count
        elif self.state == "bluetooth":
            delta = dy or dx
            if delta and not self.bluetooth_busy:
                count = len(self.bluetooth_devices) + 2
                self.bluetooth_selection = (self.bluetooth_selection + delta) % count
        elif self.state == "audio":
            if dy:
                self.audio_selection = (self.audio_selection + dy) % AUDIO_COUNT
            elif dx:
                self._adjust_audio(dx)
        elif self.state == "menu_graphics":
            if dy:
                self.menu_graphics_selection = (self.menu_graphics_selection + dy) % MENU_GRAPHICS_COUNT
            elif dx:
                self._adjust_menu_graphics(dx)
        elif self.state == "game_graphics":
            if dy:
                self.game_graphics_selection = (self.game_graphics_selection + dy) % GAME_GRAPHICS_COUNT
            elif dx:
                self._adjust_game_graphics(dx)
        elif self.state == "power":
            delta = dy or dx
            if delta:
                self.power_selection = (self.power_selection + delta) % 3

    def _confirm(self) -> None:
        self.error = ""
        if self.state in GRAPHICS_MANAGER_STATES:
            self._graphics_manager_confirm()
        elif self.state in MAINTENANCE_STATES:
            self._maintenance_confirm()
        elif self.state in {"updates", "update_confirm", "update_rollback", "update_notes"}:
            self._update_confirm()
        elif self.state == "resume_game":
            self._confirm_resume_game()
        elif self.state in INFO_STATES:
            self._info_confirm()
        elif self.state in SYSTEM_STATES:
            self._system_confirm()
        elif self.state == "setup":
            self._confirm_setup()
        elif self.state == "home":
            if self.selection == 0:
                self._open_memory()
            elif self.selection == 1:
                self.state = "games"
            else:
                self.recent_games = self.catalog.recent(self.library_games or self.games)
                self.recent_selection = 0
                self.state = "recent"
        elif self.state == "games" and self.library_games:
            self._open_game_room(self.library_games[self.game_selection])
        elif self.state == "recent" and self.recent_games:
            self._open_game_room(self.recent_games[self.recent_selection])
        elif self.state == "gameroom":
            self._activate_game_room()
        elif self.state == "nova_card_import":
            self._confirm_nova_card_import()
        elif self.state == "game_profile":
            if self.profile_selection == len(graphics.FIELDS):
                self._open_nova_card_import()
            elif self.profile_selection == GAME_PROFILE_COUNT - 1:
                self.state = "gameroom"
            elif self.profile_selection == GAME_PROFILE_COUNT - 2:
                self._open_controller_check("game_profile")
            else:
                self._adjust_game_profile(1)
        elif self.state == "game_metadata":
            if self.metadata_selection == METADATA_COUNT - 1:
                self.state = "gameroom"
            else:
                self._adjust_game_metadata(1)
        elif self.state == "game_media":
            if self.media_selection == 0:
                self._open_manual_viewer()
            elif self.media_selection == GAME_MEDIA_COUNT - 1:
                self.state = "gameroom"
        elif self.state == "manual":
            self._change_manual_page(1)
        elif self.state == "game_discs" and self.room_discs:
            self._launch_selected_game(
                self.room_discs[self.disc_selection], use_multidisc_playlist=False
            )
        elif self.state == "hub":
            if self.hub_selection == 8:
                self._open_graphics_manager()
            elif self.hub_selection == 7:
                self._open_maintenance()
            elif self.hub_selection == 6:
                self._open_updates()
            elif self.hub_selection == 5:
                self._open_setup()
            else:
                self.state = ("stats", "health", "bios", "library_info", "achievements")[self.hub_selection]
            if self.state == "health":
                self._refresh_smart_async()
        elif self.state == "memory":
            self._confirm_memory_card()
        elif self.state == "memory_files" and self.savegames:
            entry = self.savegames[self.save_selection]
            if entry.kind == "SAVEGAME":
                self.memory_slots[self.memory_slot] = entry
                self._load_memory_card_views()
                self.memory_focus = "grid"
                self.memory_block = 0
                self.state = "memory"
            else:
                self.state = "memory_actions"
                self.memory_action_selection = 0
        elif self.state == "memory_actions":
            self._activate_memory_action()
        elif self.state == "memory_backups" and self.memory_backups:
            self.memory_pending = "restore" if self.memory_backups[self.backup_selection].has_manifest else "restore_legacy"
            self.state = "memory_confirm"
        elif self.state == "memory_confirm":
            self._execute_memory_action()
        elif self.state == "settings":
            self._activate_setting()
        elif self.state == "controller":
            if self.controller_selection < 4:
                self._open_controller_devices(self.controller_selection + 1)
            elif self.controller_selection == 4:
                self._open_bluetooth()
            elif self.controller_selection == 5:
                self._open_controller_test()
            else:
                self._open_controller_check("controller")
        elif self.state == "controller_check":
            self._refresh_controller_check()
        elif self.state == "controller_devices":
            if self.controller_device_selection >= len(self.joysticks):
                self.state = "controller"
            else:
                self._start_controller_wizard(
                    self.controller_device_player,
                    self.joysticks[self.controller_device_selection],
                )
        elif self.state == "bluetooth":
            self._activate_bluetooth()
        elif self.state == "audio":
            if self.audio_selection == AUDIO_COUNT - 1:
                self.state = "settings"
            else:
                self._adjust_audio(1)
        elif self.state == "menu_graphics":
            if self.menu_graphics_selection == MENU_GRAPHICS_COUNT - 1:
                self.state = "settings"
            else:
                self._adjust_menu_graphics(1)
        elif self.state == "game_graphics":
            if self.game_graphics_selection == GAME_GRAPHICS_COUNT - 1:
                self.state = "settings"
            else:
                self._adjust_game_graphics(1)
        elif self.state == "power":
            self._select_power_action()
        elif self.state == "power_confirm":
            self._execute_power_action()

    def _open_memory(self, *, show_overview: bool = True) -> None:
        if self.state not in {"memory", "memory_files", "memory_actions", "memory_backups", "memory_confirm"}:
            self.memory_return_state = self.state
            self.memory_page = 0
            self.memory_slot = 0
            self.memory_block = 0
        self.savegames = scan_savegames(self.config)
        self.save_selection = min(self.save_selection, max(0, len(self.savegames) - 1))
        self.save_scroll = max(0, self.save_selection - 6)
        self.backup_root, self.backup_label = choose_backup_root(self.config, self.drives)
        self.backup_free_space = free_space(self.backup_root)
        self._update_selected_save_blocks()
        previous = getattr(self, "memory_slots", [None, None])
        by_path = {entry.path: entry for entry in self.savegames if entry.kind == "SAVEGAME"}
        self.memory_slots = [by_path.get(entry.path) if entry else None for entry in previous]
        if self.memory_slots[0] is None:
            selected = self._selected_save()
            self.memory_slots[0] = (selected if selected and selected.kind == "SAVEGAME"
                                    else next(iter(by_path.values()), None))
        if not hasattr(self, "memory_slot"):
            self.memory_slot, self.memory_block, self.memory_button = 0, 0, 0
        self.memory_focus = "grid"
        self._load_memory_card_views()
        self.memory_overview_items = memory_overview(self.savegames)
        self.memory_overview = show_overview
        self.memory_page = min(getattr(self, "memory_page", 0), max(0, (len(self.memory_overview_items)-1)//30))
        self.state = "memory"
        self.status = f"{len(self.memory_overview_items)} Einträge · Steuerkreuz zur Mitte: Seitenwechsel"

    def _load_memory_card_views(self) -> None:
        # Read once on entering/changing a card, never in the render loop.
        self.memory_card_views = [None, None]
        self.memory_card_errors = ["", ""]
        self.memory_icon_cache = {}
        for slot, entry in enumerate(self.memory_slots):
            if entry is None:
                continue
            try:
                self.memory_card_views[slot] = read_memory_card(entry.path)
            except MemoryCardError as exc:
                self.memory_card_errors[slot] = str(exc)

    def _move_memory_card(self, dx: int, dy: int) -> None:
        if self.memory_focus == "actions":
            if dx:
                self.memory_slot = 0 if dx < 0 else 1
                self.memory_block = (self.memory_block // 3) * 3 + (2 if dx < 0 else 0)
                self.memory_focus = "grid"
            elif dy:
                self.memory_button = (self.memory_button + dy) % 4
            return
        row, col = divmod(self.memory_block, 3)
        if dx and ((self.memory_slot == 0 and col == 2 and dx > 0)
                   or (self.memory_slot == 1 and col == 0 and dx < 0)):
            self.memory_focus = "actions"
        else:
            row = max(0, min(4, row + dy))
            col = max(0, min(2, col + dx))
            self.memory_block = row * 3 + col

    def _selected_overview_item(self):
        index = self.memory_page * 30 + self.memory_slot * 15 + self.memory_block
        return self.memory_overview_items[index] if index < len(self.memory_overview_items) else None

    def _confirm_memory_overview(self) -> None:
        if self.memory_focus == "actions":
            if self.memory_button in {1, 2}:
                delta = -1 if self.memory_button == 1 else 1
                last = max(0, (len(self.memory_overview_items)-1)//30)
                self.memory_page = max(0, min(last, self.memory_page + delta))
                return
            if self.memory_button == 3:
                self._back()
                return
        item = self._selected_overview_item()
        if item is None:
            self.error = "Hier ist kein weiterer Eintrag."
            return
        self.save_selection = next(i for i, entry in enumerate(self.savegames) if entry.path == item.entry.path)
        if self.memory_focus == "actions" and item.entry.kind == "SAVEGAME":
            self.memory_slots[0] = item.entry
            self.memory_slots[1] = None
            self.memory_slot = 0
            self.memory_block = item.block.number - 1 if item.block else 0
            self.memory_overview = False
            self.memory_focus = "grid"
            self._load_memory_card_views()
            return
        self.memory_action_selection = 0
        self.state = "memory_actions"

    def _confirm_memory_card(self) -> None:
        if getattr(self, "memory_overview", False):
            self._confirm_memory_overview()
            return
        if self.memory_focus == "actions" and self.memory_button == 0:
            self.state = "memory_files"
            self.status = f"Datei für Kartenansicht {self.memory_slot + 1} auswählen · Savestates: Dateiverwaltung"
            return
        if self.memory_focus == "actions" and self.memory_button == 3:
            self._back()
            return
        entry = self.memory_slots[self.memory_slot]
        if entry is None:
            self.error = "Zuerst eine Kartendatei über KARTE WÄHLEN auswählen."
            return
        self.save_selection = next((index for index, item in enumerate(self.savegames)
                                    if item.path == entry.path), 0)
        self.memory_action_selection = 0
        if self.memory_focus == "actions":
            self.memory_action_selection = self.memory_button - 1
            self._activate_memory_action()
        else:
            self.state = "memory_actions"

    def _selected_save(self) -> SaveEntry | None:
        if not self.savegames:
            return None
        return self.savegames[self.save_selection]

    def _update_selected_save_blocks(self) -> None:
        entry = self._selected_save()
        self.selected_save_blocks = (
            used_ps1_blocks(entry.path)
            if entry is not None and entry.kind == "SAVEGAME"
            else None
        )

    def _activate_memory_action(self) -> None:
        entry = self._selected_save()
        if entry is None:
            self.state = "memory"
            return
        if self.memory_action_selection == 0:
            try:
                create_backup(entry, self.backup_root)
                self.status = f"Backup von {entry.title} erstellt · {self.backup_label}"
                self.state = "memory"
            except (RuntimeError, OSError) as exc:
                self.error = str(exc)
        elif self.memory_action_selection == 1:
            self.memory_backups = scan_backups(entry, self.backup_root)
            self.backup_selection = 0
            if self.memory_backups:
                self.state = "memory_backups"
            else:
                self.error = "Für diesen Spielstand ist noch kein Backup vorhanden."
        elif self.memory_action_selection == 3:
            self._open_backup_status()
        elif self.memory_action_selection == 2:
            self.memory_pending = "trash"
            self.state = "memory_confirm"
        else:
            self.state = "memory"

    def _open_backup_status(self) -> None:
        entry = self._selected_save()
        if entry is None:
            return
        backups = scan_backups(entry, self.backup_root)
        assigned = [backup for backup in backups if backup.has_manifest]
        space = free_space(self.backup_root)
        latest = assigned[0] if assigned else None
        result = "KEINE ZUGEORDNETE SICHERUNG"
        if latest:
            try:
                verify_backup(entry, latest, self.backup_root)
                result = "PRÜFSUMME UND ZUORDNUNG OK"
            except RuntimeError as exc:
                result = str(exc)
        self.backup_status_rows = (
            ("ZIEL", str(self.backup_root)),
            ("FREIER PLATZ", "UNBEKANNT" if space is None else format_size(space)),
            ("ZUGEORDNET / ALT", f"{len(assigned)} / {len(backups)-len(assigned)}"),
            ("LETZTE SICHERUNG", "KEINE" if latest is None else time.strftime("%d.%m.%Y %H:%M", time.localtime(latest.modified))),
            ("PRÜFUNG", result),
        )
        self.state = "memory_status"

    def _execute_memory_action(self) -> None:
        entry = self._selected_save()
        if entry is None:
            self._open_memory()
            return
        try:
            if self.memory_pending in {"restore", "restore_legacy"} and self.memory_backups:
                backup = self.memory_backups[self.backup_selection]
                if self.memory_pending == "restore_legacy":
                    backup = adopt_legacy_backup(entry, backup, self.backup_root)
                restore_backup(entry, backup, self.backup_root)
                message = f"{entry.title} wurde wiederhergestellt"
            elif self.memory_pending == "trash":
                create_backup(entry, self.backup_root, reason="vor-papierkorb")
                move_to_trash(entry, self.config)
                message = f"{entry.title} wurde gesichert und in den Papierkorb verschoben"
            else:
                self.state = "memory"
                return
        except (RuntimeError, OSError) as exc:
            self.error = str(exc)
            self.state = "memory_actions"
            return
        finally:
            self.memory_pending = ""
        self._open_memory()
        self.status = message

    def _open_settings(self) -> None:
        if self.state in GRAPHICS_MANAGER_STATES:
            return
        if self.state in {"updates", "update_confirm"}:
            return
        if self.state == "setup":
            self.state = "controller"
            self.controller_selection = 0
            return
        if self.state in {"launching", "resume_game"} or self.state in SYSTEM_STATES or self.state in INFO_STATES:
            return
        if self.state not in {
            "settings", "controller", "controller_devices", "controller_wizard", "bluetooth", "controller_test", "controller_check",
            "audio", "menu_graphics", "game_graphics", "power", "power_confirm", "hub",
            "stats", "health", "bios", "library_info", "achievements", "manual"
        }:
            self.settings_return_state = self.state
        self.state = "settings"
        self.settings_selection = 0
        self.held_controller_buttons.clear()
        self.error = ""

    def _check_settings_hold(self) -> None:
        if self.state in GRAPHICS_MANAGER_STATES:
            return
        if self.state in {"updates", "update_confirm"}:
            return
        if self.state == "resume_game" or self.state in SYSTEM_STATES or self.state in INFO_STATES:
            return
        if self.state in {
            "settings", "controller", "controller_devices", "controller_wizard", "bluetooth", "controller_test", "controller_check",
            "audio", "menu_graphics", "game_graphics", "power", "power_confirm", "launching",
            "hub", "stats", "health", "bios", "library_info", "achievements", "setup"
        }:
            return
        now = time.monotonic()
        if any(now - started >= 2.5 for started in self.held_controller_buttons.values()):
            self._open_settings()
            self.status = "Systemmenü über Notzugang geöffnet"

    def _t(self, text: str) -> str:
        return translator(normalize_language(self.config.get("language", "de"))).translate(text)

    def _toggle_language(self) -> None:
        previous = self.config.get("language", "de")
        self.config["language"] = "de" if normalize_language(previous) == "en" else "en"
        try:
            save_config(self.config, self.config_path)
            self.error = ""
        except RuntimeError as exc:
            self.config["language"] = previous
            self.error = str(exc)

    def _activate_setting(self) -> None:
        if self.settings_selection == 9:
            self.state = "metadata_status"
            self.metadata_selection_status = 0
            return
        if self.settings_selection == 8:
            self._open_connectivity()
            return
        if self.settings_selection == 0:
            self.state = "controller"
            self.controller_selection = 0
        elif self.settings_selection == 1:
            self.refresh_async()
            self.status = "Laufwerke werden neu eingelesen …"
        elif self.settings_selection == 2:
            self.state = "audio"
            self.audio_selection = 0
        elif self.settings_selection == 3:
            self.state = "menu_graphics"
            self.menu_graphics_selection = 0
        elif self.settings_selection == 4:
            self.state = "game_graphics"
            self.game_graphics_selection = 0
        elif self.settings_selection == 5:
            self.health = read_system_health()
            self.hub_selection = 0
            self.state = "hub"
        elif self.settings_selection == 6:
            self.state = "power"
            self.power_selection = 0
        else:
            self._toggle_language()

    def _save_option(self, status: str, refresh_music: bool = False) -> None:
        try:
            save_config(self.config, self.config_path)
            if refresh_music:
                self.menu_music.refresh()
            self.status = status
        except RuntimeError as exc:
            self.error = str(exc)

    def _adjust_audio(self, direction: int) -> None:
        if self.audio_selection == 0:
            self.audio_output_selection = (self.audio_output_selection + direction) % len(AUDIO_OUTPUTS)
            label, device = AUDIO_OUTPUTS[self.audio_output_selection]
            self.config.setdefault("emulator", {})["audio_device"] = device
            try:
                save_config(self.config, self.config_path)
                self.menu_music.switch_device(device)
                self.status = f"Audioausgang: {label}"
            except RuntimeError as exc:
                self.error = str(exc)
        elif self.audio_selection == 1:
            music = self.config.setdefault("menu_music", {})
            music["enabled"] = not bool(music.get("enabled", True))
            self._save_option("Menümusik ein" if music["enabled"] else "Menümusik aus", True)
        elif self.audio_selection == 2:
            music = self.config.setdefault("menu_music", {})
            current = int(music.get("volume", 65))
            music["volume"] = max(0, min(100, current + direction * 5))
            self._save_option(f"Menümusik: {music['volume']} %", True)

    def _adjust_menu_graphics(self, direction: int) -> None:
        display = self.config.setdefault("display", {})
        row = self.menu_graphics_selection
        if row == 0:
            self._toggle_fullscreen()
            return
        if row == 1:
            display["menu_filter"] = "sharp" if display.get("menu_filter", "smooth") == "smooth" else "smooth"
            status = "Menüfilter: " + ("Scharf" if display["menu_filter"] == "sharp" else "Glatt")
        elif row == 2:
            display["animations"] = not bool(display.get("animations", True))
            status = "Animationen ein" if display["animations"] else "Animationen aus"
        elif row == 3:
            choices = (0, 15, 30, 45)
            current = int(display.get("scanlines", 0))
            index = choices.index(current) if current in choices else 0
            display["scanlines"] = choices[(index + direction) % len(choices)]
            status = f"Scanlines: {display['scanlines']} %"
        elif row == 4:
            intro = self.config.setdefault("game_intro", {})
            intro["enabled"] = not bool(intro.get("enabled", True))
            status = "Spielstart-Intro ein" if intro["enabled"] else "Spielstart-Intro aus"
        else:
            return
        self._save_option(status)

    def _adjust_game_graphics(self, direction: int) -> None:
        emulator = self.config.setdefault("emulator", {})
        performance = self.config.setdefault("performance", {})
        row = self.game_graphics_selection
        if row == 0:
            emulator["video_smooth"] = not bool(emulator.get("video_smooth", False))
            status = "Spielfilter: Glatt" if emulator["video_smooth"] else "Spielfilter: Scharf"
        elif row == 1:
            emulator["video_vsync"] = not bool(emulator.get("video_vsync", True))
            status = "VSync ein" if emulator["video_vsync"] else "VSync aus"
        elif row == 2:
            emulator["video_scale_integer"] = not bool(emulator.get("video_scale_integer", False))
            status = "Ganzzahlige Skalierung ein" if emulator["video_scale_integer"] else "Ganzzahlige Skalierung aus"
        elif row == 3:
            emulator["low_latency"] = not bool(emulator.get("low_latency", False))
            status = "Controller-Latenz: Niedrig" if emulator["low_latency"] else "Controller-Latenz: Normal"
        elif row == 4:
            input_settings = self.config.setdefault("input", {})
            choices = (150, 225, 300, 400, 500)
            current = int(input_settings.get("menu_repeat_delay_ms", 300))
            index = min(range(len(choices)), key=lambda item: abs(choices[item] - current))
            input_settings["menu_repeat_delay_ms"] = choices[(index + direction) % len(choices)]
            status = f"Menü-Wiederholung: {input_settings['menu_repeat_delay_ms']} ms"
        elif row == 5:
            performance["enabled"] = not bool(performance.get("enabled", True))
            status = "Performance-Modus ein" if performance["enabled"] else "Performance-Modus aus"
        elif row == 6:
            choices = ((1280, 720), (1920, 1080))
            current = (
                int(performance.get("output_width", 1280)),
                int(performance.get("output_height", 720)),
            )
            index = choices.index(current) if current in choices else 0
            width, height = choices[(index + direction) % len(choices)]
            performance["output_width"] = width
            performance["output_height"] = height
            performance["output_refresh_hz"] = 60
            performance["force_output_mode"] = True
            status = f"Spielausgabe: {width}×{height} / PAL 50 · NTSC 60 Hz"
        elif row == 7:
            performance["hardware_test_mode"] = not bool(
                performance.get("hardware_test_mode", False)
            )
            status = (
                "Hardware-Testmodus ein · nach dem Test wieder ausschalten"
                if performance["hardware_test_mode"]
                else "Hardware-Testmodus aus"
            )
        else:
            return
        self._save_option(status)

    def _menu_repeat_delay(self) -> float:
        milliseconds = int(self.config.get("input", {}).get("menu_repeat_delay_ms", 300))
        return max(0.10, min(1.0, milliseconds / 1000.0))

    def _repeat_navigation(self) -> None:
        now = time.monotonic()
        interval = int(self.config.get("input", {}).get("menu_repeat_interval_ms", 110)) / 1000.0
        interval = max(0.05, min(0.5, interval))
        for key, direction in tuple(self.axis_directions.items()):
            if now < self.axis_repeat_at.get(key, now + 1):
                continue
            vector = NAVIGATION_AXES.get(key[1])
            if vector:
                self._move(vector[0] * direction, vector[1] * direction)
            self.axis_repeat_at[key] = now + interval
        for key, direction in tuple(self.held_hats.items()):
            if now < self.hat_repeat_at.get(key, now + 1):
                continue
            self._move(*direction)
            self.hat_repeat_at[key] = now + interval

    def _select_power_action(self) -> None:
        if self.power_selection == 2:
            self.state = "settings"
            return
        self.power_pending = "reboot" if self.power_selection == 0 else "poweroff"
        self.state = "power_confirm"

    def _execute_power_action(self) -> None:
        if not self.power_pending:
            self.state = "power"
            return
        label = "Neustart" if self.power_pending == "reboot" else "Ausschalten"
        self.menu_music.stop()
        try:
            request_power_action(self.power_pending)
            self.status = f"{label} wird ausgeführt …"
            self.state = "launching"
        except RuntimeError as exc:
            self.error = str(exc)
            self.menu_music.start()
            self.state = "power"

    def _toggle_fullscreen(self) -> None:
        self.fullscreen = not self.fullscreen
        self.display = self._open_display()
        self.config["display"]["fullscreen"] = self.fullscreen
        try:
            save_config(self.config, self.config_path)
            self.status = "Vollbild aktiviert" if self.fullscreen else "Fenstermodus aktiviert"
        except RuntimeError as exc:
            self.error = str(exc)

    def _open_controller_devices(self, player: int) -> None:
        if not self.joysticks:
            self.error = f"Controller für Spieler {player} ist nicht verbunden."
            return
        self.controller_device_player = player
        assigned = self._joystick_for_player(player)
        active = next(
            (joystick for joystick in self.joysticks
             if player == 1 and int(joystick.get_instance_id()) ==
             getattr(self, "last_active_controller_instance_id", -1)),
            None,
        )
        try:
            self.controller_device_selection = self.joysticks.index(active or assigned)
        except ValueError:
            self.controller_device_selection = min(player - 1, len(self.joysticks) - 1)
        self.state = "controller_devices"
        self.error = ""

    def _start_controller_wizard(self, player: int = 1, joystick: Any | None = None) -> None:
        joystick = joystick or self._joystick_for_player(player)
        if joystick is None:
            self.error = f"Controller für Spieler {player} ist nicht verbunden."
            return
        self.controller_wizard_step = 0
        self.controller_wizard_buttons = {}
        self.controller_wizard_axis_rest = {}
        try:
            self.controller_wizard_axis_rest = {
                axis: float(joystick.get_axis(axis))
                for axis in range(joystick.get_numaxes())
            }
        except (AttributeError, IndexError, TypeError):
            pass
        self.controller_wizard_player = player
        self.controller_wizard_device = joystick.get_name()
        self.controller_wizard_guid = self._joystick_guid(joystick)
        self.controller_wizard_instance_id = int(joystick.get_instance_id())
        self.state = "controller_wizard"
        self.error = ""

    def _capture_controller_button(self, button: int) -> None:
        step = PLAYSTATION_BUTTON_STEPS[self.controller_wizard_step][0]
        if playstation_button_conflict(button, self.controller_wizard_buttons):
            self.error = f"Taste {button} wurde bereits zugewiesen. Bitte eine andere Taste drücken."
            return
        self.error = ""
        self.controller_wizard_buttons[step] = button
        self._advance_controller_wizard()

    def _capture_controller_axis(self, axis: int, value: float) -> None:
        """Accept analog L2/R2 from USB adapters that expose triggers as axes."""
        step = PLAYSTATION_BUTTON_STEPS[self.controller_wizard_step][0]
        if step not in {"l2_button", "r2_button"}:
            return
        resting = self.controller_wizard_axis_rest.get(axis)
        if resting is None:
            self.controller_wizard_axis_rest[axis] = value
            return
        if abs(value - resting) < 0.7:
            return
        direction = "+" if value > resting else "-"
        key = step.replace("_button", "_axis")
        binding = f"{direction}{axis}"
        if binding in (self.controller_wizard_buttons.get("l2_axis"),
                       self.controller_wizard_buttons.get("r2_axis")):
            self.error = "Diese Achse ist bereits einem Trigger zugewiesen."
            return
        self.error = ""
        self.controller_wizard_buttons[key] = binding
        self._advance_controller_wizard()

    def _advance_controller_wizard(self) -> None:
        self.controller_wizard_step += 1
        if self.controller_wizard_step < len(PLAYSTATION_BUTTON_STEPS):
            return

        joystick = next(
            (item for item in self.joysticks
             if int(item.get_instance_id()) == self.controller_wizard_instance_id), None
        )
        if joystick is None:
            self.error = "Controller wurde getrennt. Die bisherige Belegung bleibt erhalten."
            self.state = "controller"
            return
        candidate = copy.deepcopy(self.config)
        emulator_settings = candidate.setdefault("emulator", {})
        layout_key = dict(self._controller_layout_keys())[self.controller_wizard_player]
        playstation_layout = emulator_settings.setdefault(layout_key, {})
        old_layout = dict(playstation_layout)
        for key in ("dpad_hat", "dpad_x_axis", "dpad_y_axis"):
            playstation_layout.pop(key, None)
        for trigger in ("l2", "r2"):
            if f"{trigger}_axis" in self.controller_wizard_buttons:
                playstation_layout.pop(f"{trigger}_button", None)
            else:
                playstation_layout.pop(f"{trigger}_axis", None)
        playstation_layout.update(self.controller_wizard_buttons)
        dpad_layout: dict[str, int] = {}
        if joystick is not None:
            try:
                if joystick.get_numhats() > 0:
                    dpad_layout = {"dpad_hat": 0}
                    playstation_layout.pop("dpad_x_axis", None)
                    playstation_layout.pop("dpad_y_axis", None)
                elif joystick.get_numaxes() >= 8:
                    dpad_layout = {"dpad_x_axis": 6, "dpad_y_axis": 7}
                    playstation_layout.pop("dpad_hat", None)
            except (AttributeError, TypeError):
                pass
        playstation_layout.update(
            {
                "enabled": True,
                "device_name": self.controller_wizard_device,
                "device_guid": self.controller_wizard_guid,
                "player_index": self.joysticks.index(joystick),
                **dpad_layout,
            }
        )
        # Trigger axes are not stick axes (notably axes 2/5 on the receiver).
        trigger_axes = {
            int(str(self.controller_wizard_buttons[key]).lstrip("+-"))
            for key in ("l2_axis", "r2_axis") if key in self.controller_wizard_buttons
        }
        dpad_axes = {playstation_layout.get(key) for key in ("dpad_x_axis", "dpad_y_axis")}
        stick_axes = [axis for axis in range(joystick.get_numaxes())
                      if axis not in trigger_axes and axis not in dpad_axes]
        axis_keys = ("left_x_axis", "left_y_axis", "right_x_axis", "right_y_axis")
        old_axes = [old_layout.get(key) for key in axis_keys]
        same_device = (bool(self.controller_wizard_guid)
                       and old_layout.get("device_guid") == self.controller_wizard_guid)
        if (same_device and all(isinstance(axis, int) and axis in stick_axes for axis in old_axes)
                and len(set(old_axes)) == len(axis_keys)):
            stick_axes = old_axes
        for key in axis_keys:
            playstation_layout.pop(key, None)
        for key, axis in zip(axis_keys, stick_axes):
            playstation_layout[key] = axis
        # Moving a connected device to another player keeps its old mapping,
        # but deactivates the old slot so one press cannot reach two ports.
        for other_player, other_key in self._controller_layout_keys():
            other_layout = emulator_settings.get(other_key)
            assigned = getattr(self, "player_joysticks", {}).get(other_player)
            if (other_player != self.controller_wizard_player
                    and isinstance(other_layout, dict) and assigned is joystick):
                other_layout["enabled"] = False
        if self.controller_wizard_player == 1:
            input_settings = candidate.setdefault("input", {})
            input_settings.update(
                {
                    "confirm_button": self.controller_wizard_buttons["cross_button"],
                    "back_button": self.controller_wizard_buttons["circle_button"],
                    "settings_button": self.controller_wizard_buttons["start_button"],
                }
            )
            emulator_settings.setdefault("exit_hotkey", {}).update(
                {
                    "enable_button": self.controller_wizard_buttons["select_button"],
                    "exit_button": self.controller_wizard_buttons["start_button"],
                }
            )
        try:
            save_config(candidate, self.config_path)
            self.config = candidate
            self._sync_controller_assignments()
            self.status = f"PlayStation-Layout für Spieler {self.controller_wizard_player} gespeichert"
            self.state = "controller"
        except (RuntimeError, OSError) as exc:
            self.error = str(exc)
            self.state = "controller"

    def _open_bluetooth(self) -> None:
        if self.state == "controller":
            self.bluetooth_return_state = "controller"
        self.state = "bluetooth"
        self.bluetooth_selection = 0
        self.error = ""
        self._refresh_bluetooth_async(scan=True)

    def _refresh_bluetooth_async(self, *, scan: bool) -> None:
        if self.bluetooth_busy:
            return
        self.bluetooth_busy = True
        self.error = ""
        self.status = "Bluetooth-Controller werden gesucht …" if scan else "Bluetooth wird aktualisiert …"

        def worker() -> None:
            try:
                devices = self.bluetooth_manager.scan() if scan else self.bluetooth_manager.devices()
                self.bluetooth_devices = devices
                self.bluetooth_selection = min(self.bluetooth_selection, len(devices) + 1)
                self.status = f"{len(devices)} Bluetooth-Gerät(e) gefunden"
            except BluetoothError as exc:
                self.error = str(exc)
                self.status = "Bluetooth nicht verfügbar"
            finally:
                self.bluetooth_busy = False

        if not self._start_background_task("bluetooth", worker):
            self.bluetooth_busy = False

    def _activate_bluetooth(self) -> None:
        if self.bluetooth_busy:
            return
        if self.bluetooth_selection == 0:
            self._refresh_bluetooth_async(scan=True)
            return
        device_index = self.bluetooth_selection - 1
        if device_index >= len(self.bluetooth_devices):
            self._back()
            return
        device = self.bluetooth_devices[device_index]
        self.bluetooth_busy = True
        self.error = ""
        self.status = f"{device.name} wird {'verbunden' if device.paired else 'gekoppelt'} …"

        def worker() -> None:
            try:
                if device.paired:
                    devices = self.bluetooth_manager.connect(device.address)
                    message = f"{device.name} verbunden"
                else:
                    devices = self.bluetooth_manager.pair(device.address)
                    message = f"{device.name} gekoppelt und verbunden"
                self.bluetooth_devices = devices
                self.controller_refresh_pending = True
                self.status = message + " · danach Spieler auswählen und Layout einrichten"
            except BluetoothError as exc:
                self.error = str(exc)
            finally:
                self.bluetooth_busy = False

        if not self._start_background_task("bluetooth", worker):
            self.bluetooth_busy = False

    def _open_game_room(self, game: Game) -> None:
        self.room_return_state = self.state if self.state in {"games", "recent"} else "games"
        self.room_game = game
        self.room_discs = related_discs(game, self.games)
        self.room_selection = 0
        self.disc_selection = 0
        self.state = "gameroom"
        self.status = f"Game Room: {game.title}"
        self._queue_cover_download(game, delay_seconds=0.0)

    def _queue_cover_download(self, game: Game, *, delay_seconds: float = 0.45) -> None:
        """Fetch the stable selection only, never blocking menu navigation."""
        if not getattr(self, "metadata_manual_covers", False) and not bool(self.config.get("library", {}).get("download_missing_covers", True)):
            return
        key = game_key(game)
        if (
            self._game_cover(game) is not None
            or key in self.cover_downloads
            or key in self.cover_failures
            or self.cover_downloads
        ):
            return
        now = time.monotonic()
        if self.cover_candidate_key != key:
            self.cover_candidate_key = key
            self.cover_candidate_since = now
            if delay_seconds > 0:
                return
        if now - self.cover_candidate_since < delay_seconds:
            return
        self.cover_downloads.add(key)

        def worker() -> None:
            try:
                target = fetch_libretro_cover(game, self.catalog.path.parent / "covers", extra_titles=tuple(self.catalog.record(game).get("metadata", {}).get("cover_titles", ())))
                if target is not None:
                    self.cover_cache.pop(key, None)
                else:
                    self.cover_failures.add(key)
            finally:
                self.cover_downloads.discard(key)

        if not self._start_background_task("cover", worker):
            self.cover_downloads.discard(key)

    def _activate_game_room(self) -> None:
        game = self.room_game
        if game is None:
            self.state = "games"
            return
        record = self.catalog.record(game)
        if self.room_selection in {0, 1}:
            self._launch_selected_game(game)
        elif self.room_selection == 2:
            self.profile_selection = 0
            self.state = "game_profile"
        elif self.room_selection == 3:
            self.room_discs = related_discs(game, self.games)
            self.disc_selection = 0
            self.state = "game_discs"
        elif self.room_selection == 4:
            self._open_memory()
            needle = game.title.casefold()
            match = next(
                (index for index, entry in enumerate(self.savegames) if needle in entry.title.casefold() or entry.title.casefold() in needle),
                None,
            )
            if match is not None:
                self.save_selection = match
                self.save_scroll = max(0, match - 6)
                if self.savegames[match].kind == "SAVEGAME":
                    self.memory_slot = 0
                    self.memory_slots[0] = self.savegames[match]
                    self._load_memory_card_views()
                overview_index = next((i for i, item in enumerate(self.memory_overview_items)
                                       if item.entry.path == self.savegames[match].path), 0)
                self.memory_page = overview_index // 30
                self.memory_slot = (overview_index % 30) // 15
                self.memory_block = overview_index % 15
            else:
                self.status = f"Kein eindeutig zuordenbarer Spielstand für {game.title}"
        elif self.room_selection == 5:
            self.media_selection = 0
            self.state = "game_media"
        elif self.room_selection == 6:
            self.details_selection = 0
            self.state = "game_details"
        elif self.room_selection == 7:
            active = self.catalog.toggle(game, "favorite")
            self.status = "Favorit gespeichert" if active else "Favorit entfernt"
        elif self.room_selection == 8:
            active = self.catalog.toggle(game, "completed")
            self.status = "Als durchgespielt markiert" if active else "Durchgespielt-Markierung entfernt"
        elif self.room_selection == 10:
            self._open_compatibility()
        elif self.room_selection == 9:
            active = self.catalog.toggle(game, "safe_mode")
            self.status = "Nova Safe Mode aktiviert" if active else "Nova Safe Mode deaktiviert"
        else:
            self.room_game = None
            self.room_discs = []
            self.state = self.room_return_state

    def _profile_values(self) -> tuple[tuple[str, tuple[Any, ...]], ...]:
        return tuple((key, choices) for key, _label, choices, _default in graphics.FIELDS) + (
            ("nova_graphics_import_card", ()),
            ("backend", ("auto", "retroarch", "duckstation")),
            ("core", ("auto", "pcsx_rearmed_libretro.so", "swanstation_libretro.so", "mednafen_psx_hw_libretro.so")),
            ("internal_resolution", ("native", "2x", "3x", "4x")),
            ("widescreen", (False, True)),
            ("video_smooth", (False, True)),
            ("video_vsync", (True, False)),
            ("low_latency", (False, True)),
            ("runahead_frames", (0, 1, 2)),
            ("frameskip", (0, 1, 2, 3)),
            ("shader", ("none", "crt-pi")),
            ("game_volume", (100, 90, 80, 70, 60, 50, 25, 0)),
            ("audio_latency_ms", (64, 96, 128, 48)),
            ("live_performance", (True, False)),
            ("ps1_region", ("auto", "pal", "ntsc-u", "ntsc-j")),
            ("controller_type_p1", ("digital", "dual_analog", "dualshock")),
            ("controller_type_p2", ("digital", "dual_analog", "dualshock")),
            ("controller_type_p3", ("digital", "dual_analog", "dualshock")),
            ("controller_type_p4", ("digital", "dual_analog", "dualshock")),
            ("controller_port_p1", (1, 2, 3, 4)),
            ("controller_port_p2", (1, 2, 3, 4)),
            ("controller_port_p3", (1, 2, 3, 4)),
            ("controller_port_p4", (1, 2, 3, 4)),
            ("vibration", (True, False)),
            ("multitap", ("auto", "disabled", "port 1 only")),
            ("memory_card_1", ("per_game", "shared", "disabled")),
            ("memory_card_2", ("disabled", "shared", "per_game")),
            ("duckstation_pgxp", (False, True)),
            ("duckstation_renderer", ("Automatic", "Vulkan", "OpenGL", "Software")),
            ("quick_save_enabled", (True, False)),
        )

    def _adjust_game_profile(self, direction: int) -> None:
        game = self.room_game
        if game is None or self.profile_selection >= len(self._profile_values()):
            return
        field, choices = self._profile_values()[self.profile_selection]
        if not choices:  # explicit action, never a stored profile setting
            return
        profile = self.catalog.record(game).setdefault("profile", {})
        default = graphics.DEFAULTS.get(field, self.config.get("emulator", {}).get(field, choices[0]))
        current = graphics.values(profile)[field] if field in graphics.DEFAULTS else profile.get(field, default)
        try:
            index = choices.index(current)
        except ValueError:
            index = 0
        value = choices[(index + direction) % len(choices)]
        self.catalog.update_profile(game, field, value)
        if field == "nova_graphics_enabled" and value:
            self.status = "NOVA Graphics aktiv: Memory Card wird bei Bedarf übernommen."
        elif field == "nova_graphics_enabled":
            self.status = "NOVA Graphics aus: bisheriger Emulator und Speicherstände."
        else:
            self.status = f"Spielprofil gespeichert: {field} = {value}"

    def _open_nova_card_import(self) -> None:
        game = self.room_game
        if game is None:
            return
        try:
            playlist_dir = self.catalog.path.parent / "playlists"
            launch_path = ensure_runtime_playlist(game, self.games, playlist_dir)
            collision_warning = playlist_legacy_warning(game, self.games, playlist_dir, launch_path)
            if collision_warning:
                raise PS1MediaError(collision_warning)
            validate_ps1_media(launch_path)
            root = novapsx_data_root(self.catalog.effective_settings(game, self.config["emulator"]))
            unique = graphics_cards.unambiguous_game(launch_path, (item.path for item in self.games))
            plan = graphics_cards.inspect(root, launch_path, unique=unique)
            if plan.status == "identical":
                self.status = "Beide Memory Cards enthalten bereits denselben Stand."
                return
            if plan.status not in {"ready", "conflict"}:
                self.error = plan.detail or "Keine übertragbare Memory Card gefunden."
                return
            self.card_import_request = (root, launch_path, plan, unique)
            self.card_import_selection = 1  # Cancel by default.
            self.state = "nova_card_import"
        except (OSError, ValueError, PS1MediaError) as exc:
            self.error = str(exc)

    def _confirm_nova_card_import(self) -> None:
        if self.card_import_selection != 0:
            self.card_import_request = None
            self.state = "game_profile"
            return
        root, launch_path, plan, unique = self.card_import_request
        self.card_import_request = None
        self.state = "game_profile"
        try:
            result = import_graphics_card(root, launch_path, plan, unique=unique)
            self.status = ("Memory Card übernommen. Alte NOVA-Karte gesichert."
                           if result.get("backup") else "Memory Card übernommen. Original unverändert.")
            self.error = ""
        except LaunchError as exc:
            self.error = str(exc)

    def _draw_nova_card_import(self) -> None:
        _root, _launch_path, plan, _unique = self.card_import_request
        title = self.font_title.render(self._t("MEMORY CARD ÜBERNEHMEN"), True, BLUE_DARK)
        self.screen.blit(title, (80, 46))
        panel = self.pg.Rect(80, 123, 800, 545)
        self._panel(panel)
        lines = (
            (self._t("Bisherige Karte"), plan.source.name if plan.source else ""),
            (self._t("Belegte Blöcke (bisher)"), f"{plan.source_blocks} / 15"),
            (self._t("Belegte Blöcke (NOVA Graphics)"), f"{plan.target_blocks} / 15"),
        )
        self._draw_info_rows(panel, lines, row_step=56, start_offset=22)
        hint = "Vorhandene NOVA-Karte wird zuerst vollständig gesichert." if plan.target_sha else "Die bisherige Memory Card bleibt unverändert."
        for y, line in ((357, hint), (391, "Keine Schnellspeicherstände werden übertragen.")):
            text = self.font_small.render(self._ellipsize(self.font_small, self._t(line), 730), True, MUTED)
            self.screen.blit(text, (panel.left + 30, y))
        action = "NOVA-KARTE ERSETZEN" if plan.status == "conflict" else "ÜBERNEHMEN"
        self._draw_option_rows(panel, ((action, "Original behalten"), ("ABBRECHEN", "")),
                               self.card_import_selection, row_height=60, top_offset=325)

    def _adjust_game_metadata(self, direction: int) -> None:
        game = self.room_game
        if game is None or self.metadata_selection >= METADATA_COUNT - 1:
            return
        metadata = self.catalog.record(game).setdefault("metadata", {})
        fields: tuple[tuple[str, tuple[Any, ...]], ...] = (
            ("year", tuple(range(1994, 2007))),
            ("release_month", tuple(range(1, 13))),
            ("release_day", tuple(range(1, 32))),
            ("genre", ("Unbekannt", "Action", "Rennspiel", "RPG", "Adventure", "Kampfspiel", "Sport", "Strategie", "Puzzle")),
            ("region", ("UNBEKANNT", "PAL", "NTSC-U", "NTSC-J")),
            ("players", (1, 2, 3, 4)),
            ("developer", ("", "Sony", "Namco", "Konami", "Capcom", "Square", "EA", "Andere")),
        )
        field, choices = fields[self.metadata_selection]
        release_parts = str(metadata.get("release_date") or "").split("-")
        if field == "release_month":
            current = int(release_parts[1]) if len(release_parts) == 3 and release_parts[1].isdigit() else 1
        elif field == "release_day":
            current = int(release_parts[2]) if len(release_parts) == 3 and release_parts[2].isdigit() else 1
        else:
            current = metadata.get(field, choices[0])
        try:
            index = choices.index(current)
        except ValueError:
            index = 0
        value = choices[(index + direction) % len(choices)]
        if field in {"release_month", "release_day"}:
            year = int(metadata.get("year") or 1994)
            month = int(release_parts[1]) if len(release_parts) == 3 and release_parts[1].isdigit() else 1
            day = int(release_parts[2]) if len(release_parts) == 3 and release_parts[2].isdigit() else 1
            if field == "release_month":
                month = int(value)
            else:
                day = int(value)
            day = min(day, calendar.monthrange(year, month)[1])
            self.catalog.update_metadata(game, "release_date", f"{year:04d}-{month:02d}-{day:02d}")
        else:
            self.catalog.update_metadata(game, field, value)
            if field == "year" and len(release_parts) == 3:
                self.catalog.update_metadata(game, "release_date", f"{int(value):04d}-{release_parts[1]}-{release_parts[2]}")
        self.status = f"Metadaten gespeichert: {field} = {value or 'offen'}"
        self.today_then_text = self.catalog.today_then(self.library_games)

    def _game_cover(self, game: Game) -> Any | None:
        key = game_key(game)
        if key in self.cover_cache:
            return self.cover_cache[key]
        path = find_cover(game, self.catalog.path.parent / "covers")
        try:
            image = self.pg.image.load(str(path)).convert_alpha() if path else None
            if image is not None:
                image = self.pg.transform.smoothscale(image, (210, 270))
        except (OSError, self.pg.error):
            image = None
        self.cover_cache[key] = image
        return image

    def _open_manual_viewer(self) -> None:
        game = self.room_game
        if game is None:
            return
        path = find_manual(game)
        if path is None:
            self.error = "Für dieses Spiel wurde kein Handbuch gefunden."
            return
        try:
            self.manual_document = open_manual(path)
            self.manual_page = 0
            self._load_manual_surface()
            self.state = "manual"
        except RuntimeError as exc:
            self.error = str(exc)

    def _load_manual_surface(self) -> None:
        if self.manual_document is None:
            self.manual_surface = None
            return
        try:
            cache = self.catalog.path.parent / "manual-cache"
            page_path = render_manual_page(self.manual_document, self.manual_page, cache)
            source = self.pg.image.load(str(page_path)).convert_alpha()
            max_width, max_height = 820, 565
            scale = min(max_width / source.get_width(), max_height / source.get_height())
            size = (
                max(1, int(source.get_width() * scale)),
                max(1, int(source.get_height() * scale)),
            )
            self.manual_surface = self.pg.transform.smoothscale(source, size)
        except (RuntimeError, OSError, self.pg.error) as exc:
            self.manual_surface = None
            self.error = str(exc)

    def _change_manual_page(self, direction: int) -> None:
        if self.manual_document is None:
            return
        target = max(0, min(self.manual_document.pages - 1, self.manual_page + direction))
        if target == self.manual_page:
            return
        self.manual_page = target
        self._load_manual_surface()

    def _refresh_smart_async(self) -> None:
        if self.smart_busy:
            return
        self.smart_busy = True

        def worker() -> None:
            try:
                self.smart_reports = read_smart_reports(self.drives)
            finally:
                self.smart_busy = False

        if not self._start_background_task("smart", worker):
            self.smart_busy = False

    def _launch_controller_joystick(self, player: int, settings: dict[str, Any],
                                    profile: dict[str, Any]) -> Any | None:
        joystick = self.player_joysticks.get(player)
        try:
            port = int(settings.get(f"controller_port_p{player}", player))
        except (TypeError, ValueError):
            port = player
        if f"controller_port_p{player}" in profile or port != player:
            selected = launch_joypad_index(player, 0, port, per_game_override=True)
            return self.joysticks[selected] if 0 <= selected < len(self.joysticks) else None
        return joystick

    def _open_controller_test(self) -> None:
        self._clear_test_navigation()
        self.controller_test_message = "Taste, Stick oder Steuerkreuz bewegen"
        self.controller_test_device = ""
        self.controller_test_exit = None
        self.state = "controller_test"

    def _clear_test_navigation(self) -> None:
        for name in ("held_controller_buttons", "axis_directions", "axis_repeat_at",
                     "held_hats", "hat_repeat_at"):
            getattr(self, name, {}).clear()

    def _controller_test_event(self, event: Any, message: str,
                               layout: dict[str, Any] | None = None) -> None:
        instance = int(getattr(event, "instance_id", -1))
        joystick = next((pad for pad in self.joysticks if int(pad.get_instance_id()) == instance), None)
        player = next((p for p, pad in self.player_joysticks.items()
                       if int(pad.get_instance_id()) == instance), None)
        if joystick is None:
            self.controller_test_device = "Gerät nicht mehr verbunden"
        else:
            slot = f"P{player}" if player else self._t("Nicht zugeordnet")
            self.controller_test_device = f"{slot} · SDL #{self.joysticks.index(joystick)} · {joystick.get_name()}"
        if layout is not None:
            labels = [self._t(label) for key, label in PLAYSTATION_BUTTON_STEPS
                      if layout.get(key) == event.button]
            message += " · " + (", ".join(labels) if labels else self._t("Keine eigene Belegung"))
        self.controller_test_message = message

    def _controller_test_tick(self) -> None:
        if self.state != "controller_test" or self.controller_test_exit is None:
            return
        started = self.held_controller_buttons.get(self.controller_test_exit)
        if started is not None and time.monotonic() - started >= 1.2:
            self._back()

    def _open_controller_check(self, return_state: str) -> None:
        self.controller_check_return = return_state
        self.state = "controller_check"
        self._refresh_controller_check()

    def _refresh_controller_check(self) -> None:
        try:
            self._build_controller_check()
        except Exception:
            logging.getLogger(__name__).exception("Controller-Prüfung fehlgeschlagen")
            self.controller_check_title = self._t("Prüfung fehlgeschlagen")
            self.controller_check_backend = self._t("Emulator-Zuordnung ungeprüft")
            self.controller_check_connected = len(self.joysticks)
            self.controller_check_rows = ()
            self.controller_check_summary = self._t("Bitte erneut prüfen oder Controller neu verbinden.")

    def _build_controller_check(self) -> None:
        game = self.room_game if self.controller_check_return == "game_profile" else None
        self.controller_check_title = game.title if game else self._t("Standardbelegung")
        profile = {}
        settings = copy.deepcopy(self.config.get("emulator", {}))
        self.controller_check_summary = self._t("Spielprofile können diese Zuordnung überschreiben.")
        if game:
            record = self.catalog.record(game)
            profile = record.get("profile", {})
            profile = profile if isinstance(profile, dict) else {}
            settings = self.catalog.effective_settings(game, settings)
            settings = PerformanceManager(self.config.get("performance", {})).emulator_settings(settings)
            settings = prepare_ps1_launch_settings(settings, game.path, record.get("metadata", {}))
            self.controller_check_summary = f"{self._t('Spieler laut Profil')}: {settings['players']} · Multitap: {self._t(str(settings.get('multitap') or 'auto'))}"
            if settings["players"] > 2 and settings.get("multitap") == "disabled":
                self.controller_check_summary += " · " + self._t("Multitap fehlt")
        backend = ""
        try:
            backend = detect_emulator(settings).name
        except LaunchError:
            pass
        self.controller_check_backend = backend or self._t("Emulator nicht erkannt")
        use_udev = backend == "retroarch" and str(settings.get("joypad_driver") or "udev") == "udev"
        pads = ()
        driver_error = False
        if use_udev:
            try:
                pads = enumerate_udev_pads()
            except (ControllerDeviceError, OSError):
                driver_error = True
        used_instances: set[int] = set()
        used_indices: set[int] = set()
        rows = []
        for player, key in self._controller_layout_keys():
            layout = settings.get(key)
            if not isinstance(layout, dict) or not layout.get("enabled"):
                rows.append((player, "", "Kein eigenes Layout", False))
                continue
            joystick = self._launch_controller_joystick(player, settings, profile)
            if joystick is None or joystick not in self.joysticks:
                rows.append((player, str(layout.get("device_name") or ""), "Nicht verbunden / nicht zugeordnet", False))
                continue
            instance = int(joystick.get_instance_id())
            index = self.joysticks.index(joystick)
            label = f"{joystick.get_name()} · SDL #{index}"
            if instance in used_instances:
                rows.append((player, label, "Doppelte Gerätezuordnung", False))
                continue
            used_instances.add(instance)
            if not backend or backend == "custom":
                rows.append((player, label, "Emulator-Zuordnung ungeprüft", False))
                continue
            if driver_error:
                rows.append((player, label, "udev-Erkennung fehlgeschlagen", False))
                continue
            try:
                emulator_index = resolve_udev_index(joystick, pads) if use_udev else index
            except (ControllerDeviceError, OSError):
                rows.append((player, label, "Emulator-Zuordnung nicht eindeutig", False))
                continue
            if emulator_index in used_indices:
                rows.append((player, label, "Doppelte Emulator-Zuordnung", False))
                continue
            used_indices.add(emulator_index)
            rows.append((player, label, f"{self._t('Zuordnung erkannt')} · {'udev' if use_udev else 'SDL'} #{emulator_index}", True))
        self.controller_check_rows = tuple(rows)
        self.controller_check_connected = len(self.joysticks)

    def _apply_launch_controller_assignments(
        self, library_game: Game, game_settings: dict[str, Any], *, emulator_name: str | None = None
    ) -> None:
        self._sync_controller_assignments()
        # The default logical port (1 for player 1) is not a physical joystick
        # index. Keep the GUID-matched live device, even if other USB gamepads
        # were enumerated before it. Preserve per-game button mappings.
        profile = self.catalog.record(library_game).get("profile", {})
        profile = profile if isinstance(profile, dict) else {}
        use_udev = (emulator_name == "retroarch"
                    and str(game_settings.get("joypad_driver") or "udev") == "udev")
        pads = enumerate_udev_pads() if use_udev else ()
        active_players: list[int] = []
        used_instances: set[int] = set()
        configured = any(isinstance(game_settings.get(key), dict)
                         and game_settings[key].get("enabled")
                         for _, key in self._controller_layout_keys())
        for player, key in self._controller_layout_keys():
            layout = game_settings.get(key)
            if not isinstance(layout, dict):
                continue
            layout = dict(layout)
            if not layout.get("enabled"):
                game_settings[key] = layout
                continue
            joystick = self._launch_controller_joystick(player, game_settings, profile)
            if joystick is None or joystick not in self.joysticks:
                if player == 1:
                    raise ControllerDeviceError("Spieler 1: Zugeordneter Controller ist nicht verbunden.")
                layout["enabled"] = False
            elif int(joystick.get_instance_id()) in used_instances:
                # Runtime only: preserve the stored mapping for later use.
                layout["enabled"] = False
                logging.warning("Controller P%s deaktiviert: Gerät bereits einem Spieler zugeordnet", player)
            else:
                used_instances.add(int(joystick.get_instance_id()))
                active_players.append(player)
                sdl_index = self.joysticks.index(joystick)
                if player == 1:
                    game_settings["_launch_p1_sdl_index"] = sdl_index
                layout["player_index"] = resolve_udev_index(joystick, pads) if use_udev else sdl_index
                logging.info("Controller P%s: %s, SDL #%s -> Emulator #%s",
                             player, joystick.get_name(), sdl_index, layout["player_index"])
            game_settings[key] = layout
        if configured:
            game_settings["_controller_active_players"] = active_players

    def _launch_selected_game(self, game: Game, use_multidisc_playlist: bool = True, *, resume_choice: str | None = None) -> None:
        try:
            self._run_selected_game(game, use_multidisc_playlist, resume_choice=resume_choice)
        except Exception as exc:
            logging.getLogger(__name__).exception("Spielvorbereitung fehlgeschlagen")
            self.error = f"Spielstart abgebrochen: {exc}"

    def _run_selected_game(self, game: Game, use_multidisc_playlist: bool = True, *, resume_choice: str | None = None) -> None:
        library_game = self.room_game or game
        game_settings = self.catalog.effective_settings(library_game, self.config["emulator"])
        game_settings.setdefault("quick_save_enabled", True)
        performance_manager = PerformanceManager(self.config.get("performance", {}))
        game_settings = performance_manager.emulator_settings(game_settings)
        game_settings = prepare_ps1_launch_settings(
            game_settings,
            game.path,
            self.catalog.record(library_game).get("metadata", {}),
        )
        try:
            game_settings = graphics.launch_settings(game_settings)
            selected_emulator = detect_emulator(game_settings)
            bios_warning = prepare_bios_check(game_settings, selected_emulator.name)
        except LaunchError as exc:
            self.error = str(exc)
            try:
                failed = self.catalog.start_session(library_game)
                record = self.catalog.finish_session(library_game, failed, 126, {})
                if record.get("safe_mode"):
                    self.error += " Nova Safe Mode wurde aktiviert; bitte erneut starten."
            except Exception:
                logging.getLogger(__name__).exception("Fehlstart-Statistik nicht gespeichert")
            return
        if bios_warning:
            self.status = f"BIOS-WARNUNG: {bios_warning}"
            self._draw()
            self._present()
            self.pg.display.flip()
            self.pg.time.wait(1400)
        try:
            self._apply_launch_controller_assignments(
                library_game, game_settings, emulator_name=selected_emulator.name
            )
        except ControllerDeviceError as exc:
            self.error = str(exc)
            return
        try:
            playlist_dir = self.catalog.path.parent / "playlists"
            launch_path = ensure_runtime_playlist(library_game, self.games, playlist_dir)
            collision_warning = playlist_legacy_warning(library_game, self.games, playlist_dir, launch_path)
            if collision_warning:
                # An old shared save has no reliable owner. Make the problem
                # visible and require the ambiguity to be resolved, not a guess.
                raise PS1MediaError(collision_warning)
            if not use_multidisc_playlist and launch_path.suffix.casefold() == ".m3u":
                if (selected_emulator.name != "retroarch" or selected_emulator.custom_template
                        or not selected_emulator.core_path
                        or "pcsx_rearmed" not in selected_emulator.core_path.name):
                    raise PS1MediaError(
                        "Direkte Disc-Auswahl ist nur mit RetroArch / PCSX-ReARMed verfügbar. "
                        "Mit diesem Emulator bitte die Playlist starten und im Spiel die Disc wechseln."
                    )
                game_settings["_initial_disc_path"] = str(game.path.resolve())
            validate_ps1_media(launch_path)
            if graphics.enabled(game_settings):
                game_settings["_nova_graphics_import_unique"] = graphics_cards.unambiguous_game(
                    launch_path, (item.path for item in self.games))
        except (OSError, PS1MediaError) as exc:
            self.error = str(exc)
            return
        if quickstates_supported(selected_emulator, game_settings):
            try:
                choices = available_states(selected_emulator, game_settings, launch_path, novapsx_data_root(game_settings))
            except (OSError, QuickStateError) as exc:
                self.error = str(exc)
                return
            if resume_choice is None and use_multidisc_playlist and choices:
                self.resume_options = tuple(choices) + ("normal", "cancel")
                self.resume_selection = 0
                self.resume_request = (game, use_multidisc_playlist, self.state)
                self.state = "resume_game"
                return
            game_settings["_quick_resume"] = resume_choice or "normal"
        quiesce_timeout = max(
            1.0,
            min(
                30.0,
                float(
                    self.config.get("performance", {}).get(
                        "background_quiesce_seconds", 12.0
                    )
                ),
            ),
        )
        launch_settings_snapshot = session_settings(selected_emulator, game_settings)
        quiesce = self.background_work.pause(quiesce_timeout)
        if not quiesce.ready:
            self.background_work.resume()
            self.error = (
                "Spielstart abgebrochen: Hintergrundarbeit ist noch aktiv ("
                + ", ".join(quiesce.remaining_tasks)
                + "). Bitte erneut starten."
            )
            return
        # Everything after draining background work belongs to one guarded
        # session. Storage failures must not strand SDL or leave the gate closed.
        return_state = "gameroom" if self.room_game is not None else "games"
        session = None
        released = False
        code = 125
        telemetry: dict[str, object] = {
            "background_tasks_drained": True,
            "background_wait_ms": quiesce.waited_ms,
            "hardware_test_mode": bool(game_settings.get("hardware_test_mode", False)),
            "launch_settings": launch_settings_snapshot,
        }
        try:
            session = self.catalog.start_session(library_game)
            self.recent_games = self.catalog.recent(self.library_games or self.games)
            log_path = None
            if (self.config.get("library", {}).get("diagnostic_logs", False)
                    or game_settings.get("hardware_test_mode", False)
                    or graphics.enabled(game_settings)):
                log_dir = self.catalog.path.parent / "logs"
                log_dir.mkdir(parents=True, exist_ok=True)
                log_path = log_dir / f"{game_key(library_game)}-latest.log"
            telemetry_path = self.catalog.path.parent / "performance" / f"{game_key(library_game)}-latest.jsonl"
            self.state = "launching"
            self.status = f"{game.title} wird gestartet …"
            self._draw()
            self._present()
            self.pg.display.flip()
            self.pg.time.wait(180)
            self.menu_music.stop()
            intro_identity = controller_identity(self.joysticks, game_settings)
            released = True
            for joystick in self.joysticks:
                joystick.quit()
            self.joysticks.clear()
            self.pg.joystick.quit()
            self.axis_directions.clear()
            self.axis_repeat_at.clear()
            self.held_hats.clear()
            self.hat_repeat_at.clear()
            self.pg.display.quit()
            intro_started = time.monotonic()
            telemetry.update(play_game_intro(self.config.get("game_intro", {}), game_settings, self.pg, intro_identity))
            telemetry["game_intro_seconds"] = round(time.monotonic() - intro_started, 3)
            performance_started = time.monotonic()
            performance_manager.start(telemetry)
            telemetry["performance_setup_seconds"] = round(time.monotonic() - performance_started, 3)
            if game_settings.get("output_width") and game_settings.get("output_height"):
                telemetry["output_mode"] = (
                    f"{int(game_settings['output_width'])}x{int(game_settings['output_height'])}@"
                    f"{float(game_settings.get('output_refresh_hz', 60.0)):g}"
                )
            code = launch_game(selected_emulator, game_settings, launch_path,
                               log_path=log_path, telemetry=telemetry,
                               telemetry_path=telemetry_path)
            if log_path:
                telemetry.update(parse_performance_log(log_path))
                if graphics.enabled(game_settings):
                    telemetry.update(graphics.log_diagnostics(log_path))
            self.status = f"Zurück von {game.title}"
            card_import = telemetry.get("nova_graphics_card_import") or {}
            if card_import.get("status") == "imported":
                self.status = "Memory Card übernommen. Original unverändert."
            elif card_import.get("status") == "conflict":
                self.error = "NOVA-Memory Card enthält eigene Spielstände. Bei Bedarf im Spielprofil 'Memory Card übernehmen' wählen."
            elif card_import.get("status") in {"ambiguous", "invalid", "blocked"}:
                self.error = "Memory Card nicht automatisch übernommen: " + str(card_import.get("detail", ""))
            if code:
                self.error = f"Emulator wurde mit Fehlercode {code} beendet."
            if telemetry.get("quick_state_warning"):
                self.error = (self.error + " " + self._t("SCHNELLSPEICHER-WARNUNG") + ": " + str(telemetry["quick_state_warning"])).strip()
        except LaunchError as exc:
            code = 127
            self.error = str(exc)
        except Exception as exc:
            logging.getLogger(__name__).exception("Fehler in der PS1-Sitzung")
            self.error = f"PS1-Sitzung wurde beendet: {exc}"
        finally:
            return_started = time.monotonic()
            try:
                performance_manager.stop(telemetry)
            except Exception:
                logging.getLogger(__name__).exception("Performance-Cleanup fehlgeschlagen")
            returned_to_menu = not released
            if released:
                try:
                    self.pg.display.init()
                    self.pg.joystick.init()
                    self.display = self._open_display()
                    self.pg.display.set_caption("NovaPSX")
                    self.pg.mouse.set_visible(bool(self.config["display"].get("show_mouse", False)))
                    self._open_joysticks()
                    returned_to_menu = True
                except Exception as exc:
                    logging.getLogger(__name__).exception("Menü-Rückkehr fehlgeschlagen")
                    self.error = f"Menü konnte nicht vollständig wiederhergestellt werden: {exc}"
            self.state = return_state
            self.background_work.resume()
            telemetry["returned_to_menu"] = returned_to_menu
            telemetry["menu_restore_seconds"] = round(time.monotonic() - return_started, 3)
            try:
                telemetry["temperature_after_c"] = read_system_health().temperature_c
            except Exception:
                logging.getLogger(__name__).exception("Temperatur nicht verfügbar")
            if session is not None:
                try:
                    record = self.catalog.finish_session(library_game, session, code, telemetry)
                    self.recent_games = self.catalog.recent(self.library_games or self.games)
                    if code and record.get("safe_mode"):
                        self.error += " Nova Safe Mode wurde aktiviert."
                except Exception as exc:
                    logging.getLogger(__name__).exception("Statistik konnte nicht gespeichert werden")
                    self.error = (self.error + f" Statistik nicht gespeichert: {exc}").strip()
            if returned_to_menu:
                try:
                    self.refresh_async(clear_error=False, force_library_scan=False)
                except Exception:
                    logging.getLogger(__name__).exception("Menü-Aktualisierung fehlgeschlagen")
                try:
                    self.menu_music.start()
                except Exception:
                    logging.getLogger(__name__).exception("Menü-Musik nicht verfügbar")

    def _confirm_resume_game(self):
        choice = self.resume_options[self.resume_selection]
        game, use_playlist, return_state = self.resume_request
        self.resume_request = None
        self.state = return_state
        if choice != "cancel":
            self._launch_selected_game(game, use_playlist, resume_choice=choice)

    def _draw_resume_game(self):
        self.screen.blit(self.font_title.render(self._t("SPIEL FORTSETZEN"), True, BLUE_DARK), (80, 55))
        panel = self.pg.Rect(80, 135, 800, 500)
        self._panel(panel)
        labels = {"auto": "LETZTE SITZUNG FORTSETZEN", "quick": "SCHNELLSPEICHERSTAND LADEN",
                  "previous": "VORHERIGE SITZUNG LADEN", "normal": "NORMAL STARTEN", "cancel": "ZURÜCK"}
        rows = tuple((labels[key], "") for key in self.resume_options)
        self._draw_option_rows(panel, rows, self.resume_selection, row_height=60)
        hint = self._t("SELECT+QUADRAT: speichern · SELECT+KREIS: laden")
        self.screen.blit(self.font_small.render(hint, True, MUTED), (105, 590))

    def _back(self) -> bool:
        if self.state in GRAPHICS_MANAGER_STATES:
            return self._graphics_manager_back()
        if self.state in MAINTENANCE_STATES:
            return self._maintenance_back()
        if self.state in {"updates", "update_confirm", "update_rollback", "update_notes"}:
            if not self.update_busy:
                self.state = "updates" if self.state != "updates" else "hub"
            return True
        if self.state == "resume_game":
            self.state = self.resume_request[2]
            self.resume_request = None
            return True
        if self.state in INFO_STATES:
            self.state = ("settings" if self.state == "metadata_status" else
                          "game_details" if self.state == "game_description" else "gameroom")
            return True
        if self.state in SYSTEM_STATES:
            return self._system_back()
        if self.state == "setup":
            if self.setup_page == 0 and not needs_setup(self.config):
                self.setup_active = False
                self.state = "home"
                return True
            self.setup_page = max(0, self.setup_page - 1)
            self.setup_selection = 1
            return True
        if getattr(self, "setup_active", False) and self.state in {"controller", "bios", "audio", "settings", "hub"}:
            self.state = "setup"
            self.error = ""
            return True
        if self.state == "memory_status":
            self.state = "memory_actions"
            self.error = ""
            return True
        if self.state == "memory_files":
            self.state = "memory"
            self.error = ""
            return True
        if self.state == "memory":
            if not getattr(self, "memory_overview", True):
                self.memory_overview = True
                self.memory_focus = "grid"
                self.memory_block = 0
                self.memory_slot = 0
                self.error = ""
                return True
            self.state = self.memory_return_state
            self.error = ""
            return True
        if self.state == "manual":
            self.state = "game_media"
            self.manual_surface = None
            self.error = ""
            return True
        if self.state == "nova_card_import":
            self.card_import_request = None
            self.state = "game_profile"
            self.error = ""
            return True
        if self.state in {"game_profile", "game_metadata", "game_discs", "game_media"}:
            self.state = "gameroom"
            self.error = ""
            return True
        if self.state == "gameroom":
            self.room_game = None
            self.room_discs = []
            self.state = self.room_return_state
            self.error = ""
            return True
        if self.state == "recent":
            self.state = "home"
            self.error = ""
            return True
        if self.state in {"stats", "health", "bios", "library_info", "achievements"}:
            self.state = "hub"
            self.error = ""
            return True
        if self.state == "hub":
            self.state = "settings"
            self.error = ""
            return True
        if self.state == "memory_confirm":
            self.state = "memory_backups" if self.memory_pending in {"restore", "restore_legacy"} else "memory_actions"
            self.memory_pending = ""
            self.error = ""
            return True
        if self.state == "memory_backups":
            self.state = "memory_actions"
            self.error = ""
            return True
        if self.state == "memory_actions":
            self.state = "memory"
            self.memory_overview = True
            self.error = ""
            return True
        if self.state == "controller_wizard":
            self.state = "controller"
            self.error = ""
            return True
        if self.state == "controller_test":
            self.controller_test_exit = None
            self._clear_test_navigation()
            self.state = "controller"
            self.error = ""
            return True
        if self.state == "controller_check":
            self.state = self.controller_check_return
            self.error = ""
            return True
        if self.state == "controller_devices":
            self.state = "controller"
            self.error = ""
            return True
        if self.state == "bluetooth":
            if self.bluetooth_busy:
                self.status = "Bluetooth-Suche läuft noch …"
                return True
            self.state = getattr(self, "bluetooth_return_state", "controller")
            self.error = ""
            return True
        if self.state == "controller":
            self.state = "settings"
            self.error = ""
            return True
        if self.state in {"audio", "menu_graphics", "game_graphics", "power"}:
            self.state = "settings"
            self.error = ""
            return True
        if self.state == "power_confirm":
            self.power_pending = ""
            self.state = "power"
            self.error = ""
            return True
        if self.state == "settings":
            self.state = self.settings_return_state
            self.error = ""
            return True
        if self.state == "home":
            return True
        self.state = "home"
        return True

    def save_screenshot(self, target: Path) -> None:
        self._draw()
        target.parent.mkdir(parents=True, exist_ok=True)
        self.pg.image.save(self.screen, str(target))
        self.menu_music.stop()
        self.pg.quit()

    def _present(self) -> None:
        display_width, display_height = self.display.get_size()
        scale = min(display_width / LOGICAL_SIZE[0], display_height / LOGICAL_SIZE[1])
        target_size = (
            max(1, int(LOGICAL_SIZE[0] * scale)),
            max(1, int(LOGICAL_SIZE[1] * scale)),
        )
        menu_filter = str(self.config.get("display", {}).get("menu_filter", "smooth"))
        scaler = self.pg.transform.scale if menu_filter == "sharp" else self.pg.transform.smoothscale
        target = self.screen if target_size == LOGICAL_SIZE else scaler(self.screen, target_size)
        self.display.fill((11, 12, 15))
        self.display.blit(
            target,
            ((display_width - target_size[0]) // 2, (display_height - target_size[1]) // 2),
        )

    def _draw(self) -> None:
        width, height = self.screen.get_size()
        self.screen.blit(self.background, (0, 0))
        if self.state in GRAPHICS_MANAGER_STATES:
            self._draw_graphics_manager()
        elif self.state in MAINTENANCE_STATES:
            self._draw_maintenance()
        elif self.state in {"updates", "update_confirm", "update_rollback", "update_notes"}:
            self._draw_updates()
        elif self.state == "resume_game":
            self._draw_resume_game()
        elif self.state in INFO_STATES:
            self._draw_info_screen()
        elif self.state in SYSTEM_STATES:
            self._draw_system_setup()
        elif self.state == "setup":
            self._draw_setup()
        elif self.state == "home":
            self._draw_home(width, height)
        elif self.state == "games":
            self._draw_games(width, height)
        elif self.state == "recent":
            self._draw_recent(width, height)
        elif self.state == "gameroom":
            self._draw_game_room(width, height)
        elif self.state == "nova_card_import":
            self._draw_nova_card_import()
        elif self.state == "game_profile":
            self._draw_game_profile(width, height)
        elif self.state == "game_metadata":
            self._draw_game_metadata(width, height)
        elif self.state == "game_media":
            self._draw_game_media(width, height)
        elif self.state == "manual":
            self._draw_manual(width, height)
        elif self.state == "game_discs":
            self._draw_game_discs(width, height)
        elif self.state == "launching":
            self._draw_launching(width, height)
        elif self.state == "memory_status":
            heading = self.font_title.render(self._t("SICHERUNGEN"), True, BLUE_DARK)
            self.screen.blit(heading, (80, 52))
            panel = self.pg.Rect(80, 145, 800, 470)
            self._panel(panel)
            rows = tuple((key, self._ellipsize(self.font_small, self._t(value), 520)) for key, value in self.backup_status_rows)
            self._draw_info_rows(panel, rows, row_step=64, start_offset=30)
            hint = self.font_small.render(self._t("Prüfung beim Öffnen · Kreis: zurück"), True, MUTED)
            self.screen.blit(hint, (panel.left + 30, panel.bottom - 40))
        elif self.state.startswith("memory"):
            self._draw_memory(width, height)
        elif self.state == "settings":
            self._draw_settings(width, height)
        elif self.state in {"hub", "stats", "health", "bios", "library_info", "achievements"}:
            self._draw_hub(width, height)
        elif self.state == "controller":
            self._draw_controller(width, height)
        elif self.state == "controller_devices":
            self._draw_controller_devices(width, height)
        elif self.state == "controller_wizard":
            self._draw_controller_wizard(width, height)
        elif self.state == "controller_test":
            self._draw_controller_test(width, height)
        elif self.state == "controller_check":
            self._draw_controller_check()
        elif self.state == "bluetooth":
            self._draw_bluetooth(width, height)
        elif self.state == "audio":
            self._draw_audio(width, height)
        elif self.state == "menu_graphics":
            self._draw_menu_graphics(width, height)
        elif self.state == "game_graphics":
            self._draw_game_graphics(width, height)
        elif self.state in {"power", "power_confirm"}:
            self._draw_power(width, height)
        if self.state not in {"home", "launching", "manual"}:
            self._draw_brand_mark(width - 48, 48)
        self._draw_scanlines(width, height)
        self._draw_footer(width, height)

    def _draw_scanlines(self, width: int, height: int) -> None:
        strength = max(0, min(60, int(self.config.get("display", {}).get("scanlines", 0))))
        if not strength:
            return
        overlay = self._scanline_cache.get(strength)
        if overlay is None:
            overlay = self.pg.Surface((width, height), self.pg.SRCALPHA)
            for y in range(1, height, 3):
                self.pg.draw.line(overlay, (0, 0, 0, strength), (0, y), (width, y))
            self._scanline_cache[strength] = overlay
        self.screen.blit(overlay, (0, 0))

    def _draw_brand_mark(self, x: int, y: int) -> None:
        """Small Nova mark for submenus without shrinking the full logo."""
        glow = self.pg.Surface((72, 72), self.pg.SRCALPHA)
        center = (36, 36)
        self.pg.draw.circle(glow, (36, 149, 255, 42), center, 27)
        self.pg.draw.circle(glow, (*BLUE_DARK, 210), center, 22, 2)
        self.pg.draw.line(glow, (*WHITE, 245), (36, 8), (36, 64), 3)
        self.pg.draw.line(glow, (*BLUE_DARK, 245), (8, 36), (64, 36), 3)
        self.pg.draw.line(glow, (*VIOLET, 230), (19, 19), (53, 53), 2)
        self.pg.draw.line(glow, (*VIOLET, 230), (53, 19), (19, 53), 2)
        self.screen.blit(glow, (x - 36, y - 36))

    def _draw_home(self, width: int, height: int) -> None:
        animations = bool(self.config.get("display", {}).get("animations", True))
        animation = math.sin(time.monotonic() * 2.2) * 3 if animations else 0

        if self.home_logo is not None:
            logo_rect = self.home_logo.get_rect(center=(width // 2, 154))
            self.screen.blit(self.home_logo, logo_rect)

        centers = [(180, 405), (480, 405), (780, 405)]
        labels = ("MEMORY CARD", "SPIELE", "ZULETZT GESPIELT")
        recent_detail = self._recent_home_detail(self.recent_games)
        details = ("Spielstände & Backups", "Deine PS1-Bibliothek", recent_detail)
        for index, center in enumerate(centers):
            selected = self.selection == index
            y = center[1] + int(animation if selected else 0)
            card = self.pg.Rect(0, 0, 246, 168)
            card.center = (center[0], y)
            self._draw_home_card(card, index, selected)
            if selected:
                self._draw_pointer(card.centerx, card.bottom + 13)
            label = self.font_small.render(self._t(labels[index]), True, WHITE if selected else TEXT)
            detail_text = self._ellipsize(self.font_tiny, self._t(details[index]), card.width - 10)
            detail = self.font_tiny.render(self._t(detail_text), True, BLUE_DARK if selected else MUTED)
            self.screen.blit(label, label.get_rect(center=(card.centerx, card.bottom + 48)))
            self.screen.blit(detail, detail.get_rect(center=(card.centerx, card.bottom + 70)))
        history = self.font_small.render(self._t(self.today_then_text), True, MUTED)
        self.screen.blit(history, history.get_rect(center=(width // 2, 608)))

    @staticmethod
    def _recent_home_detail(recent_games: list[Game]) -> str:
        return recent_games[0].title if recent_games else "Noch kein Spiel gestartet"

    def _draw_home_card(self, rect: Any, kind: int, selected: bool) -> None:
        shadow = rect.inflate(12, 12).move(0, 7)
        glow = self.pg.Surface(shadow.size, self.pg.SRCALPHA)
        glow.fill((20, 126, 255, 28 if selected else 8))
        self.screen.blit(glow, shadow.topleft)
        self.pg.draw.rect(self.screen, PANEL_SELECTED if selected else PANEL_ALT, rect, border_radius=18)
        self.pg.draw.rect(self.screen, BLUE_DARK if selected else GRID, rect, 3 if selected else 1, border_radius=18)
        center = rect.center
        if kind == 0:
            card = self.pg.Rect(center[0] - 38, center[1] - 50, 76, 98)
            self.pg.draw.rect(self.screen, TEXT, card, 4, border_radius=8)
            self.pg.draw.line(self.screen, BLUE_DARK, (card.left + 14, card.top + 18), (card.right - 14, card.top + 18), 4)
            self.pg.draw.rect(self.screen, VIOLET, (card.left + 18, card.top + 40, 40, 28), 3, border_radius=3)
        elif kind == 1:
            self.pg.draw.circle(self.screen, TEXT, center, 51, 4)
            self.pg.draw.circle(self.screen, BLUE_DARK, center, 18, 4)
            self.pg.draw.circle(self.screen, VIOLET, center, 5)
            self.pg.draw.arc(self.screen, VIOLET, (center[0] - 34, center[1] - 34, 68, 68), 0.1, 1.55, 4)
        else:
            self.pg.draw.circle(self.screen, TEXT, center, 49, 4)
            self.pg.draw.line(self.screen, BLUE_DARK, center, (center[0], center[1] - 29), 5)
            self.pg.draw.line(self.screen, VIOLET, center, (center[0] + 25, center[1] + 13), 5)
            self.pg.draw.circle(self.screen, WHITE, center, 6)

    def _draw_pointer(self, x: int, y: int) -> None:
        points = [(x - 15, y), (x + 15, y), (x, y + 16)]
        self.pg.draw.polygon(self.screen, (28, 82, 164), [(px + 3, py + 4) for px, py in points])
        self.pg.draw.polygon(self.screen, VIOLET, points)
        self.pg.draw.line(self.screen, BLUE_DARK, points[0], points[1], 2)

    def _draw_card_icon(self, rect: Any, selected: bool) -> None:
        self.pg.draw.rect(self.screen, (220, 213, 246), rect)
        lower = self.pg.Rect(rect.left, rect.centery + 5, rect.width, rect.height // 2 - 5)
        self.pg.draw.rect(self.screen, (143, 35, 85), lower)
        # Curved console-like top section and two horizontal slots.
        dome = self.pg.Rect(rect.left + 13, rect.top - 50, rect.width - 26, 108)
        self.pg.draw.arc(self.screen, (57, 37, 103), dome, math.pi * 0.05, math.pi * 0.95, 4)
        for offset in (0, 58):
            slot = self.pg.Rect(rect.left + 50 + offset, rect.top + 55, 45, 9)
            self.pg.draw.rect(self.screen, (33, 28, 55), slot, border_radius=3)
            self.pg.draw.line(self.screen, (246, 237, 255), slot.topleft, slot.topright, 2)
        # Two memory cards/ports are the visual cue from the reference menu.
        for offset in (0, 58):
            card = self.pg.Rect(rect.left + 47 + offset, rect.top + 86, 48, 52)
            self.pg.draw.rect(self.screen, WHITE, card, border_radius=3)
            self.pg.draw.rect(self.screen, (63, 40, 92), card, 3, border_radius=3)
            window = self.pg.Rect(card.left + 9, card.top + 15, 30, 22)
            self.pg.draw.rect(self.screen, (10, 10, 18), window)
        border = VIOLET if selected else (83, 66, 112)
        self.pg.draw.rect(self.screen, border, rect, 3)

    def _draw_music_icon(self, rect: Any, selected: bool) -> None:
        self.pg.draw.rect(self.screen, (231, 227, 244), rect)
        keyboard_width = 88
        white_key_width = 22
        for index in range(4):
            key = self.pg.Rect(rect.left + index * white_key_width, rect.top, white_key_width, rect.height)
            self.pg.draw.rect(self.screen, (239, 237, 245), key)
            self.pg.draw.rect(self.screen, (74, 57, 95), key, 2)
        for index in (1, 2, 4):
            black = self.pg.Rect(rect.left + index * 18, rect.top, 15, 57)
            self.pg.draw.rect(self.screen, (18, 16, 27), black)
        field = self.pg.Rect(rect.left + keyboard_width, rect.top, rect.width - keyboard_width, rect.height)
        self.pg.draw.rect(self.screen, (152, 31, 82), field)
        self.pg.draw.rect(self.screen, (104, 44, 117), (field.right - 28, field.top, 28, field.height))
        # Original-style colourful music notes, drawn from primitives rather
        # than copied artwork.
        notes = [
            (field.left + 35, field.top + 34, (235, 46, 66), -1),
            (field.left + 80, field.top + 91, (239, 172, 28), 1),
            (field.left + 117, field.top + 38, (28, 177, 169), 1),
            (field.left + 111, field.top + 125, (42, 187, 111), -1),
        ]
        for x, y, color, direction in notes:
            self.pg.draw.ellipse(self.screen, color, (x - 10, y + 25, 23, 14))
            self.pg.draw.line(self.screen, color, (x + 10, y + 30), (x + 10, y - 4), 6)
            self.pg.draw.arc(
                self.screen,
                color,
                (x + (6 if direction > 0 else -17), y - 10, 25, 25),
                0 if direction > 0 else math.pi,
                math.pi if direction > 0 else math.pi * 2,
                5,
            )
        border = VIOLET if selected else (83, 66, 112)
        self.pg.draw.rect(self.screen, border, rect, 3)

    def _draw_recent_icon(self, rect: Any, selected: bool) -> None:
        self.pg.draw.rect(self.screen, (226, 222, 241), rect)
        self.pg.draw.rect(self.screen, (95, 46, 150), (rect.left, rect.centery, rect.width, rect.height // 2))
        center = (rect.centerx, rect.centery - 4)
        self.pg.draw.circle(self.screen, WHITE, center, 48)
        self.pg.draw.circle(self.screen, BLUE_DARK, center, 48, 4)
        self.pg.draw.line(self.screen, BLUE_DARK, center, (center[0], center[1] - 28), 6)
        self.pg.draw.line(self.screen, BLUE_DARK, center, (center[0] + 24, center[1] + 10), 6)
        self.pg.draw.circle(self.screen, VIOLET, center, 7)
        border = VIOLET if selected else (83, 66, 112)
        self.pg.draw.rect(self.screen, border, rect, 3)

    def _panel(self, rect: Any, opaque: bool = False) -> None:
        key = (rect.width, rect.height, opaque)
        surface = self._panel_cache.get(key)
        if surface is None:
            surface = self.pg.Surface((rect.width + 10, rect.height + 10), self.pg.SRCALPHA)
            surface.fill((0, 0, 0, 92))
            panel = self.pg.Surface(rect.size, self.pg.SRCALPHA)
            panel.fill((*PANEL, 255 if opaque else 238))
            surface.blit(panel, (5, 0))
            self.pg.draw.rect(
                surface,
                GRID,
                self.pg.Rect(5, 0, rect.width, rect.height),
                2,
                border_radius=12,
            )
            self._panel_cache[key] = surface
        self.screen.blit(surface, (rect.left - 5, rect.top))

    @staticmethod
    def _ellipsize(font: Any, text: str, max_width: int) -> str:
        if font.size(text)[0] <= max_width:
            return DisplayText(text)
        suffix = "…"
        if max_width <= 0 or font.size(suffix)[0] > max_width:
            return DisplayText("")
        low, high = 0, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            if font.size(text[:middle].rstrip() + suffix)[0] <= max_width:
                low = middle
            else:
                high = middle - 1
        return DisplayText(text[:low].rstrip() + suffix)

    def _wrapped_lines(self, font: Any, text: str, max_width: int) -> list[str]:
        words = text.split()
        lines: list[str] = []
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if current and font.size(candidate)[0] > max_width:
                lines.append(current)
                current = word
            else:
                current = candidate
        if current:
            lines.append(current)
        return lines

    def _draw_games(self, width: int, height: int) -> None:
        heading = self.font_title.render(self._t("SPIELE"), True, BLUE_DARK)
        self.screen.blit(heading, (48, 42))
        emulator_text = self.emulator.description if self.emulator else "EMULATOR FEHLT"
        emulator_color = GREEN if self.emulator else RED
        emulator = self.font_small.render(self._t(emulator_text), True, emulator_color)
        self.screen.blit(emulator, (width - emulator.get_width() - 55, 65))
        count_text = f"{len(self.library_games)} SPIELE"
        if len(self.games) != len(self.library_games):
            count_text += f" · {len(self.games)} DATEIEN"
        summary = self.font_tiny.render(self._t(count_text + (" · NACH JAHR" if self.config.get("library", {}).get("sort", "year") == "year" else " · ALPHABETISCH") + " · SELECT: SORTIERUNG"), True, MUTED)
        self.screen.blit(summary, (50, 105))
        panel = self.pg.Rect(38, 130, 884, 520)
        self._panel(panel)
        if not self.library_games:
            message = "Suche läuft …" if self.busy else "Keine PS1-Spiele gefunden"
            rendered = self.font_large.render(self._t(message), True, MUTED)
            self.screen.blit(rendered, rendered.get_rect(center=panel.center))
            return

        list_rect = self.pg.Rect(panel.left + 16, panel.top + 16, 572, panel.height - 32)
        preview_rect = self.pg.Rect(list_rect.right + 14, list_rect.top, 266, list_rect.height)
        self.pg.draw.rect(self.screen, (*PANEL_ALT, 255), list_rect, border_radius=10)
        self.pg.draw.rect(self.screen, GRID, list_rect, 1, border_radius=10)
        self.pg.draw.rect(self.screen, (*PANEL_ALT, 255), preview_rect, border_radius=10)
        self.pg.draw.rect(self.screen, GRID, preview_rect, 1, border_radius=10)

        row_height = 64
        visible = 7
        start = min(self.scroll, max(0, len(self.library_games) - visible))
        for visual_index, game in enumerate(self.library_games[start : start + visible]):
            absolute_index = start + visual_index
            row = self.pg.Rect(
                list_rect.left + 9,
                list_rect.top + 10 + visual_index * row_height,
                list_rect.width - 18,
                row_height - 5,
            )
            selected = absolute_index == self.game_selection
            self.pg.draw.rect(self.screen, PANEL_SELECTED if selected else PANEL_ALT, row, border_radius=7)
            if selected:
                self.pg.draw.rect(self.screen, BLUE_DARK, row, 2, border_radius=7)
            color = WHITE if selected else TEXT
            index = self.font_tiny.render(self._t(f"{absolute_index + 1:02d}"), True, WHITE if selected else MUTED)
            format_label = game.extension[1:].upper()
            variants = self.library_variant_counts.get(game.title.casefold(), 1)
            if variants > 1:
                format_label += f" · {variants} DATEIEN"
            suffix = self.font_tiny.render(self._t(format_label), True, BLUE_DARK if selected else MUTED)
            title_width = max(120, row.width - index.get_width() - suffix.get_width() - 58)
            title_text = self._ellipsize(self.font, game.title, title_width)
            title = self.font.render(self._t(title_text), True, color)
            record = self.catalog.record(game)
            metadata = record.get("metadata", {})
            year = metadata.get("year") or "JAHR OFFEN"
            detail_text = f"{year} · {metadata.get('genre') or 'Unbekannt'}"
            detail = self.font_tiny.render(
                self._t(self._ellipsize(self.font_tiny, self._t(detail_text), title_width)),
                True,
                WHITE if selected else MUTED,
            )
            self.screen.blit(index, (row.left + 12, row.top + 22))
            text_left = row.left + 48
            self.screen.blit(title, (text_left, row.top + 6))
            self.screen.blit(detail, (text_left, row.top + 37))
            self.screen.blit(suffix, (row.right - suffix.get_width() - 12, row.top + 22))

        selected_game = self.library_games[self.game_selection]
        self._queue_cover_download(selected_game)
        self._draw_library_preview(preview_rect, selected_game)

    def _draw_library_preview(self, rect: Any, game: Game) -> None:
        cover = self._game_cover(game)
        cover_rect = self.pg.Rect(0, 0, 210, 270)
        cover_rect.midtop = (rect.centerx, rect.top + 17)
        if cover is not None:
            self.screen.blit(cover, cover_rect)
            cover_status = "LOKAL GESPEICHERT"
        else:
            self.pg.draw.rect(self.screen, (7, 15, 34), cover_rect, border_radius=8)
            self.pg.draw.rect(self.screen, GRID, cover_rect, 1, border_radius=8)
            self.pg.draw.circle(self.screen, GRID_LIGHT, cover_rect.center, 61)
            self.pg.draw.circle(self.screen, VIOLET, cover_rect.center, 61, 3)
            self.pg.draw.circle(self.screen, BLUE_DARK, cover_rect.center, 43, 2)
            self.pg.draw.circle(self.screen, PANEL, cover_rect.center, 14)
            key = game_key(game)
            if key in self.cover_downloads:
                cover_status = "COVER WIRD GELADEN …"
            elif key in self.cover_failures:
                cover_status = "ONLINE NICHT GEFUNDEN"
            else:
                cover_status = "COVER WIRD GESUCHT …"
        status = self.font_tiny.render(self._t(cover_status), True, GREEN if cover is not None else MUTED)
        self.screen.blit(status, status.get_rect(center=(rect.centerx, cover_rect.bottom + 18)))

        title_lines = self._wrapped_lines(self.font_small, game.title, rect.width - 30)[:2]
        title_y = cover_rect.bottom + 42
        for line_index, line in enumerate(title_lines):
            title = self.font_small.render(self._t(line), True, WHITE)
            self.screen.blit(title, title.get_rect(center=(rect.centerx, title_y + line_index * 23)))
        record = self.catalog.record(game)
        metadata = record.get("metadata", {})
        year = metadata.get("year") or "JAHR OFFEN"
        region = metadata.get("region") or "UNBEKANNT"
        information = self.font_tiny.render(
            self._t(self._ellipsize(
                self.font_tiny,
                self._t(f"{year} · {str(region).upper()} · {game.extension[1:].upper()}"),
                rect.width - 24,
            )),
            True,
            MUTED,
        )
        info_y = title_y + max(1, len(title_lines)) * 23 + 10
        self.screen.blit(information, information.get_rect(center=(rect.centerx, info_y)))
        hint = self.font_tiny.render(self._t("BESTÄTIGEN: GAME ROOM"), True, BLUE_DARK)
        self.screen.blit(hint, hint.get_rect(center=(rect.centerx, rect.bottom - 19)))

    def _draw_recent(self, width: int, height: int) -> None:
        heading = self.font_title.render(self._t("ZULETZT GESPIELT"), True, BLUE_DARK)
        self.screen.blit(heading, (int(width * 0.1), int(height * 0.09)))
        panel = self.pg.Rect(96, 145, 768, 455)
        self._panel(panel)
        if not self.recent_games:
            message = self.font_large.render(self._t("NOCH KEIN SPIEL GESTARTET"), True, MUTED)
            self.screen.blit(message, message.get_rect(center=panel.center))
            return
        for index, game in enumerate(self.recent_games[:8]):
            record = self.catalog.record(game)
            row = self.pg.Rect(panel.left + 22, panel.top + 18 + index * 51, panel.width - 44, 46)
            selected = index == self.recent_selection
            if selected:
                self.pg.draw.rect(self.screen, BLUE, row, border_radius=5)
            title = self.font.render(self._t(self._ellipsize(self.font, game.title, 430)), True, WHITE if selected else TEXT)
            played = time.strftime("%d.%m.%Y %H:%M", time.localtime(int(record.get("last_played", 0))))
            detail = self.font_small.render(
                self._t(f"{played} · {self._format_duration(int(record.get('seconds', 0)))}"),
                True, WHITE if selected else MUTED,
            )
            self.screen.blit(title, (row.left + 12, row.centery - title.get_height() // 2))
            self.screen.blit(detail, (row.right - detail.get_width() - 12, row.centery - detail.get_height() // 2))

    @staticmethod
    def _format_duration(seconds: int) -> str:
        hours, remainder = divmod(max(0, seconds), 3600)
        minutes = remainder // 60
        return f"{hours} h {minutes:02d} min" if hours else f"{minutes} min"

    def _draw_game_room(self, width: int, height: int) -> None:
        game = self.room_game
        if game is None:
            return
        record = self.catalog.record(game)
        heading = self.font_small.render(self._t("NOVA GAME ROOM"), True, VIOLET)
        self.screen.blit(heading, (46, 36))
        title = self.font_large.render(self._t(self._ellipsize(self.font_large, game.title, 790)), True, WHITE)
        self.screen.blit(title, (46, 67))
        panel = self.pg.Rect(35, 118, 890, 526)
        self._panel(panel)
        cover = self._game_cover(game)
        cover_rect = self.pg.Rect(panel.left + 22, panel.top + 31, 205, 262)
        if cover is not None:
            self.screen.blit(cover, cover_rect)
        else:
            self.pg.draw.rect(self.screen, PANEL_ALT, cover_rect, border_radius=8)
            self.pg.draw.circle(self.screen, GRID_LIGHT, cover_rect.center, 72)
            self.pg.draw.circle(self.screen, VIOLET, cover_rect.center, 72, 4)
            self.pg.draw.circle(self.screen, PANEL_ALT, cover_rect.center, 18)
            missing = self.font_small.render(self._t("LOKALES COVER FEHLT"), True, BLUE_DARK)
            self.screen.blit(missing, missing.get_rect(center=(cover_rect.centerx, cover_rect.bottom - 25)))
        metadata = record.get("metadata", {})
        stats = (
            f"{metadata.get('year') or 'JAHR OFFEN'} · {metadata.get('genre', 'Unbekannt')} · "
            f"{metadata.get('region', 'UNBEKANNT')} · {metadata.get('players', 1)} SPIELER"
        )
        stats_surface = self.font_small.render(self._t(self._ellipsize(self.font_small, self._t(stats), 610)), True, MUTED)
        self.screen.blit(stats_surface, (panel.left + 255, panel.top + 16))
        actions = (
            ("SPIELEN", "Startart wählen"),
            ("FORTSETZEN", "Sitzung laden oder Memory Card verwenden"),
            ("SPIELPROFIL", "NOVA Graphics: EIN" if graphics.enabled(record.get("profile", {}))
             and not record.get("safe_mode") else "Core, Grafik, Latenz und Lautstärke"),
            ("DISCS", f"{len(self.room_discs)} erkannt"),
            ("SPIELSTÄNDE", "Memory Card öffnen"),
            ("MEDIEN", "Handbuch und Screenshots"),
            ("SPIELDETAILS", "Jahr, Cover, Entwickler und Beschreibung"),
            ("FAVORIT", "JA" if record.get("favorite") else "NEIN"),
            ("DURCHGESPIELT", "JA" if record.get("completed") else "NEIN"),
            ("NOVA SAFE MODE", "AKTIV" if record.get("safe_mode") else "AUS"),
            ("KOMPATIBILITÄT", self._compat_label(game)),
            ("ZURÜCK", ""),
        )
        card_left = panel.left + 250
        card_top = panel.top + 48
        card_width = 293
        card_height = 62
        for index, (label, detail) in enumerate(actions):
            column = index % 2
            row_index = index // 2
            card = self.pg.Rect(
                card_left + column * (card_width + 12),
                card_top + row_index * (card_height + 7),
                card_width,
                card_height,
            )
            self._draw_action_card(card, label, detail, index == self.room_selection)
        performance = record.get("performance", {})
        fps = performance.get("fps")
        perf_text = "FPS: nicht vom Core protokolliert" if fps is None else f"FPS: {float(fps):.1f}"
        safe = " · SAFE MODE AKTIV" if record.get("safe_mode") else ""
        footer = self.font_small.render(
            self._t(f"{int(record.get('launches', 0))} Starts · {self._format_duration(int(record.get('seconds', 0)))} · {perf_text}{safe}"),
            True, RED if record.get("safe_mode") else MUTED,
        )
        self.screen.blit(footer, (panel.left + 22, panel.bottom - 43))
        peak_temperature = performance.get("peak_temperature_c")
        average_cpu = performance.get("average_cpu_percent")
        peak_rss = performance.get("peak_rss_mb")
        if average_cpu is not None or peak_rss is not None:
            live_text = self.font_small.render(
                self._t("LIVE-ANALYSE · "
                + (f"CPU Ø {float(average_cpu):.1f} %" if average_cpu is not None else "CPU n/v")
                + " · "
                + (f"RAM MAX {float(peak_rss):.0f} MB" if peak_rss is not None else "RAM n/v")),
                True,
                GREEN,
            )
            self.screen.blit(live_text, (panel.left + 22, panel.bottom - 21))
        if peak_temperature is not None and float(peak_temperature) >= 80:
            hint = self.font_small.render(
                self._t("PERFORMANCE-HINWEIS: native Auflösung / kein Shader / Safe Mode prüfen"), True, RED
            )
            self.screen.blit(hint, (panel.left + 250, panel.bottom - 62))

    def _draw_action_card(self, rect: Any, label: str, detail: str, selected: bool) -> None:
        self.pg.draw.rect(self.screen, PANEL_SELECTED if selected else PANEL_ALT, rect, border_radius=9)
        self.pg.draw.rect(
            self.screen,
            BLUE_DARK if selected else GRID,
            rect,
            2 if selected else 1,
            border_radius=9,
        )
        label_text = self._ellipsize(self.font_small, self._t(label), rect.width - 30)
        detail_text = self._ellipsize(self.font_tiny, self._t(detail), rect.width - 30) if detail else ""
        label_surface = self.font_small.render(self._t(label_text), True, WHITE if selected else TEXT)
        detail_surface = self.font_tiny.render(self._t(detail_text), True, BLUE_DARK if selected else MUTED)
        self.screen.blit(label_surface, (rect.left + 15, rect.top + 10))
        self.screen.blit(detail_surface, (rect.left + 15, rect.top + 36))

    def _draw_game_profile(self, width: int, height: int) -> None:
        game = self.room_game
        if game is None:
            return
        heading = self.font_title.render(self._t("SPIELPROFIL"), True, BLUE_DARK)
        self.screen.blit(heading, (80, 45))
        subtitle = self.font.render(self._t(self._ellipsize(self.font, game.title, 700)), True, MUTED)
        self.screen.blit(subtitle, (82, 98))
        panel = self.pg.Rect(80, 132, 800, 545)
        self._panel(panel)
        profile = self.catalog.record(game).get("profile", {})
        base = self.config.get("emulator", {})
        labels = tuple((label, key) for key, label, _choices, _default in graphics.FIELDS) + (
            ("MEMORY CARD ÜBERNEHMEN", "nova_graphics_import_card"),
            ("EMULATOR / CORE", "backend"),
            ("RETROARCH-CORE", "core"),
            ("INTERNE AUFLÖSUNG", "internal_resolution"),
            ("WIDESCREEN-HACK", "widescreen"),
            ("BILDFILTER", "video_smooth"),
            ("VSYNC", "video_vsync"),
            ("INPUT-POLLING", "low_latency"),
            ("RUN-AHEAD", "runahead_frames"),
            ("FRAMESKIP", "frameskip"),
            ("SHADER", "shader"),
            ("SPIELLAUTSTÄRKE", "game_volume"),
            ("AUDIOPUFFER", "audio_latency_ms"),
            ("LIVE-FPS & ANALYSE", "live_performance"),
            ("SPIELREGION", "ps1_region"),
            ("CONTROLLER 1", "controller_type_p1"),
            ("CONTROLLER 2", "controller_type_p2"),
            ("CONTROLLER 3", "controller_type_p3"),
            ("CONTROLLER 4", "controller_type_p4"),
            ("GERÄT FÜR SPIELER 1", "controller_port_p1"),
            ("GERÄT FÜR SPIELER 2", "controller_port_p2"),
            ("GERÄT FÜR SPIELER 3", "controller_port_p3"),
            ("GERÄT FÜR SPIELER 4", "controller_port_p4"),
            ("VIBRATION", "vibration"),
            ("MULTITAP", "multitap"),
            ("MEMORY CARD 1", "memory_card_1"),
            ("MEMORY CARD 2", "memory_card_2"),
            ("DUCKSTATION PGXP", "duckstation_pgxp"),
            ("DUCKSTATION RENDERER", "duckstation_renderer"),
            ("SCHNELLSPEICHERN (PCSX)", "quick_save_enabled"),
        )
        friendly = {
            "auto": "AUTOMATISCH",
            "digital": "DIGITALES PAD",
            "dual_analog": "DUAL ANALOG",
            "dualshock": "DUALSHOCK",
            "disabled": "AUS",
            "port 1 only": "ANSCHLUSS 1",
            "per_game": "PRO SPIEL",
            "shared": "GEMEINSAM",
            "pal": "PAL · 50 HZ",
            "ntsc-u": "NTSC-U · 60 HZ",
            "ntsc-j": "NTSC-J · 60 HZ",
        }
        values: list[tuple[str, str]] = []
        for label, key in labels:
            value = (graphics.values(profile)[key] if key in graphics.DEFAULTS else
                     profile.get(key, base.get(key, True if key == "quick_save_enabled" else None)))
            if key == "nova_graphics_import_card":
                rendered = "X: PRÜFEN"
            elif isinstance(value, bool):
                rendered = "EIN" if value else "AUS"
            elif key == "nova_graphics_filter":
                rendered = "BILINEAR" if value == "BilinearBinAlpha" else "NEAREST"
            elif key == "game_volume":
                rendered = f"{value} %"
            elif key == "audio_latency_ms":
                rendered = f"{value} MS"
            elif key == "runahead_frames":
                rendered = "AUS" if not value else f"{value} FRAME(S)"
            elif key.startswith("controller_port_p"):
                rendered = f"CONTROLLER {value}"
            else:
                rendered = friendly.get(str(value).casefold(), str(value).upper())
            values.append((label, rendered))
        values.append(("MEHRSPIELER-CHECK", "Bestätigen: Startzuordnung prüfen"))
        values.append(("ZURÜCK", ""))
        visible_rows = 15
        start = max(0, min(self.profile_selection - 7, len(values) - visible_rows))
        visible = tuple(values[start : start + visible_rows])
        self._draw_option_rows(
            panel,
            visible,
            self.profile_selection - start,
            row_height=32,
            top_offset=3,
        )
        if self.catalog.record(game).get("safe_mode"):
            hint = "SAFE MODE: NOVA Graphics und riskante Profilwerte sind deaktiviert."
            color = RED
        elif graphics.enabled(profile):
            hint = "NOVA Graphics: Memory Card übernehmen; Schnellspeicherstände bleiben getrennt."
            color = BLUE_DARK
        else:
            hint = "NOVA Graphics ist aus; die bisherigen Spieleinstellungen gelten."
            color = MUTED
        warning = self.font_small.render(self._ellipsize(self.font_small, self._t(hint), panel.width - 30), True, color)
        self.screen.blit(warning, warning.get_rect(center=(panel.centerx, panel.bottom - 20)))

    def _draw_game_metadata(self, width: int, height: int) -> None:
        game = self.room_game
        if game is None:
            return
        heading = self.font_title.render(self._t("SPIEL-METADATEN"), True, BLUE_DARK)
        self.screen.blit(heading, (80, 55))
        panel = self.pg.Rect(100, 155, 760, 430)
        self._panel(panel)
        metadata = self.catalog.record(game).get("metadata", {})
        release_parts = str(metadata.get("release_date") or "").split("-")
        month = release_parts[1] if len(release_parts) == 3 else "OFFEN"
        day = release_parts[2] if len(release_parts) == 3 else "OFFEN"
        values = (
            ("ERSCHEINUNGSJAHR", str(metadata.get("year") or "OFFEN")),
            ("MONAT", month),
            ("TAG", day),
            ("GENRE", str(metadata.get("genre") or "UNBEKANNT").upper()),
            ("REGION", str(metadata.get("region") or "UNBEKANNT")),
            ("SPIELER", str(metadata.get("players") or 1)),
            ("ENTWICKLER", str(metadata.get("developer") or "OFFEN").upper()),
            ("ZURÜCK", ""),
        )
        self._draw_option_rows(panel, values, self.metadata_selection, row_height=47, top_offset=12)
        hint = self.font_small.render(self._t("Links/Rechts ändert Werte · Datum wird für „Heute damals“ verwendet"), True, MUTED)
        self.screen.blit(hint, hint.get_rect(center=(panel.centerx, panel.bottom - 22)))

    def _draw_game_discs(self, width: int, height: int) -> None:
        heading = self.font_title.render(self._t("DISC WECHSELN"), True, BLUE_DARK)
        self.screen.blit(heading, (90, 60))
        panel = self.pg.Rect(90, 155, 780, 430)
        self._panel(panel)
        if not self.room_discs:
            message = self.font_large.render(self._t("KEINE DISCS ERKANNT"), True, MUTED)
            self.screen.blit(message, message.get_rect(center=panel.center))
            return
        rows = tuple(
            (f"DISC {disc_number(item)}", self._ellipsize(self.font_small, item.path.name, 470))
            for item in self.room_discs
        )
        self._draw_option_rows(panel, rows, self.disc_selection, row_height=58)
        hint = self.font_small.render(self._t("Im Spiel: SELECT+L1/R1 Disc wählen · SELECT+DREIECK Laufwerk öffnen/schließen"), True, MUTED)
        self.screen.blit(hint, hint.get_rect(center=(panel.centerx, panel.bottom - 24)))

    def _draw_game_media(self, width: int, height: int) -> None:
        game = self.room_game
        if game is None:
            return
        heading = self.font_title.render(self._t("SPIELMEDIEN"), True, BLUE_DARK)
        self.screen.blit(heading, (85, 55))
        panel = self.pg.Rect(85, 145, 790, 470)
        self._panel(panel)
        manual = find_manual(game)
        screenshot_dirs = (game.path.parent / "screenshots", self.catalog.path.parent / "screenshots")
        screenshots: list[Path] = []
        for directory in screenshot_dirs:
            try:
                screenshots.extend(
                    path for path in directory.iterdir()
                    if path.is_file() and path.suffix.casefold() in {".png", ".jpg", ".jpeg"}
                    and game.path.stem.casefold() in path.stem.casefold()
                )
            except OSError:
                continue
        rows = (
            ("HANDBUCH", manual.name if manual else "NICHT GEFUNDEN"),
            ("SCREENSHOTS", f"{len(screenshots)} GEFUNDEN"),
            ("COVER", "LOKAL / CACHE" if self._game_cover(game) else "WIRD GESUCHT ODER FEHLT"),
            ("ZURÜCK", ""),
        )
        self._draw_option_rows(panel, rows, self.media_selection, row_height=60, top_offset=18)
        if screenshots:
            try:
                preview = self.pg.image.load(str(screenshots[0])).convert_alpha()
                preview = self.pg.transform.smoothscale(preview, (280, 158))
                self.screen.blit(preview, (panel.centerx - 140, panel.bottom - 190))
            except (OSError, self.pg.error):
                pass
        hint = self.font_small.render(self._t("Handbuch: Bestätigen · Links/Rechts blättert · Dateien bleiben auf der SSD"), True, MUTED)
        self.screen.blit(hint, hint.get_rect(center=(panel.centerx, panel.bottom - 22)))

    def _draw_manual(self, width: int, height: int) -> None:
        document = self.manual_document
        heading = self.font_title.render(self._t("HANDBUCH"), True, BLUE_DARK)
        self.screen.blit(heading, (55, 25))
        if document is None or self.manual_surface is None:
            message = self.font_large.render(self._t("SEITE NICHT VERFÜGBAR"), True, RED)
            self.screen.blit(message, message.get_rect(center=(width // 2, height // 2)))
            return
        page = self.font.render(
            self._t(f"SEITE {self.manual_page + 1} / {document.pages}"), True, MUTED
        )
        self.screen.blit(page, (width - page.get_width() - 55, 42))
        frame = self.pg.Rect(45, 92, 870, 585)
        self.pg.draw.rect(self.screen, (30, 31, 35), frame, border_radius=6)
        rect = self.manual_surface.get_rect(center=frame.center)
        self.screen.blit(self.manual_surface, rect)
        hint = self.font_small.render(self._t("LINKS/RECHTS: BLÄTTERN · KREIS/ESCAPE: ZURÜCK"), True, WHITE)
        self.screen.blit(hint, hint.get_rect(center=(frame.centerx, frame.bottom - 14)))

    def _draw_launching(self, width: int, height: int) -> None:
        overlay = self.pg.Surface((width, height), self.pg.SRCALPHA)
        overlay.fill((3, 7, 19, 228))
        self.screen.blit(overlay, (0, 0))
        disc_center = (width // 2, height // 2 - 55)
        self.pg.draw.circle(self.screen, PANEL_ALT, disc_center, 68)
        self.pg.draw.circle(self.screen, VIOLET, disc_center, 68, 4)
        self.pg.draw.circle(self.screen, BLUE_DARK, disc_center, 51, 2)
        self.pg.draw.circle(self.screen, BG, disc_center, 17)
        title = self.font_large.render(self._t("DISC WIRD GELADEN"), True, BLUE_DARK)
        self.screen.blit(title, title.get_rect(center=(width // 2, height // 2 + 65)))
        game_title = self.status.removesuffix(" wird gestartet …")
        game = self.font.render(self._t(game_title), True, MUTED)
        self.screen.blit(game, game.get_rect(center=(width // 2, height // 2 + 105)))

    def _draw_memory(self, width: int, height: int) -> None:
        if self.state != "memory_files":
            draw_card_browser(self, width, height)
            if self.state != "memory":
                self._draw_memory_dialog(width, height)
            return
        heading = self.font_title.render(self._t("MEMORY CARD"), True, BLUE_DARK)
        self.screen.blit(heading, (int(width * 0.1), int(height * 0.09)))
        available = self.backup_free_space
        free_label = format_size(available) if available is not None else "UNBEKANNT"
        summary = self.font_small.render(
            self._t(f"{len(self.savegames)} DATEIEN · BACKUP: {self.backup_label} · FREI: {free_label}"),
            True,
            GREEN,
        )
        self.screen.blit(summary, (int(width * 0.9) - summary.get_width(), int(height * 0.12)))
        panel = self.pg.Rect(int(width * 0.1), int(height * 0.2), int(width * 0.8), int(height * 0.61))
        self._panel(panel)
        if not self.savegames:
            message = self.font_large.render(self._t("NOCH KEINE SPIELSTÄNDE GEFUNDEN"), True, MUTED)
            self.screen.blit(message, message.get_rect(center=(panel.centerx, panel.centery - 20)))
            path = self.font_small.render(
                self._t("/home/novapsx/.local/share/novapsx/saves"), True, MUTED
            )
            self.screen.blit(path, path.get_rect(center=(panel.centerx, panel.centery + 34)))
            return

        row_height = 52
        visible = max(1, (panel.height - 54) // row_height)
        start = min(self.save_scroll, max(0, len(self.savegames) - visible))
        for visual_index, entry in enumerate(self.savegames[start : start + visible]):
            absolute_index = start + visual_index
            row = self.pg.Rect(
                panel.left + 20,
                panel.top + 18 + visual_index * row_height,
                panel.width - 40,
                row_height - 5,
            )
            selected = absolute_index == self.save_selection
            if selected:
                self.pg.draw.rect(self.screen, BLUE, row, border_radius=5)
            title = self.font.render(
                self._t(self._ellipsize(self.font, entry.title, 420)),
                True,
                WHITE if selected else TEXT,
            )
            date = time.strftime("%d.%m.%Y %H:%M", time.localtime(entry.modified))
            kind_label = "Memory Card" if entry.kind == "SAVEGAME" else "Savestate"
            detail_text = f"{kind_label} · {format_size(entry.size)} · {date}"
            detail = self.font_small.render(self._t(detail_text), True, WHITE if selected else MUTED)
            self.screen.blit(title, (row.left + 14, row.top + 8))
            self.screen.blit(detail, (row.right - detail.get_width() - 14, row.top + 13))

        hint = self.font_small.render(self._t("Bestätigen: Karte anzeigen / Savestate verwalten · Kreis: zurück"), True, MUTED)
        self.screen.blit(hint, hint.get_rect(center=(panel.centerx, panel.bottom - 22)))
        blocks = self.selected_save_blocks
        if blocks is not None:
            label = self.font_small.render(self._t(f"MEMORY CARD · {blocks}/15 BLÖCKE"), True, BLUE_DARK)
            self.screen.blit(label, (panel.left + 28, panel.bottom - 49))
            for index in range(15):
                box = self.pg.Rect(panel.left + 270 + index * 27, panel.bottom - 48, 21, 18)
                self.pg.draw.rect(self.screen, VIOLET if index < blocks else GRID, box, border_radius=2)

    def _draw_memory_dialog(self, width: int, height: int) -> None:
        dim = self.pg.Surface((width, height), self.pg.SRCALPHA)
        dim.fill((15, 16, 22, 120))
        self.screen.blit(dim, (0, 0))
        entry = self._selected_save()
        if entry is None:
            return
        dialog = self.pg.Rect(165, 160, 630, 395)
        # Dialog text must not visually mix with the save list underneath.
        self._panel(dialog, opaque=True)
        title = self.font_large.render(self._t(self._ellipsize(self.font_large, entry.title, 560)), True, BLUE_DARK)
        self.screen.blit(title, title.get_rect(center=(dialog.centerx, dialog.top + 48)))

        if self.state == "memory_actions":
            actions = (
                ("BACKUP ERSTELLEN", "Ganze Datei · " + self.backup_label),
                ("BACKUP WIEDERHERSTELLEN", "Ganze Datei · gesicherte Version auswählen"),
                ("IN PAPIERKORB", "Ganze Datei · mit vorherigem Backup"),
                ("SICHERUNGEN PRÜFEN", "Zuordnung, Prüfsumme und freier Platz"),
                ("ZURÜCK", ""),
            )
            self._draw_option_rows(
                dialog, actions, self.memory_action_selection, row_height=58, top_offset=88
            )
            return

        if self.state == "memory_backups":
            subtitle = self.font_small.render(
                self._t(f"{len(self.memory_backups)} BACKUP(S) · Bestätigen zur Auswahl"), True, MUTED
            )
            self.screen.blit(subtitle, subtitle.get_rect(center=(dialog.centerx, dialog.top + 82)))
            start = max(0, self.backup_selection - 4)
            for visual_index, backup in enumerate(self.memory_backups[start : start + 5]):
                index = start + visual_index
                row = self.pg.Rect(
                    dialog.left + 34,
                    dialog.top + 104 + visual_index * 45,
                    dialog.width - 68,
                    39,
                )
                selected = index == self.backup_selection
                if selected:
                    self.pg.draw.rect(self.screen, BLUE, row, border_radius=5)
                date = time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(backup.modified))
                text = self.font_small.render(
                    self._t(f"{date} · {format_size(backup.size)} · {'zugeordnet' if backup.has_manifest else 'alt / Herkunft offen'}"),
                    True,
                    WHITE if selected else TEXT,
                )
                self.screen.blit(text, (row.left + 14, row.centery - text.get_height() // 2))
            return

        if self.memory_pending == "restore_legacy":
            warning = "ALTE SICHERUNG ZUORDNEN?"
            detail = "Herkunft unbekannt. Nur für die passende Karte bestätigen."
        elif self.memory_pending == "restore":
            warning = "BACKUP WIEDERHERSTELLEN?"
            detail = "Der aktuelle Stand wird vorher automatisch gesichert."
        else:
            warning = "SPIELSTAND IN PAPIERKORB?"
            detail = "Er wird vorher gesichert und nicht endgültig gelöscht."
        rendered = self.font_large.render(self._t(warning), True, RED)
        self.screen.blit(rendered, rendered.get_rect(center=(dialog.centerx, dialog.centery - 15)))
        info = self.font_small.render(self._t(detail), True, TEXT)
        self.screen.blit(info, info.get_rect(center=(dialog.centerx, dialog.centery + 38)))
        confirm = self.font.render(self._t("Bestätigen: JA     Kreis/Escape: ZURÜCK"), True, BLUE_DARK)
        self.screen.blit(confirm, confirm.get_rect(center=(dialog.centerx, dialog.bottom - 58)))

    def _open_setup(self) -> None:
        self.setup_active = True
        self.setup_page = 0
        self.setup_selection = 1
        self.state = "setup"
        self.error = ""

    def _confirm_setup(self) -> None:
        page = SETUP_PAGES[self.setup_page]
        if self.setup_selection == 0:
            if page.action == "language":
                self._toggle_language()
            elif page.action == "controller":
                self.state = "controller"
                self.controller_selection = 0
            elif page.action == "bluetooth":
                self.bluetooth_return_state = "setup"
                self._open_bluetooth()
            elif page.action in {"wifi", "ssh"}:
                self._open_connectivity(page.action)
            elif page.action == "bios":
                self.state = "bios"
            elif page.action == "library":
                self.refresh_async(clear_error=False, force_library_scan=True)
            elif page.action == "memory":
                self._open_memory()
            elif page.action == "audio":
                self.state = "audio"
                self.audio_selection = 0
            return
        if self.setup_page + 1 < len(SETUP_PAGES):
            self.setup_page += 1
            self.setup_selection = 1
            return
        try:
            candidate = complete_setup(self.config, self.config_path)
        except (RuntimeError, OSError) as exc:
            self.error = str(exc)
            return
        self.config = candidate
        self.setup_active = False
        self.state = "home"
        self.status = "Einrichtung abgeschlossen"

    def _draw_setup(self) -> None:
        page = SETUP_PAGES[self.setup_page]
        title = self.font_large.render(self._t(page.title), True, BLUE_DARK)
        self.screen.blit(title, (80, 62))
        panel = self.pg.Rect(80, 135, 800, 490)
        self._panel(panel)
        progress = self.font_small.render(f"{self.setup_page + 1} / {len(SETUP_PAGES)}", True, MUTED)
        self.screen.blit(progress, (panel.right - 65, panel.top + 18))
        for index, line in enumerate(page.lines):
            text = self.font_small.render(self._t(line), True, TEXT)
            self.screen.blit(text, (panel.left + 25, panel.top + 60 + index * 42))
        if page.action == "controller":
            detail = f"{len(self.joysticks)} " + self._t("verbunden")
        elif page.action == "library":
            detail = f"{len(self.games)} " + self._t("SPIELE")
        elif self.setup_page == 0:
            detail = "English" if self.config.get("language") == "en" else "Deutsch"
        else:
            detail = ""
        choices = ((page.action_label, detail),
                   ("ABSCHLIESSEN" if self.setup_page == len(SETUP_PAGES)-1 else "WEITER", ""))
        buttons = self.pg.Rect(panel.left, panel.top + 310, panel.width, 150)
        self._draw_option_rows(buttons, choices, self.setup_selection, row_height=65)

    def _draw_settings(self, width: int, height: int) -> None:
        heading = self.font_title.render(self._t("SYSTEM"), True, BLUE_DARK)
        self.screen.blit(heading, (int(width * 0.1), int(height * 0.09)))
        panel = self.pg.Rect(70, 125, 820, 490)
        self._panel(panel)
        items = (
            ("CONTROLLER", f"{len(self.joysticks)} verbunden"),
            ("SPIELELAUFWERKE", "Automatisch einbinden und neu einlesen"),
            (
                "AUDIO",
                next(
                    (
                        label
                        for label, device in AUDIO_OUTPUTS
                        if device == self.config["emulator"].get("audio_device")
                    ),
                    "HDMI",
                ),
            ),
            ("MENÜ-GRAFIK", "Vollbild, Filter, Animationen und Scanlines"),
            ("SPIELGRAFIK & LATENZ", "Bildfilter, VSync und Controller-Reaktion"),
            ("NOVA-ZENTRALE", "Statistik, System, BIOS, Bibliothek und Erfolge"),
            ("AUSSCHALTEN", "Neustart oder sicher herunterfahren"),
            ("SPRACHE / LANGUAGE", "English" if self.config.get("language") == "en" else "Deutsch"),
            ("VERBINDUNGEN", "WLAN, SSH und Bluetooth"),
            ("SPIELEINFOS & JAHRE", "Automatische Zuordnung und Sortierung"),
        )
        card_width = 365
        card_height = 70
        for index, (title_text, detail_text) in enumerate(items):
            column = index % 2
            row_index = index // 2
            row = self.pg.Rect(
                panel.left + 32 + column * (card_width + 26),
                panel.top + 26 + row_index * (card_height + 16),
                card_width,
                card_height,
            )
            selected = index == self.settings_selection
            self.pg.draw.rect(self.screen, PANEL_SELECTED if selected else PANEL_ALT, row, border_radius=11)
            self.pg.draw.rect(self.screen, BLUE_DARK if selected else GRID, row, 2 if selected else 1, border_radius=11)
            title = self.font.render(self._t(title_text), True, WHITE if selected else TEXT)
            detail_text = self._ellipsize(self.font_small, self._t(detail_text), row.width - 32)
            detail = self.font_small.render(self._t(detail_text), True, BLUE_DARK if selected else MUTED)
            self.screen.blit(title, (row.left + 16, row.top + 15))
            self.screen.blit(detail, (row.left + 16, row.top + 43))

    def _draw_hub(self, width: int, height: int) -> None:
        titles = {
            "hub": "NOVA-ZENTRALE",
            "stats": "RETRO-STATISTIK",
            "health": "SYSTEMPRÜFUNG",
            "bios": "PS1-BIOS",
            "library_info": "BIBLIOTHEK-ANALYSE",
            "achievements": "NOVA-ERFOLGE",
        }
        heading = self.font_title.render(self._t(titles[self.state]), True, BLUE_DARK)
        self.screen.blit(heading, (80, 52))
        panel = self.pg.Rect(80, 145, 800, 470)
        self._panel(panel)
        if self.state == "hub":
            values = (
                ("RETRO-STATISTIK", "Spielzeit, Starts und Sitzungen"),
                ("SYSTEMPRÜFUNG", "Temperatur, RAM, Speicher und Spannungswarnungen"),
                ("PS1-BIOS", "Firmware, Region und Prüfsumme"),
                ("BIBLIOTHEK", "Ungespielt, Favoriten und durchgespielt"),
                ("NOVA-ERFOLGE", "Komplett lokal und ohne Onlinekonto"),
                ("EINRICHTUNG", "Hinweise und erste Schritte erneut öffnen"),
                ("SOFTWARE-UPDATE", "Version prüfen und installieren"),
                ("WARTUNGSZENTRALE", "Diagnose und Backup-Status"),
                ("NOVA GRAPHICS MANAGER", "Grafik-Builds und Sitzungen"),
            )
            self._draw_option_rows(panel, values, self.hub_selection, row_height=49, top_offset=10)
            return
        if self.state == "stats":
            summary = self.catalog.summary()
            sessions = self.catalog.data.get("sessions", [])
            rows = (
                ("GESAMTSPIELZEIT", self._format_duration(summary.seconds)),
                ("SPIELSTARTS", str(summary.launches)),
                ("ERFASSTE SITZUNGEN", str(len(sessions))),
                ("FEHLERHAFTE LETZTE STARTS", str(summary.crashes)),
                ("MEISTGESPIELT", self._most_played_title()),
            )
            self._draw_info_rows(panel, rows)
            return
        if self.state == "health":
            if time.monotonic() >= self.health_refresh_at:
                self.health = read_system_health()
                self.health_refresh_at = time.monotonic() + 2.0
            health = self.health
            rows = (
                ("CPU-TEMPERATUR", "NICHT VERFÜGBAR" if health.temperature_c is None else f"{health.temperature_c:.1f} °C"),
                ("RAM-BELEGUNG", "NICHT VERFÜGBAR" if health.memory_percent is None else f"{health.memory_percent} %"),
                ("SYSTEMSPEICHER", "NICHT VERFÜGBAR" if health.disk_percent is None else f"{health.disk_percent} % BELEGT"),
                ("SYSTEMLAST 1 MIN", "NICHT VERFÜGBAR" if health.load_1m is None else f"{health.load_1m:.2f}"),
                ("DROSSELUNG JETZT", "UNBEKANNT" if health.throttled is None else ("JA" if health.throttled else "NEIN")),
                ("WARNUNG SEIT START", "UNBEKANNT" if health.throttled_raw is None else (f"0x{health.throttled_raw:x}" if health.throttled_raw & 0xF0000 else "KEINE")),
                ("SPIELE-SSD", self._smart_health_text()),
                ("KATALOG", "PRÜFUNG NÖTIG" if self.catalog.warning else "IN ORDNUNG"),
            )
            self._draw_info_rows(panel, rows, row_step=49, start_offset=25)
            warning = " · ".join(health.warnings) if health.warnings else "KEINE KRITISCHE WARNUNG"
            color = RED if health.warnings else GREEN
            surface = self.font.render(self._t(warning), True, color)
            self.screen.blit(surface, surface.get_rect(center=(panel.centerx, panel.bottom - 30)))
            return
        if self.state == "bios":
            self._draw_bios_info(panel)
            return
        if self.state == "library_info":
            summary = self.catalog.summary()
            rows = (
                ("SPIELE", str(summary.games)),
                ("NIE GESTARTET", str(summary.never_started)),
                ("FAVORITEN", str(summary.favorites)),
                ("DURCHGESPIELT", str(summary.completed)),
                ("ZUFALLSTIPP", self._unplayed_suggestion()),
            )
            self._draw_info_rows(panel, rows)
            return
        achievements = self.catalog.achievements()
        rows = tuple((title, "FREIGESCHALTET" if active else detail) for title, detail, active in achievements)
        for index, (label, value) in enumerate(rows):
            row = self.pg.Rect(panel.left + 36, panel.top + 24 + index * 62, panel.width - 72, 52)
            active = achievements[index][2]
            self.pg.draw.rect(self.screen, (15, 55, 55) if active else PANEL_ALT, row, border_radius=5)
            self.pg.draw.rect(self.screen, GREEN if active else GRID, row, 1, border_radius=5)
            title = self.font.render(self._t(label), True, GREEN if active else MUTED)
            detail = self.font_small.render(self._t(value), True, GREEN if active else MUTED)
            self.screen.blit(title, (row.left + 14, row.top + 5))
            self.screen.blit(detail, (row.right - detail.get_width() - 14, row.top + 12))

    def _draw_info_rows(
        self, panel: Any, rows: tuple[tuple[str, str], ...], row_step: int = 69, start_offset: int = 40
    ) -> None:
        for index, (label, value) in enumerate(rows):
            y = panel.top + start_offset + index * row_step
            title = self.font.render(self._t(label), True, TEXT)
            detail = self.font.render(self._t(self._ellipsize(self.font, self._t(value), 420)), True, BLUE_DARK)
            self.screen.blit(title, (panel.left + 42, y))
            self.screen.blit(detail, (panel.right - detail.get_width() - 42, y))

    def _drive_health_text(self) -> str:
        now = time.monotonic()
        if now < self._drive_health_refresh_at:
            return self._drive_health_cache
        mounted = [drive for drive in self.drives if drive.mountpoint]
        if not mounted:
            result = "NICHT BEREIT"
            self._drive_health_cache = result
            self._drive_health_refresh_at = now + 2.0
            return result
        free_values: list[int] = []
        for drive in mounted:
            try:
                usage = shutil.disk_usage(drive.mountpoint)
                free_values.append(round(usage.free / usage.total * 100))
            except (OSError, ZeroDivisionError):
                continue
        free = f" · MIN. {min(free_values)} % FREI" if free_values else ""
        result = f"{len(mounted)}/{len(self.drives)} BEREIT{free}"
        self._drive_health_cache = result
        self._drive_health_refresh_at = now + 2.0
        return result

    def _smart_health_text(self) -> str:
        if self.smart_busy:
            return "SMART WIRD AUSGELESEN …"
        if not self.smart_reports:
            return f"{self._drive_health_text()} · SMART N/V"
        warnings = [report for report in self.smart_reports if report.passed is False]
        errors = [report for report in self.smart_reports if report.error]
        if warnings:
            return f"SMART-WARNUNG · {warnings[0].summary}"
        if len(errors) == len(self.smart_reports):
            return f"{self._drive_health_text()} · SMART N/V"
        healthy = next(report for report in self.smart_reports if not report.error)
        return f"{healthy.model} · {healthy.summary}"

    def _most_played_title(self) -> str:
        records = list(self.catalog.data.get("games", {}).values())
        if not records:
            return "NOCH KEINE DATEN"
        record = max(records, key=lambda item: int(item.get("seconds", 0)))
        return str(record.get("title") or "UNBEKANNT")

    def _unplayed_suggestion(self) -> str:
        unplayed = [game for game in self.games if int(self.catalog.record(game).get("launches", 0)) == 0]
        return unplayed[int(time.time() // 86400) % len(unplayed)].title if unplayed else "ALLES MINDESTENS EINMAL GESTARTET"

    def _draw_bios_info(self, panel: Any) -> None:
        settings = self.config.get("emulator", {})
        root = (Path.home() / ".local" / "share" / "duckstation"
                if self.emulator and self.emulator.name == "duckstation"
                else novapsx_data_root(settings))
        directory = root / "bios"
        now = time.monotonic()
        cached = getattr(self, "_bios_info_cache", None)
        if cached is None or cached[0] != directory or now >= cached[1]:
            available = inspect_ps1_bios(directory)
            rows = []
            for region in ("PAL", "NTSC-U", "NTSC-J"):
                matches = [bios for bios in available if bios.region == region]
                detail = (" · ".join(bios.model for bios in matches)
                          if matches else "FEHLT ODER UNGÜLTIG")
                rows.append((region, detail))
            self._bios_info_cache = (directory, now + 5.0, tuple(rows))
        rows = list(self._bios_info_cache[2])
        rows.extend((
            ("BIOS-ORDNER", str(directory)),
            ("AKTIVER EMULATOR", self.emulator.description if self.emulator else "NICHT ERKANNT"),
            ("SPIELREGION", "WIRD AUS METADATEN ANGEZEIGT"),
            ("HINWEIS", "PAL-SPIELE KÖNNEN EIN PAL-BIOS BENÖTIGEN"),
        ))
        self._draw_info_rows(panel, tuple(rows), row_step=49, start_offset=25)

    def _draw_controller(self, width: int, height: int) -> None:
        heading = self.font_title.render(self._t("CONTROLLER"), True, BLUE_DARK)
        self.screen.blit(heading, (96, 65))
        panel = self.pg.Rect(96, 130, 768, 480)
        self._panel(panel)
        rows = []
        emulator = self.config["emulator"]
        for player, key in self._controller_layout_keys():
            layout = emulator.get(key, {})
            joystick = self.player_joysticks.get(player)
            name = joystick.get_name() if joystick else str(layout.get("device_name") or "Kein Gerät zugewiesen")
            status = "VERBUNDEN" if joystick else "NICHT VERBUNDEN"
            layout_status = "Layout aktiv" if layout.get("enabled") else "Layout fehlt"
            rows.append((f"SPIELER {player}", f"{status} · {layout_status} · {name}"))
        rows.extend((
            ("BLUETOOTH", "Controller suchen, koppeln und verbinden"),
            ("TASTENTEST", "Live-Anzeige für Buttons, Sticks und D-Pad"),
            ("MEHRSPIELER-CHECK", "Gerätezuordnung prüfen"),
        ))
        self._draw_option_rows(panel, tuple(rows), self.controller_selection, row_height=55, top_offset=12)
        rescue = self.font_small.render(self._t("Spieler 1: Select + Start beendet das Spiel · Notzugang: Bestätigen 2,5 s halten"), True, MUTED)
        self.screen.blit(rescue, rescue.get_rect(center=(panel.centerx, panel.bottom - 34)))

    def _draw_controller_test(self, width: int, height: int) -> None:
        heading = self.font_title.render(self._t("CONTROLLER-TASTENTEST"), True, BLUE_DARK)
        self.screen.blit(heading, (80, 60))
        panel = self.pg.Rect(100, 170, 760, 370)
        self._panel(panel)
        connected = self.font.render(self._t(f"{len(self.joysticks)} CONTROLLER VERBUNDEN"), True, GREEN if self.joysticks else RED)
        self.screen.blit(connected, connected.get_rect(center=(panel.centerx, panel.top + 55)))
        device = self.font_small.render(self._ellipsize(self.font_small, self.controller_test_device, 700), True, TEXT)
        self.screen.blit(device, device.get_rect(center=(panel.centerx, panel.top + 120)))
        event = self.font_large.render(self._ellipsize(self.font_large, self._t(self.controller_test_message), 700), True, BLUE_DARK)
        self.screen.blit(event, event.get_rect(center=panel.center))
        hint = self.font_small.render(self._t("Kreis 1,2 s halten oder Escape: Test beenden"), True, MUTED)
        self.screen.blit(hint, hint.get_rect(center=(panel.centerx, panel.bottom - 48)))

    def _draw_controller_check(self) -> None:
        heading = self.font_title.render(self._t("MEHRSPIELER-CHECK"), True, BLUE_DARK)
        self.screen.blit(heading, (80, 45))
        panel = self.pg.Rect(80, 125, 800, 490)
        self._panel(panel)
        def line(value: str, y: int, *, color: Any = TEXT, font: Any = None) -> None:
            font = font or self.font_small
            surface = font.render(self._ellipsize(font, value, panel.width - 56), True, color)
            self.screen.blit(surface, (panel.left + 28, y))
        line(self.controller_check_title, panel.top + 12, font=self.font)
        line(f"{self.controller_check_backend} · {self._t(str(self.controller_check_connected) + ' CONTROLLER VERBUNDEN')}", panel.top + 47)
        for i, (player, name, status, ok) in enumerate(self.controller_check_rows):
            y = panel.top + 82 + i * 70
            row = self.pg.Rect(panel.left + 18, y, panel.width - 36, 64)
            self.pg.draw.rect(self.screen, PANEL_ALT, row, border_radius=6)
            line(f"P{player} · {self._t(name) if name else self._t('Kein Gerät zugewiesen')}", y + 5, font=self.font)
            line(self._t(status), y + 34, color=GREEN if ok else MUTED)
        line(self.controller_check_summary, panel.top + 374)
        line(self._t("Nur Zuordnung geprüft, kein Spieltest."), panel.top + 404)
        line(self._t("Bestätigen: neu prüfen · Kreis: zurück"), panel.top + 446, color=MUTED)

    def _draw_controller_devices(self, width: int, height: int) -> None:
        heading = self.font_title.render(
            self._t(f"GERÄT FÜR SPIELER {self.controller_device_player}"), True, BLUE_DARK
        )
        self.screen.blit(heading, (int(width * 0.1), int(height * 0.09)))
        panel = self.pg.Rect(int(width * 0.1), int(height * 0.2), int(width * 0.8), int(height * 0.58))
        self._panel(panel)
        rows: list[tuple[str, str]] = []
        for index, joystick in enumerate(self.joysticks):
            guid = self._joystick_guid(joystick)
            rows.append((joystick.get_name(), f"Anschluss {index + 1} · GUID {guid[-8:].upper() or 'UNBEKANNT'}"))
        rows.append(("ZURÜCK", ""))
        self._draw_option_rows(panel, tuple(rows), self.controller_device_selection, row_height=62)

    def _draw_bluetooth(self, width: int, height: int) -> None:
        heading = self.font_title.render(self._t("BLUETOOTH-CONTROLLER"), True, BLUE_DARK)
        self.screen.blit(heading, (int(width * 0.1), int(height * 0.07)))
        panel = self.pg.Rect(int(width * 0.08), int(height * 0.17), int(width * 0.84), int(height * 0.65))
        self._panel(panel)
        if self.bluetooth_busy:
            message = self.font_large.render(self._t("SUCHE LÄUFT …"), True, BLUE_DARK)
            self.screen.blit(message, message.get_rect(center=(panel.centerx, panel.centery - 12)))
            hint = self.font_small.render(
                self._t("Controller jetzt in den Bluetooth-Pairing-Modus versetzen"), True, MUTED
            )
            self.screen.blit(hint, hint.get_rect(center=(panel.centerx, panel.centery + 42)))
            return

        rows: list[tuple[str, str]] = [("NEU SUCHEN", "12 Sekunden")]
        for device in self.bluetooth_devices:
            if device.connected:
                state = "VERBUNDEN"
            elif device.paired:
                state = "GEKOPPELT · Bestätigen zum Verbinden"
            else:
                state = "NEU · Bestätigen zum Koppeln"
            extras: list[str] = []
            if device.battery is not None:
                extras.append(f"AKKU {device.battery} %")
            if device.rssi is not None:
                quality = "STARK" if device.rssi >= -60 else ("MITTEL" if device.rssi >= -75 else "SCHWACH")
                extras.append(f"SIGNAL {quality}")
            if extras:
                state += " · " + " · ".join(extras)
            rows.append((self._ellipsize(self.font, device.name, 390), state))
        rows.append(("ZURÜCK", ""))
        top = panel.top + 14
        row_height = 54
        visible = max(1, (panel.height - 58) // row_height)
        start = max(0, min(self.bluetooth_selection - visible + 1, len(rows) - visible))
        for visual_index, (label, detail_text) in enumerate(rows[start : start + visible]):
            index = start + visual_index
            row = self.pg.Rect(panel.left + 28, top + visual_index * row_height, panel.width - 56, row_height - 5)
            selected = index == self.bluetooth_selection
            if selected:
                self.pg.draw.rect(self.screen, BLUE, row, border_radius=6)
            label_surface = self.font.render(self._t(label), True, WHITE if selected else TEXT)
            detail_surface = self.font_small.render(self._t(detail_text), True, WHITE if selected else MUTED)
            self.screen.blit(label_surface, (row.left + 14, row.centery - label_surface.get_height() // 2))
            self.screen.blit(detail_surface, (row.right - detail_surface.get_width() - 14, row.centery - detail_surface.get_height() // 2))
        hint = self.font_small.render(
            self._t("Nach dem Koppeln: Zurück → Spieler wählen → Layout einrichten"), True, MUTED
        )
        self.screen.blit(hint, hint.get_rect(center=(panel.centerx, panel.bottom - 24)))

    def _draw_controller_wizard(self, width: int, height: int) -> None:
        heading = self.font_title.render(
            self._t(f"PLAYSTATION-LAYOUT · SPIELER {self.controller_wizard_player}"), True, BLUE_DARK
        )
        self.screen.blit(heading, (int(width * 0.1), int(height * 0.09)))
        panel = self.pg.Rect(int(width * 0.1), int(height * 0.22), int(width * 0.8), int(height * 0.5))
        self._panel(panel)
        prompts = tuple(f"Taste für {label} drücken" for _, label in PLAYSTATION_BUTTON_STEPS)
        device = self.font_small.render(self._t(self.controller_wizard_device), True, GREEN)
        self.screen.blit(device, device.get_rect(center=(panel.centerx, panel.top + 55)))
        prompt = self.font_large.render(self._t(prompts[self.controller_wizard_step]), True, BLUE_DARK)
        self.screen.blit(prompt, prompt.get_rect(center=(panel.centerx, panel.centery - 16)))
        progress = self.font.render(self._t(f"Schritt {self.controller_wizard_step + 1} von {len(prompts)}"), True, MUTED)
        self.screen.blit(progress, progress.get_rect(center=(panel.centerx, panel.centery + 48)))
        hint = self.font_small.render(self._t("Nach letzter Taste automatisch gespeichert · Escape: abbrechen"), True, MUTED)
        self.screen.blit(hint, hint.get_rect(center=(panel.centerx, panel.bottom - 42)))

    def _draw_audio(self, width: int, height: int) -> None:
        heading = self.font_title.render(self._t("AUDIO"), True, BLUE_DARK)
        self.screen.blit(heading, (int(width * 0.1), int(height * 0.09)))
        panel = self.pg.Rect(int(width * 0.1), int(height * 0.2), int(width * 0.8), int(height * 0.58))
        self._panel(panel)
        output_label = AUDIO_OUTPUTS[self.audio_output_selection][0]
        music = self.config.get("menu_music", {})
        values = (
            ("AUDIOAUSGANG", output_label),
            ("MENÜMUSIK", "EIN" if music.get("enabled", True) else "AUS"),
            ("LAUTSTÄRKE", f"{int(music.get('volume', 65))} %"),
            ("ZURÜCK", ""),
        )
        self._draw_option_rows(panel, values, self.audio_selection)
        hint = self.font_small.render(self._t("Links/Rechts oder Bestätigen ändert den Wert"), True, MUTED)
        self.screen.blit(hint, hint.get_rect(center=(panel.centerx, panel.bottom - 28)))

    def _draw_menu_graphics(self, width: int, height: int) -> None:
        heading = self.font_title.render(self._t("MENÜ-GRAFIK"), True, BLUE_DARK)
        self.screen.blit(heading, (int(width * 0.1), int(height * 0.09)))
        panel = self.pg.Rect(int(width * 0.1), int(height * 0.2), int(width * 0.8), int(height * 0.58))
        self._panel(panel)
        display = self.config.get("display", {})
        values = (
            ("BILDSCHIRMMODUS", "VOLLBILD" if self.fullscreen else "FENSTER"),
            ("MENÜFILTER", "SCHARF" if display.get("menu_filter") == "sharp" else "GLATT"),
            ("ANIMATIONEN", "EIN" if display.get("animations", True) else "AUS"),
            ("SCANLINES", f"{int(display.get('scanlines', 0))} %"),
            ("SPIELSTART-INTRO", "EIN" if self.config.get("game_intro", {}).get("enabled", True) else "AUS"),
            ("ZURÜCK", ""),
        )
        self._draw_option_rows(panel, values, self.menu_graphics_selection)

    def _draw_game_graphics(self, width: int, height: int) -> None:
        heading = self.font_title.render(self._t("SPIELGRAFIK & LATENZ"), True, BLUE_DARK)
        self.screen.blit(heading, (int(width * 0.1), int(height * 0.09)))
        panel = self.pg.Rect(int(width * 0.1), int(height * 0.2), int(width * 0.8), int(height * 0.58))
        self._panel(panel)
        emulator = self.config.get("emulator", {})
        performance = self.config.get("performance", {})
        delay = int(self.config.get("input", {}).get("menu_repeat_delay_ms", 300))
        values = (
            ("SPIELFILTER", "GLATT" if emulator.get("video_smooth", False) else "SCHARF"),
            ("VSYNC", "EIN" if emulator.get("video_vsync", True) else "AUS"),
            ("GANZZAHLIGE SKALIERUNG", "EIN" if emulator.get("video_scale_integer", False) else "AUS"),
            ("CONTROLLER-LATENZ", "NIEDRIG" if emulator.get("low_latency", False) else "NORMAL"),
            ("MENÜ-WIEDERHOLUNG", f"{delay} ms"),
            ("PERFORMANCE-MODUS", "EIN" if performance.get("enabled", True) else "AUS"),
            (
                "SPIELAUSGABE",
                f"{int(performance.get('output_width', 1280))}×"
                f"{int(performance.get('output_height', 720))} / PAL 50 · NTSC 60 HZ",
            ),
            (
                "HARDWARE-TESTMODUS",
                "EIN" if performance.get("hardware_test_mode", False) else "AUS",
            ),
            ("ZURÜCK", ""),
        )
        self._draw_option_rows(panel, values, self.game_graphics_selection, row_height=45, top_offset=10)

    def _draw_option_rows(
        self,
        panel: Any,
        values: tuple[tuple[str, str], ...],
        selection: int,
        row_height: int = 62,
        top_offset: int = 18,
    ) -> None:
        top = panel.top + top_offset
        for index, (label, value) in enumerate(values):
            row = self.pg.Rect(panel.left + 32, top + index * row_height, panel.width - 64, row_height - 6)
            selected = selection == index
            self.pg.draw.rect(self.screen, PANEL_SELECTED if selected else PANEL_ALT, row, border_radius=7)
            self.pg.draw.rect(
                self.screen,
                BLUE_DARK if selected else GRID,
                row,
                2 if selected else 1,
                border_radius=7,
            )
            color = WHITE if selected else TEXT
            label_x = row.left + 16
            right_x = row.right - 16
            gap = 24
            rendered = self.font.render(self._t(label), True, color)
            # Descriptions are secondary information. Render them slightly
            # smaller and shorten them against the actual remaining space;
            # fixed columns caused long German labels to overlap before.
            detail_room = max(0, right_x - (label_x + rendered.get_width() + gap))
            detail_text = self._ellipsize(self.font_small, self._t(value), detail_room) if value else ""
            detail = self.font_small.render(self._t(detail_text), True, color if selected else BLUE_DARK)
            self.screen.blit(rendered, (label_x, row.centery - rendered.get_height() // 2))
            self.screen.blit(detail, (right_x - detail.get_width(), row.centery - detail.get_height() // 2))

    def _draw_power(self, width: int, height: int) -> None:
        heading = self.font_title.render(self._t("ENERGIE"), True, BLUE_DARK)
        self.screen.blit(heading, (int(width * 0.1), int(height * 0.09)))
        panel = self.pg.Rect(int(width * 0.1), int(height * 0.22), int(width * 0.8), int(height * 0.5))
        self._panel(panel)
        if self.state == "power_confirm":
            action = "NEUSTARTEN" if self.power_pending == "reboot" else "AUSSCHALTEN"
            warning = self.font_large.render(self._t(f"WIRKLICH {action}?"), True, RED)
            self.screen.blit(warning, warning.get_rect(center=(panel.centerx, panel.centery - 30)))
            hint = self.font.render(self._t("Bestätigen: Ja     Kreis/Escape: Zurück"), True, TEXT)
            self.screen.blit(hint, hint.get_rect(center=(panel.centerx, panel.centery + 45)))
            return
        options = ("NEUSTART", "SICHER AUSSCHALTEN", "ABBRECHEN")
        for index, label in enumerate(options):
            row = self.pg.Rect(panel.left + 32, panel.top + 36 + index * 82, panel.width - 64, 64)
            selected = self.power_selection == index
            if selected:
                self.pg.draw.rect(self.screen, BLUE, row, border_radius=6)
            rendered = self.font.render(self._t(label), True, WHITE if selected else TEXT)
            self.screen.blit(rendered, rendered.get_rect(center=row.center))

    def _draw_drive_rows(self, x: int, y: int) -> None:
        if not self.drives:
            message = self.font.render(self._t("SSD: NICHT ERKANNT"), True, RED)
            self.screen.blit(message, (x, y))
            return
        for index, drive in enumerate(self.drives[:4]):
            state = "BEREIT" if drive.mountpoint else "NICHT EINGEHÄNGT"
            color = GREEN if drive.mountpoint else RED
            rendered = self.font.render(
                self._t(f"SSD {index + 1}: {drive.display_name} · {drive.fstype.upper()} · {state}"), True, color
            )
            self.screen.blit(rendered, (x, y + index * 38))

    def _draw_footer(self, width: int, height: int) -> None:
        drive_ready = sum(1 for drive in self.drives if drive.mountpoint)
        left_text = f"SSD {drive_ready}/{len(self.drives)}"
        left = self.font_small.render(self._t(left_text), True, MUTED)
        left_bg = self.pg.Rect(18, height - 38, left.get_width() + 20, 26)
        self.pg.draw.rect(self.screen, PANEL, left_bg, border_radius=5)
        self.pg.draw.rect(self.screen, GRID, left_bg, 1, border_radius=5)
        self.screen.blit(left, (left_bg.left + 10, left_bg.top + 4))
        if self.state == "home":
            hint = self.font_small.render(self._t("START: SYSTEM"), True, BLUE_DARK)
            hint_bg = self.pg.Rect(0, height - 38, hint.get_width() + 20, 26)
            hint_bg.centerx = width // 2
            self.pg.draw.rect(self.screen, PANEL, hint_bg, border_radius=5)
            self.pg.draw.rect(self.screen, GRID, hint_bg, 1, border_radius=5)
            self.screen.blit(hint, (hint_bg.left + 10, hint_bg.top + 4))
        message = self.error or self.status
        if self.error or self.busy or not self.drives or self.state.startswith("memory"):
            message = self._ellipsize(self.font_small, self._t(message), 500)
            color = RED if self.error else MUTED
            right = self.font_small.render(self._t(message), True, color)
            right_bg = self.pg.Rect(width - right.get_width() - 38, height - 38, right.get_width() + 20, 26)
            self.pg.draw.rect(self.screen, PANEL, right_bg, border_radius=5)
            self.pg.draw.rect(self.screen, GRID, right_bg, 1, border_radius=5)
            self.screen.blit(right, (right_bg.left + 10, right_bg.top + 4))

