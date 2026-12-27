# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .drives import Drive


DEVICE_PATTERN = re.compile(r"^/dev/(?:sd[a-z]+|nvme\d+n\d+|mmcblk\d+)$")


@dataclass(frozen=True)
class SmartReport:
    device: str
    model: str
    passed: bool | None
    temperature_c: int | None
    power_on_hours: int | None
    percentage_used: int | None
    reallocated: int | None
    pending: int | None
    media_errors: int | None
    error: str = ""

    @property
    def summary(self) -> str:
        if self.error:
            return "NICHT VERFÜGBAR"
        health = "OK" if self.passed is True else ("WARNUNG" if self.passed is False else "UNBEKANNT")
        details = [health]
        if self.temperature_c is not None:
            details.append(f"{self.temperature_c} °C")
        if self.percentage_used is not None:
            details.append(f"{self.percentage_used} % VERSCHLEISS")
        if any((self.reallocated or 0, self.pending or 0, self.media_errors or 0)):
            details.append("MEDIENFEHLER")
        return " · ".join(details)


def _attribute(payload: dict[str, Any], *names: str) -> int | None:
    wanted = {name.casefold() for name in names}
    table = payload.get("ata_smart_attributes", {}).get("table", [])
    for item in table if isinstance(table, list) else []:
        if str(item.get("name") or "").casefold() not in wanted:
            continue
        raw = item.get("raw", {}).get("value")
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None
    return None


def parse_smartctl(payload: dict[str, Any], device: str = "") -> SmartReport:
    passed_raw = payload.get("smart_status", {}).get("passed")
    passed = passed_raw if isinstance(passed_raw, bool) else None
    temperature = payload.get("temperature", {}).get("current")
    power_on = payload.get("power_on_time", {}).get("hours")
    nvme = payload.get("nvme_smart_health_information_log", {})
    percentage_used = nvme.get("percentage_used")
    media_errors = nvme.get("media_errors")
    try:
        return SmartReport(
            device=device or str(payload.get("device", {}).get("name") or ""),
            model=str(payload.get("model_name") or payload.get("model_family") or "SSD"),
            passed=passed,
            temperature_c=None if temperature is None else int(temperature),
            power_on_hours=None if power_on is None else int(power_on),
            percentage_used=None if percentage_used is None else int(percentage_used),
            reallocated=_attribute(payload, "Reallocated_Sector_Ct", "Reallocated_Event_Count"),
            pending=_attribute(payload, "Current_Pending_Sector", "Offline_Uncorrectable"),
            media_errors=None if media_errors is None else int(media_errors),
        )
    except (TypeError, ValueError):
        return SmartReport(device, "SSD", passed, None, None, None, None, None, None, "Ungültige SMART-Daten")


def parent_device(partition: str) -> str | None:
    try:
        result = subprocess.run(
            ["lsblk", "-ndo", "PKNAME", partition],
            capture_output=True, text=True, check=True, timeout=4,
        )
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    name = result.stdout.strip().splitlines()[0] if result.stdout.strip() else ""
    candidate = f"/dev/{name}" if name else partition
    return candidate if DEVICE_PATTERN.fullmatch(candidate) else None


def read_smart_report(partition: str) -> SmartReport:
    device = parent_device(partition)
    if device is None:
        return SmartReport(partition, "SSD", None, None, None, None, None, None, None, "Gerät unbekannt")
    try:
        result = subprocess.run(
            ["sudo", "-n", "/usr/local/sbin/novapsx-smart", device],
            capture_output=True, text=True, timeout=15, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return SmartReport(device, "SSD", None, None, None, None, None, None, None, str(exc))
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        detail = (result.stderr or result.stdout or "SMART-Helfer nicht installiert").strip()
        return SmartReport(device, "SSD", None, None, None, None, None, None, None, detail)
    report = parse_smartctl(payload, device)
    if result.returncode & 0b111:
        return SmartReport(**{**report.__dict__, "error": "SMART-Abfrage fehlgeschlagen"})
    return report


def read_smart_reports(drives: Iterable[Drive]) -> list[SmartReport]:
    reports: list[SmartReport] = []
    seen: set[str] = set()
    for drive in drives:
        parent = parent_device(drive.device)
        if parent is None or parent in seen:
            continue
        seen.add(parent)
        reports.append(read_smart_report(drive.device))
    return reports
