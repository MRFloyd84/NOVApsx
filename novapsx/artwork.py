# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import re
import hashlib
import tempfile
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

from . import __version__
from .games import Game
from .metadata import batocera_metadata


IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")
_KNOWN_REGION = re.compile(r"\((Europe|USA|Japan|Germany|France|Spain|Italy|World)\)", re.I)


def cover_title_candidates(game: Game) -> tuple[str, ...]:
    """Build a small ordered set of likely Libretro box-art names."""
    values: list[str] = []

    def add(value: str) -> None:
        cleaned = re.sub(r"^[\s._=+\-]+|[\s._=+\-]+$", "", value).strip()
        if cleaned and cleaned.casefold() not in {item.casefold() for item in values}:
            values.append(cleaned)

    add(game.path.stem)
    add(game.title)
    if not any(_KNOWN_REGION.search(value) for value in values):
        add(f"{game.title} (Europe)")
        add(f"{game.title} (USA)")
    return tuple(values)



def cache_cover_path(game: Game, cache_root: Path) -> Path:
    identity=hashlib.sha256(str(game.path.absolute()).encode('utf-8')).hexdigest()[:24]
    return cache_root/f'{identity}.png'

def find_cover(game: Game, cache_root: Path | None = None) -> Path | None:
    """Find local artwork without modifying or depending on the game drive."""
    candidates: list[Path] = []
    local=batocera_metadata(game).get('image_path')
    if local:candidates.append(Path(local))
    for extension in IMAGE_EXTENSIONS:
        candidates.extend(
            (
                game.path.with_suffix(extension),
                game.path.parent / "images" / f"{game.path.stem}{extension}",
                game.path.parent / "covers" / f"{game.path.stem}{extension}",
            )
        )
    if cache_root is not None:
        candidates.append(cache_cover_path(game,cache_root))
        candidates.extend(cache_root/f"{game.path.stem}{extension}" for extension in IMAGE_EXTENSIONS)
    for candidate in candidates:
        try:
            if candidate.is_file() and not candidate.is_symlink():
                return candidate
        except OSError:
            continue
    return None


def fetch_libretro_cover(game: Game, cache_root: Path, timeout: int = 8, *, extra_titles=()) -> Path | None:
    """Fetch one missing cover on demand from Libretro's public thumbnail set."""
    existing = find_cover(game, cache_root)
    if existing is not None:
        return existing
    cache_root.mkdir(parents=True, exist_ok=True)
    target = cache_cover_path(game, cache_root)
    temporary = None
    deadline = time.monotonic() + max(1, timeout)
    titles=tuple(dict.fromkeys((*extra_titles,*cover_title_candidates(game))))
    for title in titles:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        remote_filename = f"{title}.png"
        url = (
            "https://raw.githubusercontent.com/libretro-thumbnails/"
            "Sony_-_PlayStation/master/Named_Boxarts/" + quote(remote_filename, safe="")
        )
        request = Request(url, headers={"User-Agent": f"NovaPSX/{__version__}"})
        try:
            with urlopen(request, timeout=max(1.0, min(4.0, remaining))) as response:
                payload = response.read(8 * 1024 * 1024 + 1)
            if len(payload) > 8 * 1024 * 1024 or not payload.startswith(b"\x89PNG\r\n\x1a\n"):
                continue
            with tempfile.NamedTemporaryFile(dir=cache_root,delete=False) as file:
                temporary=Path(file.name)
                file.write(payload);file.flush()
            temporary.replace(target)
            temporary=None
            return target
        except (OSError, ValueError):
            continue
    try:
        if temporary is not None:temporary.unlink(missing_ok=True)
    except OSError:
        pass
    return None
