# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import os
import shutil
import hashlib
import json
import re
from dataclasses import replace
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Mapping

from .drives import Drive
from .storage import atomic_copy, atomic_write
from .card_safety import card_payload
from .memorycards import MemoryCardError


SAVE_EXTENSIONS = {".srm", ".mcr", ".mcd", ".mem", ".sav"}


@dataclass(frozen=True)
class SaveEntry:
    path: Path
    title: str
    kind: str
    size: int
    modified: float
    identity: str = ""


@dataclass(frozen=True)
class BackupEntry:
    path: Path
    size: int
    modified: float
    has_manifest: bool = False


def _identity(entry: SaveEntry) -> str:
    return entry.identity or str(entry.path.resolve())


def _backup_directory(entry: SaveEntry, root: Path) -> Path:
    key = hashlib.sha256(_identity(entry).encode('utf-8')).hexdigest()
    return root/'v2'/entry.kind.casefold()/key


def _manifest(path: Path) -> Path:
    return path.with_name(path.name+'.json')


def _digest(path: Path) -> str:
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def save_directories(settings: Mapping[str, object], home: Path | None = None):
    root = data_root(settings, home)
    duck = (home or Path.home())/'.local/share/duckstation'
    return ((root/'saves','retroarch:saves','SAVEGAME'),
            (root/'states','retroarch:states','SAVESTATE'),
            (duck/'memcards','duckstation:memcards','SAVEGAME'),
            (duck/'savestates','duckstation:savestates','SAVESTATE'))


def data_root(settings: Mapping[str, object], home: Path | None = None) -> Path:
    emulator = settings.get("emulator")
    source = emulator if isinstance(emulator, Mapping) else settings
    raw = str(source.get("data_root") or "").strip()
    return Path(raw).expanduser() if raw else (home or Path.home()) / ".local" / "share" / "novapsx"


def scan_savegames(settings: Mapping[str, object], home: Path | None = None) -> list[SaveEntry]:
    entries: list[SaveEntry] = []
    seen = set()
    for directory, origin, default_kind in save_directories(settings, home):
        if not directory.is_dir() or directory.is_symlink():
            continue
        try:
            # RetroArch may sort files into a core-named subdirectory (for
            # example ``saves/PCSX-ReARMed/Game.srm``).  Scan recursively so
            # those valid saves appear in NovaPSX's Memory Card screen too.
            candidates = (Path(folder)/name for folder, dirs, files in _walk_saves(directory) for name in files)
            for path in candidates:
                try:
                    relative = path.relative_to(directory)
                    if (
                        path.is_symlink()
                        or not path.is_file()
                        or any(part.startswith(".") for part in relative.parts)
                    ):
                        continue
                    name = path.name.casefold()
                    if path.suffix.casefold() in {'.png','.jpg','.jpeg','.webp','.json','.tmp'}:
                        continue
                    is_state = bool(re.search(r'\.state\d*(?:\.auto)?$', name))
                    if default_kind == 'SAVESTATE':
                        is_state = is_state or name.endswith(('.state','.sav'))
                    kind = 'SAVESTATE' if is_state else 'SAVEGAME'
                    if not is_state and (default_kind == 'SAVESTATE' or path.suffix.casefold() not in SAVE_EXTENSIONS):
                        continue
                    if path.resolve() in seen:
                        continue
                    seen.add(path.resolve())
                    stat = path.stat()
                except OSError:
                    continue
                title = path.stem
                if origin == "retroarch:states" and relative.parts[0] == "NovaPSX-Quick":
                    match = re.fullmatch(r"(?:auto|quick)-(.+)-[0-9a-f]{32}\.state(?:\.auto)?", path.name)
                    if match:
                        title = match.group(1)
                entries.append(SaveEntry(path, title, kind, stat.st_size, stat.st_mtime,
                                         origin+'/'+relative.as_posix()))
        except OSError:
            continue
    return sorted(entries, key=lambda entry: (-entry.modified, entry.title.casefold()))


def _walk_saves(root: Path):
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [name for name in dirs if not name.startswith('.') and not (Path(folder)/name).is_symlink()]
        yield folder, dirs, files


