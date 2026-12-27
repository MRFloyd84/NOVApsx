# SPDX-License-Identifier: GPL-3.0-only
"""Resolve built-in public branding without modifying the user's media."""
from pathlib import Path
import os

PUBLIC_FILES = {"intro.mp4", "game_intro.mp4", "novapsx_logo.png", "menu_music.mp3"}


def public_asset(name: str, project: Path) -> Path:
    if name not in PUBLIC_FILES:
        raise ValueError("Unknown public branding asset")
    installed = os.environ.get("NOVAPSX_INSTALL_ROOT")
    root = Path(installed) if installed else project
    return root / "branding" / name


def media_with_fallback(raw: str, project: Path, default_name: str) -> Path:
    path = Path(raw).expanduser()
    if path.is_absolute():
        return path  # Explicit custom path: never silently replace it.
    chosen = project / path
    if path == Path("media") / default_name and not chosen.is_file():
        fallback = public_asset(default_name, project)
        if fallback.is_file():
            return fallback
    return chosen
