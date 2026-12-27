# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable


SUPPORTED_FILESYSTEMS = {"ext4", "exfat", "ntfs", "ntfs3"}
SYSTEM_MOUNTS = {"/", "/boot", "/boot/firmware", "/usr", "/var", "/home"}


@dataclass(frozen=True)
class Drive:
    device: str
    label: str
    uuid: str
    fstype: str
    size: str
    mountpoint: str | None
    transport: str
    removable: bool
    hotplug: bool
    read_only: bool

    @property
    def display_name(self) -> str:
        return self.label or self.uuid or Path(self.device).name

    @property
    def mounted(self) -> bool:
        return bool(self.mountpoint)


def _first_mountpoint(node: dict[str, Any]) -> str | None:
    points = node.get("mountpoints")
    if isinstance(points, list):
        for point in points:
            if point:
                return str(point)
    point = node.get("mountpoint")
    return str(point) if point else None


def _walk_devices(
    nodes: Iterable[dict[str, Any]], inherited_transport: str = ""
) -> Iterable[tuple[dict[str, Any], str]]:
    for node in nodes:
        transport = str(node.get("tran") or inherited_transport or "")
        yield node, transport
        children = node.get("children") or []
        yield from _walk_devices(children, transport)


def parse_lsblk(payload: dict[str, Any], preferred_labels: Iterable[str] = ()) -> list[Drive]:
    preferred = {label.casefold() for label in preferred_labels}
    drives: list[Drive] = []
    for node, transport in _walk_devices(payload.get("blockdevices") or []):
        if str(node.get("type") or "") not in {"part", "crypt"}:
            continue
        fstype = str(node.get("fstype") or "").casefold()
        if fstype not in SUPPORTED_FILESYSTEMS:
            continue
        mountpoint = _first_mountpoint(node)
        if mountpoint in SYSTEM_MOUNTS:
            continue
        label = str(node.get("label") or "")
        removable = bool(int(node.get("rm") or 0))
        hotplug = bool(int(node.get("hotplug") or 0))
        preferred_label = label.casefold() in preferred
        media_mount = bool(
            mountpoint
            and (mountpoint.startswith("/media/") or mountpoint.startswith("/mnt/"))
        )
        if not (transport == "usb" or removable or hotplug or preferred_label or media_mount):
            continue
        device = str(node.get("path") or "")
        if not device.startswith("/dev/"):
            continue
        drives.append(
            Drive(
                device=device,
                label=label,
                uuid=str(node.get("uuid") or ""),
                fstype=fstype,
                size=str(node.get("size") or "?"),
                mountpoint=mountpoint,
                transport=transport,
                removable=removable,
                hotplug=hotplug,
                read_only=bool(int(node.get("ro") or 0)),
            )
        )
    return sorted(drives, key=lambda drive: (drive.display_name.casefold(), drive.device))


def discover_drives(preferred_labels: Iterable[str] = ()) -> list[Drive]:
    command = [
        "lsblk",
        "--json",
        "--bytes",
        "--output",
        "NAME,PATH,LABEL,UUID,FSTYPE,SIZE,MOUNTPOINTS,TRAN,RM,TYPE,RO,HOTPLUG",
    ]
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=8)
        payload = json.loads(result.stdout)
    except FileNotFoundError as exc:
        raise RuntimeError("lsblk ist nicht installiert.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Die Laufwerkserkennung hat zu lange gedauert.") from exc
    except (subprocess.CalledProcessError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Laufwerkserkennung fehlgeschlagen: {exc}") from exc
    return parse_lsblk(payload, preferred_labels)


_MOUNT_RESULT = re.compile(r"\bat\s+(.+?)\.?$")


def mount_drive(drive: Drive, read_only: bool = False) -> str:
    if drive.mountpoint:
        return drive.mountpoint
    if not drive.device.startswith("/dev/"):
        raise RuntimeError("Ungültiger Gerätepfad.")
    command = [
        "udisksctl",
        "mount",
        "--block-device",
        drive.device,
        "--no-user-interaction",
    ]
    if read_only:
        command.extend(("--options", "ro"))
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=20)
    except FileNotFoundError as exc:
        raise RuntimeError("udisksctl ist nicht installiert; SSD wurde nicht eingehängt.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Einbinden von {drive.display_name} hat zu lange gedauert.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or str(exc)).strip()
        raise RuntimeError(f"{drive.display_name} konnte nicht eingebunden werden: {detail}") from exc
    match = _MOUNT_RESULT.search(result.stdout.strip())
    if not match:
        raise RuntimeError(f"{drive.display_name} wurde eingebunden, aber der Pfad ist unbekannt.")
    return match.group(1)


def cache_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    root = Path(runtime) if runtime else Path("/tmp")
    return root / f"novapsx-drives-{os.getuid()}.json"


def write_cache(drives: Iterable[Drive], error: str = "") -> None:
    payload = {"drives": [asdict(drive) for drive in drives], "error": error}
    target = cache_path()
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    temporary.replace(target)


def read_cache() -> tuple[list[Drive], str]:
    target = cache_path()
    if not target.exists():
        return [], ""
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
        drives = [Drive(**item) for item in payload.get("drives", [])]
        return drives, str(payload.get("error") or "")
    except (OSError, json.JSONDecodeError, TypeError):
        return [], ""
