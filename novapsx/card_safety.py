# SPDX-License-Identifier: GPL-3.0-only
"""Validated generations for raw PS1 cards; no in-place repairs."""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from datetime import datetime

from .memorycards import CARD_SIZE, MemoryCardError, validate_memory_card
from .storage import atomic_write, atomic_copy


def card_payload(path: Path) -> bytes:
    if path.is_symlink():
        raise MemoryCardError("Karten-Symlink wurde blockiert.")
    with path.open("rb") as handle:
        payload = handle.read(CARD_SIZE + 1)
    validate_memory_card(payload)
    return payload


def protect_cards(data_root: Path) -> tuple[Path, ...]:
    protected = []
    backup_root = data_root / "memory-card-safety"
    for root in (data_root / "saves", data_root / "memcards"):
        if not root.is_dir() or root.is_symlink():
            continue
        for directory, names, files in os.walk(root, followlinks=False):
            names[:] = [name for name in names if not name.startswith('.')
                        and not (Path(directory)/name).is_symlink()]
            for name in sorted(files):
                card = Path(directory)/name
                if name.startswith('.') or card.is_symlink() or card.suffix.casefold() not in {'.srm','.mcd','.mcr'}:
                    continue
                relative = card.relative_to(root)
                generations = backup_root/root.name/relative
                if generations.is_file():
                    generations = generations.with_name(generations.name+'.generations')
                candidates = sorted(generations.glob('*.card'), reverse=True) if generations.is_dir() else []
                # Read-only compatibility with the old flat safety snapshot.
                legacy = backup_root/root.name/card.name
                if card.parent == root and legacy.is_file():
                    candidates.append(legacy)
                good = []
                for candidate in candidates:
                    try:
                        good.append((candidate, card_payload(candidate)))
                    except (OSError, MemoryCardError):
                        continue
                try:
                    payload = card_payload(card)
                except MemoryCardError as exc:
                    if not good:
                        raise MemoryCardError(f"Memory Card {card.name} beschädigt; Start abgebrochen. {exc}") from exc
                    # Quarantine first, but never remove the original live path.
                    damaged = card.with_suffix(card.suffix+'.corrupt')
                    if damaged.exists():
                        damaged = card.with_suffix(card.suffix+f'.{uuid.uuid4().hex}.corrupt')
                    atomic_copy(card, damaged)
                    payload = good[0][1]
                    atomic_write(card, payload, lambda path: card_payload(path))
                if not good or good[0][1] != payload:
                    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
                    # Old layout used the same path as a file: preserve it and use a side directory.
                    target = generations/(stamp+'.card')
                    atomic_write(target, payload, lambda path: card_payload(path))
                    retained = sorted(generations.glob('*.card'), reverse=True)
                    for old in retained[3:]:
                        old.unlink()
                protected.append(card)
    return tuple(protected)
