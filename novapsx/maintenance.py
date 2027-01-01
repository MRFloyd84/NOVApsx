# SPDX-License-Identifier: GPL-3.0-only
"""Read-only maintenance snapshots and local per-game compatibility records."""
from __future__ import annotations

import math
import os
import platform
import re
import subprocess
import time
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path

from . import __version__, graphics
from .catalog import game_key
from .health import read_system_health
from .launcher import detect_emulator, LaunchError
from .storage import atomic_write

STATUSES = ("AUTO", "UNGETESTET", "FUNKTIONIERT", "AUFFÄLLIG", "NICHT SPIELBAR")
ISSUES = ("KEINE", "BILD", "TON", "CONTROLLER", "SPEICHERN", "ABSTURZ", "SONSTIGES")
PRESETS = {
    "ORIGINALGETREU": dict(nova_graphics_enabled=False, internal_resolution="native", widescreen=False, video_smooth=False,
                          video_vsync=True, low_latency=False, runahead_frames=0, frameskip=0, shader="none"),
    "NIEDRIGE LATENZ": dict(nova_graphics_enabled=False, internal_resolution="native", widescreen=False, video_smooth=False,
                            video_vsync=True, low_latency=True, runahead_frames=0, frameskip=0, shader="none"),
    "GRAFIK 2X": dict(nova_graphics_enabled=False, internal_resolution="2x", widescreen=False, video_smooth=False,
                     video_vsync=True, low_latency=False, runahead_frames=0, frameskip=0, shader="none"),
}
PROFILE_KEYS = ("internal_resolution", "widescreen", "video_smooth", "video_vsync",
                "low_latency", "runahead_frames", "frameskip", "shader", "ps1_region",
                "output_width", "output_height", "output_refresh_hz")
METRICS = ("average_cpu_percent", "peak_rss_mb", "peak_temperature_c", "fps", "frame_ms",
           "audio_error_count", "emulator_prepare_seconds", "menu_restore_seconds", "sample_count")
ARCHIVE = re.compile(r"novapsx-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.tar\.gz\Z")


def save_compatibility(catalog, game, *, status=None, issue=None, note=None, preset=None):
    """Update only a game's selected fields, restoring in-memory state on failure."""
    if status is not None and status not in STATUSES:
        raise ValueError("Invalid compatibility status")
    if issue is not None and issue not in ISSUES:
        raise ValueError("Invalid issue")
    if preset is not None and preset not in PRESETS:
        raise ValueError("Invalid preset")
    record = catalog.record(game)
    original = deepcopy(record)
    try:
        info = record.setdefault("compatibility", {})
        if status is not None:
            info["status"] = status
        if issue is not None:
            info["issue"] = issue
        if note is not None:
            info["note"] = "".join(c for c in str(note) if c.isprintable())[:240]
        if preset is not None:
            record.setdefault("profile", {}).update(PRESETS[preset])
        catalog.save()
    except Exception:
        record.clear()
        record.update(original)
        raise


def session_settings(emulator, settings):
    result = {key: settings[key] for key in PROFILE_KEYS
              if key in settings and isinstance(settings[key], (str, bool, int, float))}
    if graphics.enabled(settings):
        result.update(graphics.values(settings))
    result["backend"] = emulator.name
    core = getattr(emulator, "core_path", None)
    result["core"] = Path(core).name if isinstance(core, (str, Path)) else None
    return result


def numeric(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) else None


def compatibility_assessment(catalog, game):
    """Derive a conservative local rating from retained, completed sessions.

    Prefer measured emulator runtime; never count interrupted sessions as a
    crash. A known profile change starts a separate evidence group. Missing
    instrumentation is not an error and reported FPS alone is not proof of
    game speed (PAL and naturally lower game frame rates are valid).
    """
    key = game_key(game)
    entries = [entry for entry in catalog.data.get("sessions", [])
               if isinstance(entry, dict) and entry.get("game_key") == key
               and entry.get("status") == "finished"]
    def settings(entry):
        info = entry.get("performance", {}).get("launch_settings")
        return info if isinstance(info, dict) and info else None

    known = next((settings(e) for e in reversed(entries) if settings(e) is not None), None)
    if known is not None:
        # Keep a latest unprofiled failure visible, but do not use unknown or
        # differently configured sessions as positive evidence for this profile.
        entries = [e for e in entries if settings(e) == known or settings(e) is None]
    successes = 0
    seconds = 0.0
    outcomes = []
    warning_flags = []
    for entry in entries:
        perf = entry.get("performance", {})
        code = numeric(entry.get("exit_code"))
        emulator_code = numeric(perf.get("emulator_exit_code"))
        bad = ((code is not None and code != 0) or
               (emulator_code is not None and emulator_code != 0) or
               perf.get("returned_to_menu") is False or perf.get("emulator_group_cleaned") is False)
        duration = numeric(perf.get("runtime_seconds"))
        if duration is None:
            duration = numeric(entry.get("seconds"))
        if bad:
            outcomes.append("failure")
        elif code == 0 and duration is not None and duration >= 60 and (known is None or settings(entry) == known):
            successes += 1
            seconds += duration
            outcomes.append("success")
        audio = numeric(perf.get("audio_error_count"))
        temperature = numeric(perf.get("peak_temperature_c"))
        warning_flags.append(bool((audio is not None and audio > 0) or
                                  (temperature is not None and temperature >= 80) or
                                  (perf.get("throttled_after") is True and perf.get("throttled_before") is not True) or
                                  perf.get("quick_state_warning")))
    recent_failures = outcomes[-3:].count("failure")
    warnings = warning_flags[-5:].count(True)
    if recent_failures >= 2:
        status = "PROBLEMATISCH"
    elif recent_failures or warnings >= 2:
        status = "AUFFÄLLIG"
    elif successes >= 5 and seconds >= 3600:
        status = "STABIL"
    elif successes >= 2 and seconds >= 900:
        status = "FUNKTIONIERT"
    elif entries:
        status = "IN ERPROBUNG"
    else:
        status = "UNGETESTET"
    return {"status": status, "successes": successes, "seconds": int(seconds),
            "recent_failures": recent_failures, "recent_warnings": warnings,
            "profile_known": known is not None}


