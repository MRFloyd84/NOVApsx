# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import argparse
import os
from pathlib import Path

from .config import USER_CONFIG_PATH, load_config


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="NovaPSX console shell")
    parser.add_argument("--setup", action="store_true", help="reopen the first-run guide")
    parser.add_argument("--windowed", action="store_true", help="open in a desktop window")
    parser.add_argument("--screenshot", type=Path, help="render the home screen and quit")
    parser.add_argument("--config", type=Path, help="alternative configuration file")
    parser.add_argument(
        "--performance-test",
        action="store_true",
        help="record a buffered Raspberry Pi gameplay trace for the next sessions",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.screenshot:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    try:
        import pygame
    except ImportError:
        print("NovaPSX benötigt pygame. Siehe README.md für die Installation.")
        return 2

    from .ui import NovaPSXApp

    try:
        config = load_config(args.config)
    except RuntimeError as exc:
        print(exc)
        return 2
    if args.performance_test:
        config.setdefault("performance", {})["hardware_test_mode"] = True
    app = NovaPSXApp(
        pygame,
        config,
        force_windowed=args.windowed,
        config_path=args.config or USER_CONFIG_PATH,
    )
    if args.setup:
        app._open_setup()
    if args.screenshot:
        app.save_screenshot(args.screenshot)
        return 0
    return app.run()
