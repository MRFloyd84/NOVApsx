# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from .games import Game


@lru_cache(maxsize=24)
def _read_gamelist(path: str, modified_ns: int) -> dict[str, dict[str, str]]:
    del modified_ns
    result: dict[str, dict[str, str]] = {}
    try:
        source = Path(path)
        if source.stat().st_size > 16 * 1024 * 1024:
            return result
        raw = source.read_bytes()
        if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
            return result
        root = ET.fromstring(raw)
    except (OSError, ET.ParseError):
        return result
    for node in root.findall("game"):
        raw_path = (node.findtext("path") or "").strip()
        if not raw_path:
            continue
        values = {tag: (node.findtext(tag) or "").strip() for tag in ("name", "releasedate", "developer", "publisher", "genre", "players", "image", "desc")}
        # Paths identify entries; duplicate basenames in subfolders do not.
        entry = Path(path).parent / raw_path.replace("\\", "/")
        result[str(entry.absolute())] = values
    return result


def batocera_metadata(game: Game) -> dict[str, Any]:
    for directory in (game.path.parent, *list(game.path.parents)[1:4]):
        gamelist = directory / "gamelist.xml"
        try:
            modified = gamelist.stat().st_mtime_ns
        except OSError:
            continue
        entries = _read_gamelist(str(gamelist), modified)
        values = entries.get(str(game.path.absolute()))
        if not values:
            continue
        released = values.get("releasedate", "")[:8]
        release_date = ""
        year = 0
        if len(released) == 8 and released.isdigit():
            candidate_year = int(released[:4])
            if 1994 <= candidate_year <= 2100:
                year = candidate_year
                try:
                    release_date = datetime.strptime(released, '%Y%m%d').strftime('%Y-%m-%d')
                except ValueError:
                    pass  # Some gamelists encode an unknown day/month as zero.
        players_raw = values.get("players", "").split("-")[-1]
        try:
            players = max(1, min(8, int(players_raw)))
        except ValueError:
            players = 0
        image_path = ""
        raw_image = values.get("image", "")
        if raw_image:
            candidate = (directory / raw_image.replace("\\", "/"))
            try:
                if candidate.resolve().is_relative_to(directory.resolve()) and candidate.is_file() and not candidate.is_symlink():
                    image_path = str(candidate.resolve())
            except OSError:
                pass
        return {
            "title": values.get("name") or game.title,
            "year": year,
            "release_date": release_date,
            "developer": values.get("developer", ""),
            "publisher": values.get("publisher", ""),
            "description": values.get("desc", "")[:8000],
            "genre": values.get("genre") or "Unbekannt",
            "players": players,
            "image": values.get("image", ""),
            "image_path": image_path,
        }
    return {}
