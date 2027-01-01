# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import hashlib
import json
import math
import logging
import re
import time
import uuid
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from .storage import atomic_write, atomic_copy
from . import graphics
from .games import Game
from .metadata import batocera_metadata
from .ps1 import normalize_controller_type


CATALOG_VERSION = 1
DEFAULT_CATALOG_PATH = Path.home() / ".local" / "share" / "novapsx" / "catalog.json"
REGION_PATTERN = re.compile(r"\((Europe|USA|Japan|Germany|France|Spain|Italy|World)\)", re.I)


@dataclass(frozen=True)
class LibrarySummary:
    games: int
    never_started: int
    favorites: int
    completed: int
    launches: int
    seconds: int
    crashes: int


def game_key(game: Game) -> str:
    identity = f"{game.title.casefold()}\0{game.path.name.casefold()}"
    return hashlib.sha1(identity.encode("utf-8")).hexdigest()[:20]


def _default_record(game: Game) -> dict[str, Any]:
    region_match = REGION_PATTERN.search(game.path.name)
    return {
        "title": game.title,
        "filename": game.path.name,
        "last_path": str(game.path),
        "drive_name": game.drive_name,
        "launches": 0,
        "seconds": 0,
        "last_played": 0,
        "last_exit_code": None,
        "crash_streak": 0,
        "safe_mode": False,
        "favorite": False,
        "completed": False,
        "profile": {},
        "metadata": {
            "year": 0,
            "release_date": "",
            "developer": "",
            "genre": "Unbekannt",
            "region": region_match.group(1).upper() if region_match else "UNBEKANNT",
            "players": 1,
        },
        "metadata_sources": {"players": "default"},
        "performance": {},
    }


def _valid_catalog(payload: object) -> bool:
    if not isinstance(payload, dict):
        return False
    games, sessions = payload.get("games", {}), payload.get("sessions", [])
    if not isinstance(games, dict) or not isinstance(sessions, list):
        return False
    for record in games.values():
        if not isinstance(record, dict):
            return False
        for field in ("profile", "metadata", "performance", "metadata_sources"):
            if not isinstance(record.get(field, {}), dict):
                return False
        for field in ("launches", "seconds", "last_played", "crash_streak"):
            value = record.get(field, 0)
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value < 0:
                return False
    for session in sessions:
        if not isinstance(session, dict) or not isinstance(session.get("performance", {}), dict):
            return False
        for field in ("started", "ended", "seconds"):
            value = session.get(field, 0)
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value < 0:
                return False
    return True


