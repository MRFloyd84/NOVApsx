# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

from pathlib import Path

from .config import load_config
from .launcher import (
    LaunchError,
    detect_emulator,
    prepare_duckstation_runtime,
    prepare_runtime_config,
    novapsx_data_root,
)

from .ps1 import inspect_ps1_bios


def main() -> int:
    config = load_config()
    try:
        emulator = detect_emulator(config["emulator"])
        if emulator.name == "duckstation":
            data_root = prepare_duckstation_runtime(config["emulator"])
            runtime = None
            save_root = data_root / "memcards"
        else:
            runtime = prepare_runtime_config(config["emulator"])
            data_root = novapsx_data_root(config["emulator"])
            save_root = data_root / "saves"
    except (LaunchError, RuntimeError) as exc:
        print(f"ERROR: {exc}")
        return 1
    print(f"Frontend: {emulator.frontend or 'custom'}")
    print(f"Core: {emulator.core_path or 'not required'}")
    print(f"Profile: {emulator.description}")
    print(f"Configuration: {runtime or 'DuckStation settings'}")
    print(f"BIOS directory: {data_root / 'bios'}")
    print(f"Save directory: {save_root}")
    available = inspect_ps1_bios(data_root / "bios")
    for region in ("PAL", "NTSC-U", "NTSC-J"):
        matches = [bios for bios in available if bios.region == region]
        detail = ", ".join(f"{bios.model} ({bios.path.name})" for bios in matches) if matches else "MISSING / INVALID"
        print(f"BIOS {region}: {detail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
