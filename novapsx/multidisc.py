# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import re
import hashlib
import json
import fcntl
from pathlib import Path
from typing import Iterable

from .games import Game
from .storage import atomic_write
from .card_safety import card_payload
from .ps1 import PS1MediaError


DISC_PATTERN = re.compile(r"(?:\s*[-_.]?\s*)[\[(]?(?:disc|disk|cd)\s*([0-9]+)[\])]?$", re.I)


def disc_group_title(game: Game) -> str:
    return DISC_PATTERN.sub("", game.path.stem).strip(" -_.") or game.title


def disc_number(game: Game) -> int:
    match = DISC_PATTERN.search(game.path.stem)
    return int(match.group(1)) if match else 1


def related_discs(game: Game, games: Iterable[Game]) -> list[Game]:
    if game.extension == ".m3u":
        try:
            lines = [line.strip() for line in game.path.read_text(encoding="utf-8-sig").splitlines()]
        except OSError:
            return [game]
        result: list[Game] = []
        for line in lines:
            if not line or line.startswith("#"):
                continue
            path = (game.path.parent / line).resolve()
            match = next((candidate for candidate in games if candidate.path.resolve() == path), None)
            result.append(match or Game(path.stem, path, path.suffix.casefold(), game.drive_name))
        return result or [game]
    group = disc_group_title(game).casefold()
    matches = [
        candidate
        for candidate in games
        if candidate.path.parent == game.path.parent
        and candidate.extension != ".m3u"
        and disc_group_title(candidate).casefold() == group
    ]
    return sorted(matches or [game], key=lambda item: (disc_number(item), item.path.name.casefold()))


def _playlist_slug(game: Game) -> str:
    title = game.path.stem if game.extension == ".m3u" else disc_group_title(game)
    return re.sub(r"[^A-Za-z0-9._ -]+", "_", title).strip() or "novapsx-game"


