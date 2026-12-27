# SPDX-License-Identifier: GPL-3.0-only
"""Read-only PS1 memory-card inspection; never formats or rewrites a card.

Format reference: psx-spx Memory Card Data Format. Raw 128 KiB images only.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import unicodedata
from typing import Iterable, TYPE_CHECKING
if TYPE_CHECKING:
    from .savegames import SaveEntry

CARD_SIZE = 131072
BLOCK_SIZE = 8192


class MemoryCardError(ValueError):
    pass


@dataclass(frozen=True)
class CardBlock:
    number: int
    state: str
    title: str = ""
    filename: str = ""
    owner: int | None = None
    chain: tuple[int, ...] = ()
    icons: tuple[bytes, ...] = ()  # 16x16 RGBA, low nibble first.


@dataclass(frozen=True)
class MemoryCard:
    blocks: tuple[CardBlock, ...]
    issues: tuple[str, ...]

    @property
    def used(self) -> int:
        return sum(block.state == "used" for block in self.blocks)

    @property
    def free(self) -> int:
        return sum(block.state in {"free", "deleted"} for block in self.blocks)


def _checksum(frame: bytes) -> bool:
    result = 0
    for value in frame:
        result ^= value
    return result == 0


def _title(raw: bytes) -> str:
    text = raw.split(b"\0", 1)[0].decode("shift_jis", errors="replace")
    return "".join(c for c in unicodedata.normalize("NFKC", text)
                   if not unicodedata.category(c).startswith("C")).strip()


def _icons(payload: bytes, start: int, count: int) -> tuple[bytes, ...]:
    palette = []
    for offset in range(start + 96, start + 128, 2):
        word = int.from_bytes(payload[offset:offset+2], "little")
        palette.append(bytes((((word >> shift) & 31) * 255 // 31 for shift in (0, 5, 10)))
                       + bytes((0 if word == 0 else 255,)))
    frames = []
    for frame in range(count):
        pixels = bytearray()
        offset = start + 128 * (frame + 1)
        for value in payload[offset:offset+128]:
            pixels.extend(palette[value & 15])
            pixels.extend(palette[value >> 4])
        frames.append(bytes(pixels))
    return tuple(frames)


def parse_memory_card(payload: bytes) -> MemoryCard:
    if len(payload) != CARD_SIZE or payload[:2] != b"MC":
        raise MemoryCardError("Keine unterstützte PS1-Karte (128 KiB mit MC-Kennung).")
    issues = []
    if not _checksum(payload[:128]):
        issues.append("Kartenkopf: Prüfsumme stimmt nicht.")
    frames = [payload[n*128:(n+1)*128] for n in range(1, 16)]
    blocks = []
    for number, frame in enumerate(frames, 1):
        state = int.from_bytes(frame[:4], "little")
        valid = _checksum(frame)
        kind = "used" if state in {0x51, 0x52, 0x53} else (
            "free" if state == 0xA0 else "deleted" if state in {0xA1, 0xA2, 0xA3} else "unknown")
        if not valid or kind == "unknown":
            issues.append(f"Block {number}: Verzeichnis ungültig.")
            kind = "unknown"
        blocks.append(CardBlock(number, kind))
    claimed: set[int] = set()
    for number, frame in enumerate(frames, 1):
        if blocks[number-1].state != "used" or int.from_bytes(frame[:4], "little") != 0x51:
            continue
        chain = []
        current = number
        valid = True
        while True:
            if current in chain or current in claimed or not 1 <= current <= 15:
                valid = False
                break
            item = frames[current-1]
            state = int.from_bytes(item[:4], "little")
            if blocks[current-1].state != "used" or (current != number and state not in {0x52, 0x53}):
                valid = False
                break
            chain.append(current)
            link = int.from_bytes(item[8:10], "little")
            if link == 0xFFFF:
                valid = current == number or state == 0x53
                break
            if state == 0x53:
                valid = False
                break
            current = link + 1
        expected = int.from_bytes(frame[4:8], "little")
        if not valid or expected != len(chain) * BLOCK_SIZE:
            issues.append(f"Block {number}: Blockkette oder Dateigröße ungültig.")
            continue
        claimed.update(chain)
        start = number * BLOCK_SIZE
        filename = frame[10:31].split(b"\0", 1)[0].decode("ascii", errors="replace")
        title = _title(payload[start+4:start+68]) or filename or f"Spielstand {number}"
        flag = payload[start+2]
        icons = ()
        if payload[start:start+2] == b"SC" and flag in (0x11, 0x12, 0x13):
            icons = _icons(payload, start, flag - 0x10)
        else:
            issues.append(f"Block {number}: Spielstand-Symbol nicht lesbar.")
        for member in chain:
            blocks[member-1] = replace(blocks[member-1], title=title, filename=filename,
                                      owner=number, chain=tuple(chain), icons=icons)
    for block in blocks:
        if block.state == "used" and block.owner is None:
            issues.append(f"Block {block.number}: Nicht zuordenbarer belegter Block.")
    return MemoryCard(tuple(blocks), tuple(dict.fromkeys(issues)))


def read_memory_card(path: Path) -> MemoryCard:
    try:
        with path.open("rb") as handle:
            payload = handle.read(CARD_SIZE + 1)
    except OSError as exc:
        raise MemoryCardError(f"Memory Card nicht lesbar: {exc}") from exc
    return parse_memory_card(payload)


def validate_memory_card(payload: bytes) -> MemoryCard:
    """Allocation integrity is required; unknown artwork is not corruption."""
    card = parse_memory_card(payload)
    structural = [issue for issue in card.issues if "Symbol nicht lesbar" not in issue]
    if structural:
        raise MemoryCardError("Kartenstruktur beschädigt: " + structural[0])
    return card


@dataclass(frozen=True)
class OverviewItem:
    entry: SaveEntry
    block: CardBlock | None
    status: str


def memory_overview(entries: Iterable[SaveEntry]) -> tuple[OverviewItem, ...]:
    """All saved entries across cards; empty/unreadable files remain visible.

    Preview images are not savestates. Each save chain is listed once.
    """
    items = []
    for entry in entries:
        if entry.kind != "SAVEGAME":
            if entry.path.suffix.casefold() not in {".png", ".jpg", ".jpeg", ".webp"}:
                items.append(OverviewItem(entry, None, "Savestate"))
            continue
        try:
            card = read_memory_card(entry.path)
        except MemoryCardError:
            items.append(OverviewItem(entry, None, "Karte nicht lesbar"))
            continue
        roots = [block for block in card.blocks if block.owner == block.number]
        for block in roots:
            items.append(OverviewItem(entry, block, "Spielstand" + (" · Kartenwarnung" if card.issues else "")))
        if not roots:
            status = "Kartenstruktur prüfen" if card.issues else "Leere Karte"
            items.append(OverviewItem(entry, None, status))
    return tuple(sorted(items, key=lambda item: (
        0 if item.block is not None else 1 if item.status == "Savestate" else 2,
        item.entry.title.casefold(), item.entry.path.as_posix(),
        item.block.number if item.block else 0,
    )))
