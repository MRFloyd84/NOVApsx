# SPDX-License-Identifier: GPL-3.0-only
"""Safe, one-way transfer of original PS1 Memory Card 1 into NOVA Graphics.

No state conversion or automatic two-way synchronization. Use raw PS1 card
images only. The caller serializes mutations with the native emulator lock.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .card_safety import card_payload
from .graphics import save_identity
from .memorycards import MemoryCardError, validate_memory_card
from .storage import atomic_write


class CardImportError(RuntimeError):
    pass


@dataclass(frozen=True)
class CardImportPlan:
    status: str
    source: Path | None
    target: Path
    source_sha: str | None = None
    target_sha: str | None = None
    source_blocks: int = 0
    target_blocks: int = 0
    detail: str = ""


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def target_path(root: Path, game: Path) -> Path:
    return root / "saves" / "NOVA-Graphics" / save_identity(game) / (game.stem + ".srm")


def marker_path(root: Path, game: Path) -> Path:
    return root / "nova-graphics-card-imports" / (save_identity(game) + ".json")


def unambiguous_game(game: Path, library_paths: Iterable[Path]) -> bool:
    """Never infer ownership from a filename shared by different game paths."""
    resolved = game.resolve()
    return all(p.stem.casefold() != game.stem.casefold() or p.resolve() == resolved
               for p in library_paths)


def _safe_path(root: Path, path: Path) -> None:
    try:
        relative = path.relative_to(root)
    except ValueError as exc:
        raise CardImportError("Kartenpfad außerhalb des NOVApsx-Datenordners.") from exc
    check = root
    for part in relative.parts:
        check = check / part
        if check.is_symlink():
            raise CardImportError("Memory-Card-Symlink: Übernahme nicht zulässig.")
    if path.exists() and not path.is_file():
        raise CardImportError("Memory-Card-Pfad ist keine Datei.")


def _read(root: Path, path: Path) -> tuple[bytes, int]:
    _safe_path(root, path)
    payload = card_payload(path)
    return payload, validate_memory_card(payload).used


def inspect(root: Path, game: Path, *, unique: bool = True) -> CardImportPlan:
    target = target_path(root, game)
    if not unique:
        return CardImportPlan("ambiguous", None, target, detail="Gleicher Spielname an mehreren Pfaden; keine automatische Zuordnung.")
    sources = (root / "saves" / "PCSX-ReARMed" / (game.stem + ".srm"),
               root / "saves" / (game.stem + ".srm"))
    candidates = []
    try:
        _safe_path(root, target)
        for source in sources:
            _safe_path(root, source)
            if source.is_file():
                payload, blocks = _read(root, source)
                if blocks:
                    candidates.append((source, payload, blocks))
        if not candidates:
            return CardImportPlan("no_source", None, target, detail="Keine passende belegte bisherige Memory Card gefunden.")
        if any(payload != candidates[0][1] for _path, payload, _blocks in candidates[1:]):
            return CardImportPlan("ambiguous", None, target, detail="Mehrere unterschiedliche bisherige Karten gefunden; keine automatische Auswahl.")
        source, payload, blocks = candidates[0]
        old_sha = None
        old_blocks = 0
        if target.is_file():
            old, old_blocks = _read(root, target)
            old_sha = _digest(old)
            if old == payload:
                status = "identical"
            elif old_blocks == 0:
                status = "ready"
            else:
                status = "conflict"
        else:
            status = "ready"
        return CardImportPlan(status, source, target, _digest(payload), old_sha, blocks, old_blocks)
    except (OSError, MemoryCardError, CardImportError) as exc:
        return CardImportPlan("invalid", None, target, detail=str(exc))


def _backup(root: Path, game: Path, target: Path, payload: bytes) -> Path:
    folder = root / "nova-graphics-card-import-backups" / save_identity(game)
    name = f"{target.stem}-{_digest(payload)}.card"
    path = folder / name
    _safe_path(root, path)
    if path.exists():
        if card_payload(path) != payload:
            raise CardImportError("Vorhandene Sicherheitskopie stimmt nicht überein.")
    else:
        atomic_write(path, payload, card_payload)
    if card_payload(path) != payload:
        raise CardImportError("Sicherheitskopie konnte nicht verifiziert werden.")
    return path


def apply(root: Path, game: Path, plan: CardImportPlan, *, replace_occupied: bool = False,
          unique: bool = True) -> dict[str, object]:
    """Revalidate both cards against the displayed plan, then copy atomically."""
    fresh = inspect(root, game, unique=unique)
    if fresh != plan:
        raise CardImportError("Memory Card hat sich seit der Prüfung geändert. Erneut prüfen.")
    if plan.status == "identical":
        return {"status": "identical", "backup": None}
    if plan.status not in {"ready", "conflict"} or plan.source is None:
        raise CardImportError(plan.detail or "Keine übertragbare Memory Card.")
    if plan.status == "conflict" and not replace_occupied:
        raise CardImportError("NOVA-Karte enthält eigene Spielstände. Übernahme bestätigen.")
    payload, _ = _read(root, plan.source)
    if _digest(payload) != plan.source_sha:
        raise CardImportError("Quellkarte hat sich geändert. Erneut prüfen.")
    backup = None
    if plan.target_sha is not None:
        old, _ = _read(root, plan.target)
        if _digest(old) != plan.target_sha:
            raise CardImportError("Zielkarte hat sich geändert. Erneut prüfen.")
        backup = _backup(root, game, plan.target, old)
    elif plan.target.exists():
        raise CardImportError("Zielkarte ist inzwischen vorhanden. Erneut prüfen.")
    _safe_path(root, plan.target)
    marker = marker_path(root, game)
    _safe_path(root, marker)
    atomic_write(plan.target, payload, card_payload)
    # The source card is never written, removed, or linked into the new path.
    if card_payload(plan.target) != payload:
        raise CardImportError("Kopie konnte nicht verifiziert werden.")
    atomic_write(marker, (json.dumps({"source": str(plan.source), "target": str(plan.target),
                                    "source_sha256": plan.source_sha,
                                    "backup": str(backup) if backup else None,
                                    "utc": datetime.now(timezone.utc).isoformat()}) + "\n").encode())
    return {"status": "imported", "source_blocks": plan.source_blocks,
            "backup": str(backup) if backup else None}


def auto_import(root: Path, game: Path, *, unique: bool) -> dict[str, object]:
    """Only import to a missing/unoccupied card; never sync progress afterwards."""
    marker = marker_path(root, game)
    try:
        _safe_path(root, marker)
        if marker.is_file():
            return {"status": "already_imported", "backup": None}
        plan = inspect(root, game, unique=unique)
        if plan.status == "ready":
            return apply(root, game, plan, unique=unique)
        if plan.status == "identical":
            # Remember an already identical populated card, so later gameplay
            # divergence is not treated as an unresolved first import.
            _safe_path(root, marker)
            atomic_write(marker, b'{"status":"identical"}\n')
        return {"status": plan.status, "detail": plan.detail, "backup": None}
    except (OSError, MemoryCardError, CardImportError) as exc:
        # Never destroy or guess at save data; report the blocked transfer.
        return {"status": "blocked", "detail": str(exc), "backup": None}
