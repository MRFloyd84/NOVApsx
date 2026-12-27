# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from .storage import atomic_write
from typing import Any

from .i18n import normalize_language
from .ps1 import normalize_controller_type, normalize_memory_card_mode


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "novapsx.json"
USER_CONFIG_PATH = Path.home() / ".config" / "novapsx" / "config.json"


def _merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _merge(result[key], value)
        else:
            result[key] = value
    return result


def migrate_config(config: dict[str, Any]) -> dict[str, Any]:
    """Migrate legacy PS1 settings in memory without discarding unknown keys."""
    migrated = deepcopy(config)
    # An existing pre-wizard profile is an established installation.
    # Do not force setup or rewrite working controller/save settings on update.
    if "setup" not in migrated:
        migrated["setup"] = {"completed": True, "version": 1}
    migrated["language"] = normalize_language(migrated.get("language", "de"))
    source_version = int(migrated.get("config_version", 1) or 1)
    performance = migrated.get("performance")
    if source_version < 3 and isinstance(performance, dict):
        # 1080p/60 was the old global default. Move that untouched default to
        # the Pi-safe 720p baseline; unusual/custom output modes are retained.
        if (
            int(performance.get("output_width", 1920) or 1920) == 1920
            and int(performance.get("output_height", 1080) or 1080) == 1080
        ):
            performance["output_width"] = 1280
            performance["output_height"] = 720
    emulator = migrated.get("emulator")
    if not isinstance(emulator, dict):
        migrated["config_version"] = max(3, source_version)
        return migrated
    if source_version < 3 and emulator.get("live_performance") is True:
        # This was enabled by default before v0.21. Users can still enable it
        # globally or per game, but it should not burden every normal launch.
        emulator["live_performance"] = False
    if "controller_type_p1" not in emulator and "controller_type" in emulator:
        emulator["controller_type_p1"] = normalize_controller_type(emulator["controller_type"])
    for player in range(1, 5):
        key = f"controller_type_p{player}"
        if key in emulator:
            emulator[key] = normalize_controller_type(emulator[key])
    if "memory_card_1" in emulator:
        emulator["memory_card_1"] = normalize_memory_card_mode(emulator["memory_card_1"], slot=1)
    if "memory_card_2" in emulator:
        emulator["memory_card_2"] = normalize_memory_card_mode(emulator["memory_card_2"], slot=2)
    migrated["config_version"] = max(3, source_version)
    return migrated


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    with DEFAULT_CONFIG_PATH.open("r", encoding="utf-8") as handle:
        defaults = json.load(handle)

    selected = config_path or USER_CONFIG_PATH
    if not selected.exists():
        selected.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(selected, (json.dumps(defaults, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        return defaults

    try:
        with selected.open("r", encoding="utf-8") as handle:
            user = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Konfiguration kann nicht gelesen werden: {exc}") from exc
    return _merge(defaults, migrate_config(user))


def save_config(config: dict[str, Any], config_path: Path | None = None) -> Path:
    target = config_path or USER_CONFIG_PATH
    try:
        atomic_write(target, (json.dumps(config, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    except OSError as exc:
        raise RuntimeError(f"Konfiguration kann nicht gespeichert werden: {exc}") from exc
    return target