def compatibility_display(record, assessment):
    """Manual observations survive; never hide a recent automatic warning."""
    info = record.get("compatibility", {})
    if not isinstance(info, dict):
        info = {}
    manual = info.get("status", "AUTO")
    auto = assessment["status"]
    if manual == "NICHT SPIELBAR":
        return manual, "MANUELL"
    if auto == "PROBLEMATISCH":
        return auto, "AUTO"
    if manual == "AUFFÄLLIG" or info.get("issue") in ISSUES[1:]:
        return "AUFFÄLLIG", "MANUELL"
    if auto in {"AUFFÄLLIG", "STABIL"}:
        return auto, "AUTO"
    if manual in {"UNGETESTET", "FUNKTIONIERT"}:
        return manual, "MANUELL"
    return auto, "AUTO"


def game_sessions(catalog, game, limit=20):
    """Newest completed sessions, not menu launch attempts or running entries."""
    key = game_key(game)
    out = []
    for entry in reversed(catalog.data.get("sessions", [])):
        if not isinstance(entry, dict) or entry.get("game_key") != key or entry.get("status") != "finished":
            continue
        perf = entry.get("performance")
        if not isinstance(perf, dict):
            perf = {}
        out.append({"started": numeric(entry.get("started")), "seconds": numeric(entry.get("seconds")),
                    "exit_code": numeric(entry.get("exit_code")), "settings": perf.get("launch_settings", {}),
                    **{metric: numeric(perf.get(metric)) for metric in METRICS}})
        if len(out) >= limit:
            break
    return out


def _unit(name, runner):
    properties = ("LoadState", "ActiveState", "Result", "ExecMainExitTimestamp")
    command = ["systemctl", "show", "--no-pager", *["-p" + key for key in properties], name]
    try:
        result = runner(command, capture_output=True, text=True, timeout=2, check=False)
        return {key: value for line in result.stdout.splitlines()
                for key, sep, value in [line.partition("=")] if sep and key in properties}
    except (OSError, subprocess.TimeoutExpired):
        return {}


def backup_archives(drives, now=None):
    """Inspect only mounted-drive backup directories. Never mount or write."""
    newest = None
    count = 0
    complete = True
    targets = 0
    now = time.time() if now is None else now
    for drive in drives:
        if not drive.mountpoint or not os.path.ismount(drive.mountpoint):
            continue
        root = Path(drive.mountpoint) / "NovaPSX-Backups"
        if root.is_symlink() or not root.is_dir():
            continue
        targets += 1
        try:
            with os.scandir(root) as entries:
                for index, entry in enumerate(entries):
                    if index >= 5000:
                        complete = False
                        break
                    if ARCHIVE.fullmatch(entry.name) and entry.is_file(follow_symlinks=False):
                        size = entry.stat(follow_symlinks=False)
                        if size.st_size > 0:
                            count += 1
                            newest = size.st_mtime if newest is None else max(newest, size.st_mtime)
        except OSError:
            complete = False
    return {"mounted_targets": targets, "archive_count": count, "scan_complete": complete,
            "latest_epoch": newest, "age_hours": round(max(0, now-newest)/3600, 1) if newest is not None else None}


def collect_snapshot(drives, controller_count, settings=None, *, runner=subprocess.run, health_reader=read_system_health):
    available = {}
    for backend in ("retroarch", "duckstation"):
        try:
            available[backend] = detect_emulator({**(settings or {}), "backend": backend, "command": []}).name == backend
        except (LaunchError, OSError):
            available[backend] = False
    health = asdict(health_reader())
    backups = backup_archives(drives)
    services = {name: _unit(name, runner) for name in
                ("novapsx.service", "novapsx-backup.service", "novapsx-backup.timer")}
    # No raw journal, usernames, game titles, UUIDs, addresses, tokens or paths.
    return {"version": __version__, "kernel": platform.release(), "architecture": platform.machine(),
            "health": health, "controller_count": int(controller_count),
            "mounted_drives": sum(bool(d.mountpoint) for d in drives),
            "retroarch_available": available["retroarch"],
            "duckstation_available": available["duckstation"],
            "services": services, "backups": backups}


def export_snapshot(data_root, snapshot):
    import json
    target = data_root / "diagnostics" / "maintenance-latest.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, (json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n").encode())
    return target