class NovaCatalog:
    """Small atomic, local database for the console shell.

    Same-directory atomic writes preserve inspectable local data. Damaged
    input is copied aside before a replacement catalog may be written.
    """

    def __init__(self, path: Path | None = None):
        self.path = path or DEFAULT_CATALOG_PATH
        self.data: dict[str, Any] = {"version": CATALOG_VERSION, "games": {}, "sessions": []}
        self._damaged = False
        self.recovery_path: Path | None = None
        self.warning = ""
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            return
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            if not _valid_catalog(payload):
                raise ValueError("Ungültige Katalogstruktur")
        except (OSError, UnicodeError, ValueError):
            self._damaged = True
            self.warning = "Katalog beschädigt: Statistik/Spielprofile vorläufig nicht verfügbar. Original wird vor Ersatz gesichert."
            return
        self.data.update(payload)
        # A running entry surviving a process restart means Nova, the
        # emulator, or the complete system stopped before finish_session().
        # Keep the launch/recent history, but close the stale session without
        # inventing play time or treating a power loss as an emulator crash.
        recovered = False
        recovered_at = int(time.time())
        for session in self.data["sessions"]:
            if isinstance(session, dict) and session.get("status") == "running":
                session.update(
                    status="interrupted",
                    ended=recovered_at,
                    seconds=0,
                    exit_code=125,
                    recovered_after_restart=True,
                )
                recovered = True
        if recovered:
            try:
                self.save()
            except OSError as exc:
                self.warning = f"Sitzungsabschluss nach Neustart nicht gespeichert: {exc}"
                logging.getLogger(__name__).warning(self.warning)

    def save(self) -> None:
        payload = (json.dumps(self.data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        if self._damaged:
            recovery = self.path.with_name(self.path.name + ".corrupt-" + uuid.uuid4().hex)
            # If quarantine fails (full/readonly/unreadable), do not replace
            # the damaged source. A later save can retry.
            atomic_copy(self.path, recovery)
            self.recovery_path = recovery
            logging.getLogger(__name__).warning("Beschädigter Katalog separat gesichert: %s", recovery)
            self._damaged = False
        atomic_write(self.path, payload)

    def sync(self, games: Iterable[Game]) -> None:
        changed = False
        records = self.data.setdefault("games", {})
        for game in games:
            key = game_key(game)
            if key not in records:
                records[key] = _default_record(game)
                changed = True
            record = records[key]
            current = (game.title, game.path.name, str(game.path), game.drive_name)
            old = (
                record.get("title"), record.get("filename"), record.get("last_path"), record.get("drive_name")
            )
            if current != old:
                record.update(
                    title=game.title,
                    filename=game.path.name,
                    last_path=str(game.path),
                    drive_name=game.drive_name,
                )
                changed = True
            imported = batocera_metadata(game)
            metadata = record.setdefault("metadata", {})
            sources = record.setdefault("metadata_sources", {})
            for field in ("year", "release_date", "developer", "genre", "players", "publisher", "description", "image_path"):
                value = imported.get(field)
                current_value = metadata.get(field)
                if value and value not in ("Unbekannt", "UNBEKANNT") and (current_value in {None, "", 0, "Unbekannt"} or sources.get(field) == "default"):
                    metadata[field] = value
                    sources[field] = "gamelist.xml"
                    changed = True
        if changed:
            self.save()

    def record(self, game: Game) -> dict[str, Any]:
        records = self.data.setdefault("games", {})
        key = game_key(game)
        if key not in records:
            records[key] = _default_record(game)
        return records[key]

    def start_session(self, game: Game) -> dict[str, Any]:
        """Persist a launch before control is handed to the emulator.

        The previous implementation only updated the catalog after the
        emulator returned. A killed frontend, service restart, or power loss
        therefore left "Zuletzt gespielt" empty even though a game had run.
        The pending session is completed in-place by finish_session().
        """
        started = int(time.time())
        key = game_key(game)
        sessions = self.data.setdefault("sessions", [])
        session = {
            "id": uuid.uuid4().hex,
            "game_key": key,
            "title": game.title,
            "started": started,
            "status": "running",
            "recorded_at_start": True,
        }
        record = self.record(game)
        record["launches"] = int(record.get("launches", 0)) + 1
        record["last_played"] = started
        sessions.append(dict(session))
        del sessions[:-500]
        self.save()
        return session

    def finish_session(
        self,
        game: Game,
        session: Mapping[str, Any],
        exit_code: int,
        performance: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        ended = int(time.time())
        started = int(session.get("started", ended))
        duration = max(0, ended - started)
        if performance and performance.get("game_intro_seconds"):
            try:
                intro_seconds = max(0.0, min(float(performance["game_intro_seconds"]), float(duration)))
                duration = max(0, duration - int(round(intro_seconds)))
            except (ValueError, TypeError, OverflowError):
                pass
        record = self.record(game)
        # Legacy/external callers may still supply a session that was not
        # persisted by start_session(). Count those here for compatibility.
        if not bool(session.get("recorded_at_start", False)):
            record["launches"] = int(record.get("launches", 0)) + 1
        record["seconds"] = int(record.get("seconds", 0)) + duration
        record["last_played"] = ended
        record["last_exit_code"] = int(exit_code)
        record["crash_streak"] = 0 if exit_code == 0 else int(record.get("crash_streak", 0)) + 1
        if int(record["crash_streak"]) >= 3:
            record["safe_mode"] = True
        if performance:
            record["performance"] = dict(performance)
        entry = {
            **dict(session),
            "status": "finished",
            "ended": ended,
            "seconds": duration,
            "exit_code": int(exit_code),
        }
        if performance:
            entry["performance"] = dict(performance)
        sessions = self.data.setdefault("sessions", [])
        session_id = entry.get("id")
        pending_index = next(
            (
                index
                for index, existing in enumerate(sessions)
                if session_id and existing.get("id") == session_id
            ),
            None,
        )
        if pending_index is None:
            sessions.append(entry)
        else:
            sessions[pending_index] = entry
        del sessions[:-500]
        self.save()
        return record

    def recent(self, games: Iterable[Game], limit: int = 10) -> list[Game]:
        return sorted(
            (game for game in games if int(self.record(game).get("last_played", 0)) > 0),
            key=lambda game: int(self.record(game).get("last_played", 0)),
            reverse=True,
        )[:limit]

    def update_session_performance(
        self,
        game: Game,
        session: Mapping[str, Any],
        values: Mapping[str, Any],
    ) -> None:
        """Append lifecycle facts learned only after the emulator returned."""
        record = self.record(game)
        performance = record.setdefault("performance", {})
        if isinstance(performance, dict):
            performance.update(values)
        session_id = session.get("id")
        for entry in reversed(self.data.setdefault("sessions", [])):
            if session_id and entry.get("id") == session_id:
                entry_performance = entry.setdefault("performance", {})
                if isinstance(entry_performance, dict):
                    entry_performance.update(values)
                break
        self.save()

    def toggle(self, game: Game, field: str) -> bool:
        if field not in {"favorite", "completed", "safe_mode"}:
            raise ValueError("Unbekanntes Bibliotheksfeld")
        record = self.record(game)
        record[field] = not bool(record.get(field, False))
        if field == "safe_mode" and not record[field]:
            record["crash_streak"] = 0
        self.save()
        return bool(record[field])

    def update_profile(self, game: Game, field: str, value: Any) -> None:
        self.record(game).setdefault("profile", {})[field] = value
        self.save()

    def update_metadata(self, game: Game, field: str, value: Any) -> None:
        self.record(game).setdefault("metadata", {})[field] = value
        self.record(game).setdefault("metadata_sources", {})[field] = "manual"
        self.save()

    def apply_metadata_matches(self, updates) -> int:
        """Commit a worker batch on the UI thread; retain manual/legacy values."""
        original = self.data
        self.data = deepcopy(original)
        changed = 0
        try:
            for game, match in updates:
                record = self.record(game)
                metadata = record.setdefault("metadata", {})
                sources = record.setdefault("metadata_sources", {})
                record["metadata_lookup"] = {"status": match.status, "candidates": list(match.candidates), "source": "Libretro / PSX Data Center"}
                if match.status != "matched":
                    continue
                for field in ("year", "release_date", "genre", "developer", "publisher", "description", "players", "region", "serial", "cover_titles", "source_title"):
                    value = match.values.get(field)
                    if not value:continue
                    if field == "release_date" and metadata.get("year") and str(metadata["year"]) != str(value)[:4]:
                        continue
                    if field == "year" and metadata.get("release_date") and str(metadata["release_date"])[:4] != str(value):
                        continue
                    current = metadata.get(field)
                    source = sources.get(field)
                    # Local gamelist and manual values win. Legacy nonempty values
                    # have unknown provenance and are conservatively preserved.
                    missing = current is None or current == "" or current == 0 or current in ("Unbekannt", "UNBEKANNT")
                    if source in {"manual", "gamelist.xml"}:continue
                    if missing or source in {"default", "Libretro / PSX Data Center"}:
                        metadata[field] = value
                        sources[field] = "Libretro / PSX Data Center"
                changed += 1
            self.save()
        except Exception:
            self.data = original
            raise
        return changed

    def effective_settings(self, game: Game, base: Mapping[str, Any]) -> dict[str, Any]:
        result = deepcopy(dict(base))
        record = self.record(game)
        profile = record.get("profile", {})
        if isinstance(profile, dict):
            result.update(profile)
            # v0.19 stored one controller type for player 1.  The v0.20 base
            # config already contains controller_type_p1, so a plain merge
            # would otherwise hide the old per-game choice.
            if "controller_type" in profile and "controller_type_p1" not in profile:
                result["controller_type_p1"] = normalize_controller_type(
                    profile["controller_type"]
                )
        # Nova Graphics is opt-in per game only; never inherit a global switch.
        if isinstance(profile, dict) and graphics.enabled(profile):
            result.update(graphics.values(profile))
        else:
            result.pop("nova_graphics_enabled", None)
        if bool(record.get("safe_mode", False)):
            result.update(
                nova_graphics_enabled=False,
                backend="auto",
                core="auto",
                video_smooth=False,
                video_vsync=True,
                video_scale_integer=False,
                low_latency=False,
                runahead_frames=0,
                frameskip=0,
                widescreen=False,
                internal_resolution="native",
                shader="none",
            )
        return result

    def summary(self) -> LibrarySummary:
        records = list(self.data.get("games", {}).values())
        return LibrarySummary(
            games=len(records),
            never_started=sum(int(item.get("launches", 0)) == 0 for item in records),
            favorites=sum(bool(item.get("favorite", False)) for item in records),
            completed=sum(bool(item.get("completed", False)) for item in records),
            launches=sum(int(item.get("launches", 0)) for item in records),
            seconds=sum(int(item.get("seconds", 0)) for item in records),
            crashes=sum(int(item.get("last_exit_code") or 0) != 0 for item in records),
        )

    def achievements(self) -> list[tuple[str, str, bool]]:
        summary = self.summary()
        records = list(self.data.get("games", {}).values())
        longest = max((int(item.get("seconds", 0)) for item in records), default=0)
        return [
            ("ERSTER KONTAKT", "Ein Spiel gestartet", summary.launches >= 1),
            ("DISC-JOCKEY", "25 Spielstarts", summary.launches >= 25),
            ("ZEITREISE", "10 Stunden gespielt", summary.seconds >= 36000),
            ("STAMMSPIEL", "5 Stunden in einem Spiel", longest >= 18000),
            ("SAMMLER", "10 Favoriten markiert", summary.favorites >= 10),
            ("ABSPANN", "Ein Spiel abgeschlossen", summary.completed >= 1),
        ]

    def today_then(self, games: Iterable[Game], now: time.struct_time | None = None) -> str:
        current = now or time.localtime()
        suffix = f"-{current.tm_mon:02d}-{current.tm_mday:02d}"
        for game in games:
            metadata = self.record(game).get("metadata", {})
            release_date = str(metadata.get("release_date") or "")
            if release_date.endswith(suffix):
                return f"HEUTE DAMALS: {game.title} · {release_date[:4]}"
        return "HEUTE DAMALS: Veröffentlichungsdatum in Metadaten ergänzen"


def parse_performance_log(path: Path) -> dict[str, Any]:
    """Extract only values a frontend/core actually logged; never invent FPS."""
    result: dict[str, Any] = {
        "fps": None,
        "frame_ms": None,
        "dropped_frames": None,
        "audio_error_count": None,
    }
    try:
        with path.open("rb") as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - 2_000_000))
            text = stream.read(2_000_000).decode("utf-8", errors="replace")
    except OSError:
        return result
    measurement_text = "\n".join(line for line in text.splitlines()
                                 if not re.search(r"\[Core\].*Geometry:|SET_SYSTEM_AV_INFO", line, re.I))
    patterns = {
        "fps": (r"(?:average\s+)?fps\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", float),
        "frame_ms": (r"frame(?:time|\s+time)\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)\s*ms", float),
        "dropped_frames": (r"dropped\s+frames?\s*[:=]\s*([0-9]+)", int),
    }
    for key, (pattern, converter) in patterns.items():
        matches = re.findall(pattern, measurement_text, re.I)
        if matches:
            result[key] = converter(matches[-1])
    audio_errors = re.findall(
        r"(?:audio[^\n]*(?:underrun|xrun)|failed\s+to\s+write\s+audio)",
        text,
        re.I,
    )
    result["audio_error_count"] = len(audio_errors)
    return result