def choose_backup_root(
    settings: Mapping[str, object],
    drives: Iterable[Drive],
    home: Path | None = None,
) -> tuple[Path, str]:
    memory = settings.get("memory") or {}
    if isinstance(memory, Mapping):
        configured = str(memory.get("backup_path") or "").strip()
        prefer_external = bool(memory.get("prefer_external_backup", True))
    else:
        configured = ""
        prefer_external = True
    if configured:
        return Path(configured).expanduser(), "BENUTZERDEFINIERT"
    if prefer_external:
        for drive in drives:
            if drive.mountpoint and not drive.read_only and os.access(drive.mountpoint, os.W_OK):
                return Path(drive.mountpoint) / "NovaPSX-Backups", drive.display_name
    return data_root(settings, home) / "backups", "LOKALER SPEICHER"


def scan_backups(entry: SaveEntry, backup_root: Path) -> list[BackupEntry]:
    backups: list[BackupEntry] = []
    directories = (_backup_directory(entry, backup_root),
                   backup_root/entry.kind.casefold()/_safe_component(entry.path.name))
    for index, directory in enumerate(directories):
        if not directory.is_dir() or directory.is_symlink():
            continue
        for path in directory.iterdir():
            try:
                if path.is_symlink() or not path.is_file() or path.suffix.casefold() in {'.json','.tmp'} or path.name.startswith('.'):
                    continue
                metadata = json.loads(_manifest(path).read_text()) if index == 0 else {}
                if index == 0 and (metadata.get('identity') != _identity(entry) or metadata.get('kind') != entry.kind or metadata.get('restorable') is not True):
                    continue
                stat = path.stat()
                backups.append(BackupEntry(path, stat.st_size, stat.st_mtime, index == 0))
            except (OSError, ValueError, TypeError, AttributeError):
                continue
    return sorted(backups, key=lambda backup: -backup.modified)


def create_backup(entry: SaveEntry, backup_root: Path, reason: str = "manual", *, preserve_invalid: bool = False) -> BackupEntry:
    if not entry.path.is_file() or entry.path.is_symlink():
        raise RuntimeError("Der ausgewählte Spielstand existiert nicht mehr.")
    directory = _backup_directory(entry, backup_root)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = directory / f"{stamp}-{_safe_component(reason)}{entry.path.suffix.casefold()}"
    try:
        digest = _digest(entry.path)
        source_format = 'opaque'
        restorable = not (preserve_invalid and entry.kind == 'SAVEGAME'
                          and entry.path.suffix.casefold() in {'.srm','.mcd','.mcr'}
                          and entry.path.stat().st_size != 131072)
        if entry.kind == 'SAVEGAME' and entry.path.stat().st_size == 131072:
            try:
                card_payload(entry.path)
                source_format = 'raw-ps1'
            except MemoryCardError:
                if not preserve_invalid:
                    raise
                restorable = False
        def checked_copy(path):
            if _digest(path) != digest:
                raise RuntimeError('Spielstand hat sich während der Sicherung geändert.')
        atomic_copy(entry.path, target, checked_copy)
        stat = target.stat()
        manifest = {'version':2,'identity':_identity(entry),'kind':entry.kind,
                    'source':str(entry.path),'title':entry.title,'format':source_format,
                    'restorable':restorable,'size':stat.st_size,'sha256':digest,'created':datetime.now().isoformat()}
        atomic_write(_manifest(target), (json.dumps(manifest, ensure_ascii=False)+'\n').encode('utf-8'))
    except (OSError, MemoryCardError) as exc:
        raise RuntimeError(f"Backup konnte nicht erstellt werden: {exc}") from exc
    return BackupEntry(target, stat.st_size, stat.st_mtime, True)


def verify_backup(entry: SaveEntry, backup: BackupEntry, backup_root: Path) -> dict:
    _require_inside(backup.path, _backup_directory(entry, backup_root))
    if backup.path.is_symlink():
        raise RuntimeError('Unsicherer Backup-Pfad wurde blockiert.')
    try:
        metadata = json.loads(_manifest(backup.path).read_text())
        if (metadata.get('version') != 2 or metadata.get('identity') != _identity(entry)
                or metadata.get('kind') != entry.kind or metadata.get('restorable') is not True
                or metadata.get('format') not in {'opaque', 'raw-ps1'} or metadata.get('size') != backup.path.stat().st_size
                or metadata.get('sha256') != _digest(backup.path) or not backup.path.stat().st_size):
            raise RuntimeError('Backup beschädigt oder einer anderen Datei zugeordnet.')
        if metadata.get('format') == 'raw-ps1':
            card_payload(backup.path)
        return metadata
    except (OSError, ValueError, AttributeError) as exc:
        raise RuntimeError(f'Backup kann nicht geprüft werden: {exc}') from exc


