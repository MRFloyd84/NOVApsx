# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


PS1_EXTENSIONS = frozenset({".chd", ".cue", ".iso", ".img", ".pbp", ".m3u"})
_CUE_FILE = re.compile(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))\s+', re.IGNORECASE)
_PAL_MARKERS = re.compile(r"(?:\bPAL\b|\bEurope\b|\bGermany\b|\bFrance\b|\bSpain\b|\bItaly\b|\bUK\b)", re.I)
_NTSC_U_MARKERS = re.compile(r"(?:\bNTSC[-_ ]?U\b|\bUSA\b|\bNorth America\b)", re.I)
_NTSC_J_MARKERS = re.compile(r"(?:\bNTSC[-_ ]?J\b|\bJapan\b|\bJapanese\b)", re.I)
_PAL_SERIAL = re.compile(r"\b(?:SCES|SLES|SCED|SLED)[-_ ]?\d", re.I)
_NTSC_U_SERIAL = re.compile(r"\b(?:SCUS|SLUS)[-_ ]?\d", re.I)
_NTSC_J_SERIAL = re.compile(r"\b(?:SCPS|SLPS|SLPM|PAPX|PCPX)[-_ ]?\d", re.I)

# Retail PS1 BIOS revisions recognised by DuckStation.  Nova only uses this
# table to identify user-supplied dumps; it never downloads firmware.
_BIOS_BY_MD5 = {
    "dc2b9bf8da62ec93e868cfd29f0d067d": ("NTSC-U", "SCPH-1001 v2.0"),
    "924e392ed05558ffdb115408c263dccf": ("NTSC-U", "SCPH-1001 v2.2"),
    "490f666e1afb15b7362b406ed1cea246": ("NTSC-U", "SCPH-5501 v3.0"),
    "1e68c231d0896b7eadcad1d7d8e76129": ("NTSC-U", "SCPH-7001 v4.1"),
    "6e3735ff4c7dc899ee98981385f6f3d0": ("NTSC-U", "SCPH-101 v4.5"),
    "239665b1a3dade1b5a52c06338011044": ("NTSC-J", "SCPH-1000 v1.0"),
    "8dd7d5296a650fac7319bce665a6a53c": ("NTSC-J", "SCPH-5500 v3.0"),
    "8e4c14f567745eff2f0408c8129f72a6": ("NTSC-J", "SCPH-7000 v4.0"),
    "8abc1b549a4a80954addc48ef02c4521": ("NTSC-J", "SCPH-100 v4.3"),
    "54847e693405ffeb0359c6287434cbef": ("PAL", "SCPH-1002 v2.0"),
    "32736f17079d0b2b7024407c39bd3050": ("PAL", "SCPH-5502 v3.0"),
    "b9d9a0286c33dc6b7237bb13cd46fdee": ("PAL", "SCPH-7502 v4.1"),
    "b10f5e0e3d9eb60e5159690680b1e774": ("PAL", "SCPH-102 v4.4"),
    "de93caec13d1a141a40a79f5c86168d6": ("PAL", "SCPH-102 v4.5"),
}
_BIOS_PREFERENCE = {
    "PAL": ("SCPH-5502", "SCPH-7502", "SCPH-1002"),
    "NTSC-U": ("SCPH-5501", "SCPH-7001", "SCPH-1001"),
    "NTSC-J": ("SCPH-5500", "SCPH-7000", "SCPH-1000"),
}


class PS1MediaError(ValueError):
    """A PS1 image or one of its required sidecar files is unusable."""


@dataclass(frozen=True)
class PS1MediaCheck:
    path: Path
    extension: str
    referenced_files: tuple[Path, ...] = ()


@dataclass(frozen=True)
class PS1Bios:
    path: Path
    region: str
    model: str
    md5: str


@dataclass(frozen=True)
class PS1BiosSelection:
    selected: PS1Bios | None
    available: tuple[PS1Bios, ...]
    warning: str = ""


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        try:
            return path.read_text(encoding="latin-1")
        except OSError as exc:
            raise PS1MediaError(f"PS1-Datei kann nicht gelesen werden: {path.name}") from exc
    except OSError as exc:
        raise PS1MediaError(f"PS1-Datei kann nicht gelesen werden: {path.name}") from exc


def _referenced_path(parent: Path, value: str) -> Path:
    candidate = Path(value.strip())
    return candidate if candidate.is_absolute() else parent / candidate


