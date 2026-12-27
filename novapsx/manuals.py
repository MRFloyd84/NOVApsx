# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import hashlib
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .games import Game


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
MANUAL_EXTENSIONS = IMAGE_EXTENSIONS | {".pdf"}


@dataclass(frozen=True)
class ManualDocument:
    path: Path
    pages: int


def find_manual(game: Game) -> Path | None:
    """Find a game manual without depending on a single folder convention."""
    stem = game.path.stem
    candidates: list[Path] = []
    for suffix in (".pdf", ".png", ".jpg", ".jpeg", ".webp"):
        candidates.extend(
            (
                game.path.with_suffix(suffix),
                game.path.parent / f"{stem} - Manual{suffix}",
                game.path.parent / f"manual{suffix}",
                game.path.parent / "manuals" / f"{stem}{suffix}",
                game.path.parent / "manuals" / f"{stem} - Manual{suffix}",
            )
        )
    direct = next((path for path in candidates if path.is_file()), None)
    if direct is not None:
        return direct
    normalized = re.sub(r"\s*\([^)]*\)|\s*\[[^]]*\]", "", stem).strip().casefold()
    for directory in (game.path.parent / "manuals", game.path.parent / "media" / "manuals"):
        try:
            for path in directory.iterdir():
                if (
                    path.is_file()
                    and path.suffix.casefold() in MANUAL_EXTENSIONS
                    and normalized
                    and normalized in path.stem.casefold()
                ):
                    return path
        except OSError:
            continue
    return None


def open_manual(path: Path) -> ManualDocument:
    if not path.is_file() or path.suffix.casefold() not in MANUAL_EXTENSIONS:
        raise RuntimeError("Das Handbuch ist nicht verfügbar.")
    if path.suffix.casefold() in IMAGE_EXTENSIONS:
        return ManualDocument(path, 1)
    try:
        result = subprocess.run(
            ["pdfinfo", str(path)], capture_output=True, text=True, check=True, timeout=8
        )
    except FileNotFoundError as exc:
        raise RuntimeError("PDF-Unterstützung fehlt (Paket poppler-utils).") from exc
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Das PDF-Handbuch konnte nicht gelesen werden: {exc}") from exc
    match = re.search(r"^Pages:\s*(\d+)\s*$", result.stdout, re.MULTILINE | re.IGNORECASE)
    if match is None:
        raise RuntimeError("Die Seitenzahl des Handbuchs ist unbekannt.")
    return ManualDocument(path, max(1, int(match.group(1))))


def render_manual_page(document: ManualDocument, page: int, cache_root: Path) -> Path:
    page = max(0, min(document.pages - 1, page))
    if document.path.suffix.casefold() in IMAGE_EXTENSIONS:
        return document.path
    signature = f"{document.path.resolve()}:{document.path.stat().st_mtime_ns}"
    key = hashlib.sha256(signature.encode("utf-8")).hexdigest()[:20]
    target_dir = cache_root / key
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"page-{page + 1}.png"
    if target.is_file():
        return target
    prefix = target.with_suffix("")
    try:
        subprocess.run(
            [
                "pdftoppm", "-f", str(page + 1), "-l", str(page + 1),
                "-singlefile", "-scale-to-x", "1500", "-scale-to-y", "-1",
                "-png", str(document.path), str(prefix),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("PDF-Unterstützung fehlt (Paket poppler-utils).") from exc
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"Handbuchseite konnte nicht gerendert werden: {exc}") from exc
    if not target.is_file():
        raise RuntimeError("Handbuchseite wurde nicht erzeugt.")
    return target
