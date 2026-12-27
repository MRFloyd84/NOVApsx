# SPDX-License-Identifier: GPL-3.0-only
"""PCSX-ReARMed quick states: staged writes and atomic, verified publication.

RetroArch owns serialization and the blocking save before normal shutdown.
Nova only publishes files after its process group has finished. Memory Cards
and legacy states are never moved or rewritten here.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import struct
import tempfile
import uuid
from pathlib import Path

from .storage import atomic_copy, atomic_write
from .ps1 import validate_ps1_media

MAX_STATE = 64 * 1024 * 1024


class QuickStateError(RuntimeError):
    pass


def supported(emulator, settings):
    core = getattr(emulator, 'core_path', None)
    return (getattr(emulator, 'name', '') == 'retroarch'
            and not getattr(emulator, 'custom_template', ())
            and core is not None and core.name == 'pcsx_rearmed_libretro.so'
            and bool(settings.get('quick_save_enabled', True)))


def digest(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def validate_state(path):
    """Check the uncompressed RetroArch v1 container, not core-level semantics."""
    if path.is_symlink() or not path.is_file() or not 24 <= path.stat().st_size <= MAX_STATE:
        raise QuickStateError('Schnellspeicherstand fehlt, ist leer oder zu groß.')
    data = path.read_bytes()
    if data[:8] != b'RASTATE\x01':
        raise QuickStateError('Unbekanntes Schnellspeicherformat.')
    position = 8
    memory = False
    while position + 8 <= len(data):
        marker = data[position:position+4]
        size = struct.unpack_from('<I', data, position+4)[0]
        position += 8
        if marker == b'END ':
            if size or not memory or position != len(data):
                break
            return
        if marker == b'MEM ':
            if memory or not size:
                break
            memory = True
        position += (size + 7) & ~7
    raise QuickStateError('Schnellspeicherstand ist unvollständig oder beschädigt.')


def state_root(data_root, game_path):
    identity = hashlib.sha256(str(game_path.resolve()).encode()).hexdigest()[:24]
    return data_root / 'states' / 'NovaPSX-Quick' / identity


def compatibility(emulator, game_path):
    core = emulator.core_path
    # Hash only the small core binary, never a whole CHD during launch.
    media = [game_path]
    media += list(validate_ps1_media(game_path).referenced_files)
    if game_path.suffix.casefold() == '.m3u':
        for disc in tuple(media[1:]):
            media += list(validate_ps1_media(disc).referenced_files)
    media = list(dict.fromkeys(media))
    return {'core_sha256': digest(core),
            'media': [[str(path.resolve()), path.stat().st_size, path.stat().st_mtime_ns]
                      for path in media]}


def read_index(root):
    path = root / 'index.json'
    if path.is_symlink():
        raise QuickStateError('Unsicherer Schnellspeicherpfad.')
    if not path.exists():
        return {'version': 1}
    try:
        if path.stat().st_size > 64 * 1024:
            raise ValueError('index too large')
        index = json.loads(path.read_text())
        if not isinstance(index, dict) or index.get('version') != 1:
            raise ValueError('index version')
        return index
    except (OSError, ValueError) as exc:
        raise QuickStateError('Schnellspeicher-Verzeichnis kann nicht gelesen werden. Dateien bleiben erhalten.') from exc


def checked_entry(root, entry, signature):
    if not isinstance(entry, dict) or entry.get('compatibility') != signature:
        raise QuickStateError('Schnellspeicherstand passt nicht zum aktuellen Core oder Spiel.')
    name = entry.get('file')
    if not isinstance(name, str) or Path(name).name != name or not name.startswith(('auto-', 'quick-')):
        raise QuickStateError('Unsicherer Schnellspeicherpfad.')
    path = root / name
    validate_state(path)
    if digest(path) != entry.get('sha256'):
        raise QuickStateError('Prüfsumme des Schnellspeicherstands stimmt nicht.')
    return path


def available_states(emulator, settings, game_path, data_root):
    if not supported(emulator, settings):
        return ()
    root = state_root(data_root, game_path)
    index = read_index(root)
    if not any(key in index for key in ('auto', 'quick', 'previous')):
        return ()
    signature = compatibility(emulator, game_path)
    result = []
    for key in ('auto', 'quick', 'previous'):
        if key in index:
            try:
                checked_entry(root, index[key], signature)
                result.append(key)
            except QuickStateError:
                pass
    return tuple(result)


class QuickStateSession:
    def __init__(self, emulator, settings, game_path, data_root):
        self.title = game_path.stem.encode('utf-8')[:140].decode('utf-8', errors='ignore')
        self.root = state_root(data_root, game_path)
        # Refuse symlinked directories, including parent states root.
        if any(p.is_symlink() for p in (self.root, *self.root.parents)):
            raise QuickStateError('Unsicherer Schnellspeicherpfad.')
        self.index = read_index(self.root)
        self.signature = compatibility(emulator, game_path)
        self.root.mkdir(parents=True, exist_ok=True)
        self.stage = Path(tempfile.mkdtemp(prefix='.session-', dir=self.root))
        self.auto = self.stage / (game_path.stem + '.state.auto')
        self.quick = self.stage / (game_path.stem + '.state')
        self.baseline = {}
        self.settings = dict(settings)
        try:
            # Seed the independent manual slot, if compatible and intact.
            if 'quick' in self.index:
                try:
                    source = checked_entry(self.root, self.index['quick'], self.signature)
                except QuickStateError:
                    source = None
                if source:
                    atomic_copy(source, self.quick, validate_state)
                    self.baseline['quick'] = self.quick.stat().st_mtime_ns
            choice = settings.get('_quick_resume', 'normal')
            if choice not in ('normal', 'auto', 'quick', 'previous'):
                raise QuickStateError('Unbekannter Fortsetzen-Speicherplatz.')
            if choice != 'normal':
                source = checked_entry(self.root, self.index.get(choice), self.signature)
                atomic_copy(source, self.auto, validate_state)
                self.baseline['auto'] = self.auto.stat().st_mtime_ns
            self.settings['_quick_state_directory'] = str(self.stage)
            self.settings['_quick_auto_load'] = choice != 'normal'
        except BaseException:
            shutil.rmtree(self.stage)
            raise

    def finish(self, exit_code):
        """Publish new validated states; a failed write never replaces old data."""
        index = dict(self.index)
        changed = []
        warnings = []
        load_failed = False
        log_path = getattr(self, 'log_path', None)
        if log_path is not None:
            try:
                with log_path.open('rb') as handle:
                    handle.seek(max(0, log_path.stat().st_size - 2 * 1024 * 1024))
                    lines = handle.read().decode('utf-8', errors='replace').splitlines()
                load_failed = bool(self.settings.get('_quick_auto_load')) and any(
                    str(self.auto) in line and line.rstrip().endswith('failed.') for line in lines)
            except OSError:
                pass
        export_log = getattr(self, 'export_log', None)
        if export_log is not None and log_path is not None and log_path.is_file():
            try:
                atomic_copy(log_path, export_log)
            except OSError:
                warnings.append('Diagnoseprotokoll konnte nicht gespeichert werden.')
        if load_failed:
            warnings.append('Fortsetzen wurde vom Emulator abgelehnt. Der bisherige Stand bleibt erhalten.')
        for key, source in (('quick', self.quick), ('auto', self.auto)):
            # Never treat a crash-time auto state as a normal completed session.
            if key == 'auto' and (exit_code != 0 or load_failed):
                continue
            if not source.exists() or source.stat().st_mtime_ns == self.baseline.get(key):
                if key == 'auto' and exit_code == 0:
                    warnings.append('Automatischer Schnellspeicherstand wurde nicht geschrieben.')
                continue
            try:
                validate_state(source)
                target = self.root / (key + '-' + self.title[:80] + '-' + uuid.uuid4().hex + ('.state.auto' if key == 'auto' else '.state'))
                atomic_copy(source, target, validate_state)
                entry = {'file': target.name, 'sha256': digest(target), 'compatibility': self.signature}
                if key == 'auto' and 'auto' in index:
                    # Keep only a verified predecessor; a corrupt old entry is never a fallback.
                    try:
                        checked_entry(self.root, index['auto'], self.signature)
                        index['previous'] = index['auto']
                    except QuickStateError:
                        pass
                index[key] = entry
                changed.append(key)
            except (OSError, QuickStateError) as exc:
                warnings.append(str(exc))
        if changed:
            # Files first, then a single atomic index switch. If this fails, the
            # old index (and every file it references) remains available.
            atomic_write(self.root / 'index.json', (json.dumps(index, ensure_ascii=False)+'\n').encode())
            keep = {entry.get('file') for key, entry in index.items()
                    if key in ('auto', 'quick', 'previous') and isinstance(entry, dict)}
            # Prune only superseded files previously owned by our old index.
            for key in ('auto', 'quick', 'previous'):
                old = self.index.get(key)
                if isinstance(old, dict) and old.get('compatibility') == self.signature and old.get('file') not in keep:
                    name = old.get('file', '')
                    if isinstance(name, str) and Path(name).name == name and name.startswith(('auto-', 'quick-')):
                        try:
                            (self.root / name).unlink(missing_ok=True)
                        except OSError:
                            pass
        # Keep failed session files for recovery. Successful sessions need no
        # hidden copy after their immutable files have been committed.
        if not warnings:
            shutil.rmtree(self.stage)
        return {'quick_state_saved': 'quick' in changed, 'auto_state_saved': 'auto' in changed,
                'quick_state_warning': ' '.join(warnings)}