def adopt_legacy_backup(entry: SaveEntry, backup: BackupEntry, backup_root: Path) -> BackupEntry:
    """Only called after an explicit UI confirmation of the unknown old origin."""
    legacy_root = backup_root/entry.kind.casefold()/_safe_component(entry.path.name)
    _require_inside(backup.path, legacy_root)
    if entry.kind == 'SAVEGAME':
        try:
            card_payload(backup.path)
        except (MemoryCardError, OSError) as exc:
            raise RuntimeError(f'Alte Kartensicherung ist nicht gültig: {exc}') from exc
    if not backup.path.stat().st_size:
        raise RuntimeError('Die alte Sicherung ist leer.')
    source = replace(entry, path=backup.path, identity=_identity(entry))
    return create_backup(source, backup_root, reason='zugeordnet-alt')


def restore_backup(entry: SaveEntry, backup: BackupEntry, backup_root: Path) -> None:
    metadata = verify_backup(entry, backup, backup_root)
    if entry.path.exists():
        create_backup(entry, backup_root, reason="vor-wiederherstellung", preserve_invalid=metadata.get("format") == "raw-ps1")
    if (entry.kind == 'SAVEGAME' and entry.path.exists() and entry.path.stat().st_size == 131072
            and metadata.get('format') != 'raw-ps1'):
        raise RuntimeError('Eine unerkannte Datei darf keine PS1 Memory Card ersetzen.')
    entry.path.parent.mkdir(parents=True, exist_ok=True)
    try:
        def checked_copy(path):
            if _digest(path) != metadata['sha256']:
                raise RuntimeError('Backup hat sich während der Wiederherstellung geändert.')
            if metadata.get('format') == 'raw-ps1':
                card_payload(path)
        atomic_copy(backup.path, entry.path, checked_copy)
    except OSError as exc:
        raise RuntimeError(f"Backup konnte nicht wiederhergestellt werden: {exc}") from exc


def move_to_trash(entry: SaveEntry, settings: Mapping[str, object], home: Path | None = None) -> Path:
    root = data_root(settings, home)
    if not any(entry.path.resolve().is_relative_to(directory.resolve())
               for directory, _, _ in save_directories(settings, home)):
        raise RuntimeError('Unsicherer Speicherpfad wurde blockiert.')
    if not entry.path.is_file() or entry.path.is_symlink():
        raise RuntimeError("Der ausgewählte Spielstand existiert nicht mehr.")
    trash = root / "trash" / entry.kind.casefold()
    trash.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = trash / f"{stamp}-{_safe_component(entry.path.name)}"
    try:
        return Path(shutil.move(str(entry.path), str(target)))
    except OSError as exc:
        raise RuntimeError(f"Spielstand konnte nicht in den Papierkorb verschoben werden: {exc}") from exc


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KiB"
    return f"{size / (1024 * 1024):.1f} MiB"


def used_ps1_blocks(path: Path) -> int | None:
    """Read the 15 allocation frames of a standard 128 KiB PS1 memory card."""
    try:
        payload = path.read_bytes()
    except OSError:
        return None
    if len(payload) != 128 * 1024 or payload[:2] != b"MC":
        return None
    used = 0
    for block in range(1, 16):
        state = payload[block * 128]
        if state in {0x51, 0x52, 0x53}:
            used += 1
    return used


def free_space(path: Path) -> int | None:
    candidate = path
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    try:
        return shutil.disk_usage(candidate).free
    except OSError:
        return None


def _safe_component(value: str) -> str:
    cleaned = "".join(char if char.isalnum() or char in " ._-" else "_" for char in value)
    return cleaned.strip(" .") or "spielstand"


def _require_inside(path: Path, root: Path) -> None:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError) as exc:
        raise RuntimeError("Unsicherer Speicherpfad wurde blockiert.") from exc
