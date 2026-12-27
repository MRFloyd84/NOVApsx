# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


DEFAULT_EXTENSIONS = {".chd", ".cue", ".iso", ".img", ".pbp", ".m3u"}
_TRAILING_TAGS = re.compile(r"(?:\s*[\[(][^\])]+[\])])+$")
_FORMAT_PRIORITY = {
    ".m3u": 0,
    ".chd": 1,
    ".pbp": 2,
    ".cue": 3,
    ".iso": 4,
    ".img": 5,
}


@dataclass(frozen=True)
class Game:
    title: str
    path: Path
    extension: str
    drive_name: str


def library_scan_required(
    *,
    force: bool,
    scan_complete: bool,
    previous_roots: tuple[tuple[str, str], ...],
    current_roots: tuple[tuple[str, str], ...],
    previous_scan_at: float,
    now: float,
    rescan_seconds: float,
) -> bool:
    """Decide whether a cheap drive poll also needs an expensive file walk."""
    return (
        force
        or not scan_complete
        or current_roots != previous_roots
        or now - previous_scan_at >= max(0.0, rescan_seconds)
    )


def clean_title(path: Path) -> str:
    name = path.stem.replace("_", " ").strip()
    name = _TRAILING_TAGS.sub("", name).strip()
    return re.sub(r"\s+", " ", name) or path.stem


def scan_games(
    roots: Iterable[tuple[Path, str]], extensions: Iterable[str] = DEFAULT_EXTENSIONS
) -> list[Game]:
    """Scan game roots with one inexpensive directory walk per root.

    ``Path.rglob`` followed by ``is_file`` and ``resolve`` caused several
    filesystem lookups for every entry on large USB libraries.  ``scandir``
    can reuse the directory metadata supplied by the kernel.  Hidden folders
    (trash, downloader staging data, metadata caches) and directory symlinks
    are deliberately skipped as they cannot contain launch entries NovaPSX
    should expose and may otherwise create very large or cyclic scans.
    """
    allowed = {ext.casefold() if ext.startswith(".") else f".{ext.casefold()}" for ext in extensions}
    games: list[Game] = []
    seen: set[str] = set()
    for root, drive_name in roots:
        if not root.is_dir():
            continue
        pending = [root]
        while pending:
            directory = pending.pop()
            try:
                candidates = os.scandir(directory)
            except OSError:
                continue
            with candidates:
                for entry in candidates:
                    if entry.name.startswith("."):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(Path(entry.path))
                            continue
                        is_symlink = entry.is_symlink()
                        if not entry.is_file(follow_symlinks=is_symlink):
                            continue
                    except OSError:
                        continue
                    path = Path(entry.path)
                    extension = path.suffix.casefold()
                    if extension not in allowed:
                        continue
                    identity = os.path.normcase(
                        os.path.realpath(entry.path) if is_symlink else os.path.abspath(entry.path)
                    )
                    if identity in seen:
                        continue
                    seen.add(identity)
                    games.append(
                        Game(
                            title=clean_title(path),
                            path=path,
                            extension=extension,
                            drive_name=drive_name,
                        )
                    )
    return sorted(games, key=lambda game: (game.title.casefold(), str(game.path).casefold()))


def collapse_game_variants(games: Iterable[Game]) -> list[Game]:
    """Return one dependable launcher entry for identical displayed titles.

    No files are changed. M3U/CHD/PBP are preferred over raw image formats,
    which removes duplicate CUE/PBP rows while keeping all original games in
    the scanner for disc discovery and catalog access.
    """
    groups: dict[str, list[Game]] = {}
    for game in games:
        groups.setdefault(game.title.casefold(), []).append(game)
    selected = [
        min(
            variants,
            key=lambda game: (
                _FORMAT_PRIORITY.get(game.extension.casefold(), 99),
                str(game.path).casefold(),
            ),
        )
        for variants in groups.values()
    ]
    return sorted(selected, key=lambda game: (game.title.casefold(), str(game.path).casefold()))