def validate_ps1_media(path: Path, *, _stack: frozenset[Path] = frozenset()) -> PS1MediaCheck:
    """Validate a PS1 launch entry without parsing or modifying disc payloads.

    CUE and M3U dependencies are checked recursively. CHD/PBP signatures are
    cheap enough to reject common zero-byte, partial-copy and wrong-file cases
    before Nova releases the display to the emulator.
    """
    path = path.expanduser()
    canonical = path.resolve(strict=False)
    if canonical in _stack:
        raise PS1MediaError(f"Zyklische PS1-Wiedergabeliste erkannt: {path.name}")
    if not path.is_file():
        raise PS1MediaError(f"Spieldatei fehlt: {path.name}")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise PS1MediaError(f"Spieldatei kann nicht geprüft werden: {path.name}") from exc
    if size <= 0:
        raise PS1MediaError(f"Spieldatei ist leer: {path.name}")

    extension = path.suffix.casefold()
    if extension not in PS1_EXTENSIONS:
        raise PS1MediaError(f"Kein unterstütztes PS1-Format: {path.suffix or path.name}")

    if extension == ".chd":
        try:
            with path.open("rb") as handle:
                header = handle.read(8)
        except OSError as exc:
            raise PS1MediaError(f"CHD kann nicht gelesen werden: {path.name}") from exc
        if header != b"MComprHD":
            raise PS1MediaError(f"Ungültiger oder unvollständiger CHD-Header: {path.name}")
        return PS1MediaCheck(path, extension)

    if extension == ".pbp":
        try:
            with path.open("rb") as handle:
                header = handle.read(4)
        except OSError as exc:
            raise PS1MediaError(f"PBP kann nicht gelesen werden: {path.name}") from exc
        if header != b"\x00PBP":
            raise PS1MediaError(f"Ungültiger oder unvollständiger PBP-Header: {path.name}")
        return PS1MediaCheck(path, extension)

    stack = _stack | {canonical}
    if extension == ".cue":
        references = tuple(
            _referenced_path(path.parent, match.group(1) or match.group(2))
            for line in _read_text(path).splitlines()
            if (match := _CUE_FILE.match(line))
        )
        if not references:
            raise PS1MediaError(f"CUE enthält keine FILE-Spur: {path.name}")
        for reference in references:
            if not reference.is_file():
                raise PS1MediaError(f"CUE-Spur fehlt: {reference.name}")
            try:
                if reference.stat().st_size <= 0:
                    raise PS1MediaError(f"CUE-Spur ist leer: {reference.name}")
            except OSError as exc:
                raise PS1MediaError(f"CUE-Spur kann nicht geprüft werden: {reference.name}") from exc
        return PS1MediaCheck(path, extension, references)

    if extension == ".m3u":
        references = tuple(
            _referenced_path(path.parent, line.strip())
            for line in _read_text(path).splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )
        if not references:
            raise PS1MediaError(f"M3U enthält keine Discs: {path.name}")
        for reference in references:
            if reference.suffix.casefold() == ".m3u":
                raise PS1MediaError(f"Verschachtelte M3U wird nicht unterstützt: {reference.name}")
            validate_ps1_media(reference, _stack=stack)
        return PS1MediaCheck(path, extension, references)

    return PS1MediaCheck(path, extension)


def detect_ps1_region(path: Path, metadata_region: object = "") -> str:
    """Return PAL, NTSC-U, NTSC-J or AUTO from trusted metadata/name hints."""
    metadata = str(metadata_region or "").strip().upper().replace("_", "-")
    aliases = {
        "PAL": "PAL",
        "EUROPE": "PAL",
        "GERMANY": "PAL",
        "FRANCE": "PAL",
        "SPAIN": "PAL",
        "ITALY": "PAL",
        "UK": "PAL",
        "NTSC": "NTSC-U",
        "NTSC-U": "NTSC-U",
        "USA": "NTSC-U",
        "NTSC-J": "NTSC-J",
        "JAPAN": "NTSC-J",
    }
    if metadata in aliases:
        return aliases[metadata]
    name = path.stem
    if _PAL_MARKERS.search(name) or _PAL_SERIAL.search(name):
        return "PAL"
    if _NTSC_J_MARKERS.search(name) or _NTSC_J_SERIAL.search(name):
        return "NTSC-J"
    if _NTSC_U_MARKERS.search(name) or _NTSC_U_SERIAL.search(name):
        return "NTSC-U"
    return "AUTO"


def inspect_ps1_bios(directory: Path) -> tuple[PS1Bios, ...]:
    """Identify valid retail PS1 BIOS dumps without trusting their filenames."""
    found: list[PS1Bios] = []
    if not directory.is_dir():
        return ()
    try:
        candidates = sorted(path for path in directory.iterdir() if path.is_file())
    except OSError:
        return ()
    for path in candidates:
        try:
            if path.stat().st_size != 512 * 1024:
                continue
            digest = hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest()
        except OSError:
            continue
        match = _BIOS_BY_MD5.get(digest)
        if match:
            found.append(PS1Bios(path, match[0], match[1], digest))
    return tuple(found)