def _playlist_lines(path: Path) -> list[str]:
    return [str((path.parent / line.strip()).resolve())
            for line in path.read_text(encoding="utf-8-sig").splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def _slug_owners(game: Game, games: list[Game]) -> set[tuple[str, str]]:
    slug = _playlist_slug(game).casefold()
    owners = set()
    for candidate in [game, *games]:
        if _playlist_slug(candidate).casefold() == slug:
            title = candidate.path.stem if candidate.extension == ".m3u" else disc_group_title(candidate)
            owners.add((str(candidate.path.parent.resolve()), title.casefold()))
    return owners


def ensure_runtime_playlist(game: Game, games: Iterable[Game], target_dir: Path) -> Path:
    """Keep verified legacy save identities; new sets get a stable unique name.

    Identity includes the source directory and unsanitised set title, not which
    disc was selected. No existing Memory Card or savestate is renamed/deleted.
    A legacy name shared by multiple sets cannot safely identify an old save.
    """
    games = list(games)
    discs = related_discs(game, games)
    if game.extension != ".m3u" and len(discs) < 2:
        return game.path
    owners = _slug_owners(game, games)
    if game.extension == ".m3u" and len(owners) == 1:
        return game.path
    lines = [str(item.path.resolve()) for item in discs]
    target_dir.mkdir(parents=True, exist_ok=True)
    slug = _playlist_slug(game)
    title = game.path.stem if game.extension == ".m3u" else disc_group_title(game)
    identity = json.dumps([str(game.path.parent.resolve()), title.casefold()], ensure_ascii=False)
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
    target = target_dir / f"{slug[:100]}--{digest}.m3u"
    legacy = target_dir / f"{slug}.m3u"
    # Serialise writers; atomic_write uses unique temporary files and fsync.
    with (target_dir / ".playlist.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if game.extension != ".m3u" and len(owners) == 1 and legacy.exists():
            if _playlist_lines(legacy) == lines:
                return legacy
        elif game.extension != ".m3u" and len(owners) == 1 and _legacy_saves(slug, target_dir):
            # The playlist may have been cleaned up; keep its unique save name.
            target = legacy
        payload = ("\n".join(lines) + "\n").encode("utf-8")
        if target.exists() and target.read_bytes() == payload:
            return target
        atomic_write(target, payload)
    return target


def _legacy_saves(stem: str, target_dir: Path) -> bool:
    return any(path.name.startswith(stem + ".")
               for directory in (target_dir.parent / "saves", target_dir.parent / "states")
               if directory.is_dir() for path in directory.rglob("*") if path.is_file())


def playlist_legacy_warning(game: Game, games: Iterable[Game], target_dir: Path,
                            runtime_playlist: Path | None = None) -> str:
    """Do not silently associate an ambiguous old card with a new set."""
    games = list(games)
    old_stem = game.path.stem if game.extension == ".m3u" else _playlist_slug(game)
    if not _legacy_saves(old_stem, target_dir):
        return ""
    ambiguous = len(_slug_owners(game, games)) > 1
    legacy = target_dir / (old_stem + ".m3u")
    if game.extension != ".m3u" and legacy.exists():
        ambiguous = ambiguous or _playlist_lines(legacy) != [
            str(item.path.resolve()) for item in related_discs(game, games)]
    if ambiguous:
        # A verified card explicitly assigned to the new unique basename resolves
        # the conflict. Merely creating a playlist or state file does not.
        if runtime_playlist is not None and runtime_playlist.stem != old_stem:
            save_root = target_dir.parent / "saves"
            if save_root.is_dir():
                for path in save_root.rglob("*"):
                    if (path.stem == runtime_playlist.stem and path.suffix.lower() in {".srm", ".mcd", ".mcr"}
                            and path.is_file()):
                        try:
                            card_payload(path)
                            return ""
                        except (OSError, ValueError):
                            pass
        return ("Playlist-Namenskollision: Alte Speicherstände bleiben unverändert. "
                "Die Zuordnung zu diesem Disc-Set muss vor dem Fortsetzen geprüft werden.")
    return ""


def prepare_playlist_card(playlist: Path, save_directory: Path) -> Path:
    """Adopt only one verified card generation, retaining all per-disc originals."""
    card = save_directory / (playlist.stem + ".srm")
    if card.exists():
        return card
    sources = [save_directory / (Path(line).stem + ".srm") for line in _playlist_lines(playlist)]
    sources = [source for source in sources if source.is_file()]
    if sources:
        try:
            payloads = [card_payload(source) for source in sources]
        except (OSError, ValueError) as exc:
            raise PS1MediaError("Die bisherige Disc-Memory-Card ist nicht gültig.") from exc
        if any(payload != payloads[0] for payload in payloads[1:]):
            raise PS1MediaError(
                "Unterschiedliche Disc-Memory-Cards gefunden. "
                "Bitte vor dem Playlist-Start die richtige Karte zuordnen."
            )
        # Called within the launcher session lock. Keep every original.
        atomic_write(card, payloads[0])
    return card


def prepare_initial_disc(playlist: Path, selected_disc: Path, save_directory: Path) -> Path:
    """PCSX-ReARMed's extended disk-control initial image, via RetroArch .ldci.

    Order and playlist basename stay unchanged, hence card and state identity.
    Only an explicit selection changes the remembered disc. Missing entries fail
    before touching the record; writing never touches the Memory Card itself.
    """
    lines = _playlist_lines(playlist)
    selected = str(selected_disc.resolve())
    if selected not in lines:
        raise PS1MediaError("Die gewählte Disc gehört nicht zur Playlist.")
    if not selected_disc.is_file():
        raise PS1MediaError(f"Spieldatei fehlt: {selected_disc}")
    record = save_directory / (playlist.stem + ".ldci")
    payload = {"version": "1.0", "image_index": lines.index(selected), "image_path": selected}
    atomic_write(record, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return record
