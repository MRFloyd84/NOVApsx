# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SystemHealth:
    temperature_c: float | None
    memory_percent: int | None
    disk_percent: int | None
    load_1m: float | None
    throttled: bool | None
    warnings: tuple[str, ...]
    throttled_raw: int | None = None


def _temperature() -> float | None:
    try:
        return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text().strip()) / 1000.0
    except (OSError, ValueError):
        return None


def _memory_percent() -> int | None:
    try:
        values = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            key, value = line.split(":", 1)
            values[key] = int(value.strip().split()[0])
        return round((1 - values["MemAvailable"] / values["MemTotal"]) * 100)
    except (OSError, ValueError, KeyError, ZeroDivisionError):
        return None


def _throttle_bits() -> int | None:
    try:
        result = subprocess.run(
            ["vcgencmd", "get_throttled"], capture_output=True, text=True, timeout=2, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if "0x" not in result.stdout:
        return None
    try:
        return int(result.stdout.split("0x", 1)[1].strip(), 16)
    except ValueError:
        return None


def read_system_health(path: Path | None = None) -> SystemHealth:
    temperature = _temperature()
    memory = _memory_percent()
    try:
        usage = shutil.disk_usage(path or Path.home())
        disk = round(usage.used / usage.total * 100)
    except (OSError, ZeroDivisionError):
        disk = None
    try:
        load = os.getloadavg()[0]
    except OSError:
        load = None
    bits = _throttle_bits()
    throttled = None if bits is None else bool(bits & 0xF)
    warnings: list[str] = []
    if temperature is not None and temperature >= 80:
        warnings.append("CPU ÜBER 80 °C")
    elif temperature is not None and temperature >= 75:
        warnings.append("CPU WARM")
    if disk is not None and disk >= 90:
        warnings.append("SPEICHER FAST VOLL")
    if throttled:
        warnings.append("PI DROSSELT / UNTERSPANNUNG")
    return SystemHealth(temperature, memory, disk, load, throttled, tuple(warnings), bits)


def _throttled() -> bool | None:
    bits = _throttle_bits()
    return None if bits is None else bool(bits & 0xF)