def select_ps1_bios(directory: Path, region: str) -> PS1BiosSelection:
    """Choose a region-correct BIOS and return a user-facing compatibility warning."""
    available = inspect_ps1_bios(directory)
    normalized = str(region or "AUTO").strip().upper().replace("_", "-")
    if not available:
        return PS1BiosSelection(
            None,
            (),
            "Kein gültiges originales PlayStation-BIOS gefunden; PCSX-ReARMed würde auf HLE zurückfallen.",
        )
    if normalized == "AUTO":
        return PS1BiosSelection(available[0], available)
    regional = [bios for bios in available if bios.region == normalized]
    if not regional:
        regions = ", ".join(sorted({bios.region for bios in available}))
        return PS1BiosSelection(
            None,
            available,
            f"Kein passendes {normalized}-BIOS gefunden (vorhanden: {regions}).",
        )
    preference = _BIOS_PREFERENCE.get(normalized, ())
    regional.sort(
        key=lambda bios: next(
            (index for index, model in enumerate(preference) if bios.model.startswith(model)),
            len(preference),
        )
    )
    return PS1BiosSelection(regional[0], available)


def normalize_controller_type(value: object) -> str:
    """Migrate old profile names to Nova's PS1 hardware vocabulary."""
    normalized = str(value or "digital").strip().casefold().replace("-", "_").replace(" ", "_")
    aliases = {
        "standard": "digital",
        "digital_pad": "digital",
        "analog": "dualshock",  # v0.19 used analog for the rumble-capable pad
        "analog_pad": "dual_analog",
        "dualanalog": "dual_analog",
        "dual_shock": "dualshock",
    }
    normalized = aliases.get(normalized, normalized)
    return normalized if normalized in {"digital", "dual_analog", "dualshock"} else "digital"


def normalize_memory_card_mode(value: object, *, slot: int) -> str:
    if isinstance(value, bool):
        return "shared" if value else "disabled"
    normalized = str(value or ("per_game" if slot == 1 else "disabled")).strip().casefold()
    aliases = {"per-game": "per_game", "game": "per_game", "off": "disabled", "none": "disabled"}
    normalized = aliases.get(normalized, normalized)
    return normalized if normalized in {"per_game", "shared", "disabled"} else ("per_game" if slot == 1 else "disabled")


def prepare_ps1_launch_settings(
    settings: Mapping[str, object],
    path: Path,
    metadata: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Build launch-only PS1 settings from the game profile and metadata."""
    result = dict(settings)
    metadata = metadata or {}
    configured = str(result.get("ps1_region") or "auto").strip().upper().replace("_", "-")
    region = detect_ps1_region(path, configured if configured != "AUTO" else metadata.get("region"))
    result["ps1_region"] = region.casefold()

    if bool(result.get("match_content_refresh", True)):
        if region == "PAL":
            result["output_refresh_hz"] = 50.0
        elif region in {"NTSC-U", "NTSC-J"}:
            result["output_refresh_hz"] = 60.0

    multitap = str(result.get("multitap") or "auto").strip().casefold()
    if multitap == "auto":
        try:
            players = int(metadata.get("players") or 1)
        except (TypeError, ValueError):
            players = 1
        result["multitap"] = "port 1 only" if players > 2 else "disabled"
    inferred_players = 1
    for player, key in ((2, "player2_layout"), (3, "player3_layout"), (4, "player4_layout")):
        layout = result.get(key)
        if isinstance(layout, Mapping) and bool(layout.get("enabled", False)):
            inferred_players = player
    try:
        result["players"] = max(
            1,
            min(4, int(metadata.get("players") or result.get("players") or inferred_players)),
        )
    except (TypeError, ValueError):
        result["players"] = 1

    # Keep old profiles working while exposing explicit PS1 controller types.
    player1 = normalize_controller_type(result.get("controller_type_p1", result.get("controller_type")))
    result["controller_type"] = player1
    result["controller_type_p1"] = player1
    for player in range(2, 5):
        key = f"controller_type_p{player}"
        result[key] = normalize_controller_type(result.get(key, player1))
    result["memory_card_1"] = normalize_memory_card_mode(result.get("memory_card_1"), slot=1)
    result["memory_card_2"] = normalize_memory_card_mode(result.get("memory_card_2"), slot=2)
    return result


def protect_memory_card_files(data_root: Path) -> tuple[Path, ...]:
    """Protect nested raw PS1 cards using verified atomic generations."""
    from .card_safety import protect_cards
    from .memorycards import MemoryCardError
    try:
        return protect_cards(data_root)
    except (OSError, MemoryCardError) as exc:
        raise PS1MediaError(f"Memory-Card-Schutz: Start abgebrochen. {exc}") from exc
