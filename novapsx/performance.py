# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Callable, Mapping, MutableMapping

from .health import SystemHealth, read_system_health


PERFORMANCE_HELPER = Path("/usr/local/sbin/novapsx-performance")


class PerformanceManager:
    """Apply temporary game-performance settings and always restore them."""

    def __init__(
        self,
        settings: Mapping[str, object],
        *,
        runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
        health_reader: Callable[[], SystemHealth] = read_system_health,
        helper: Path = PERFORMANCE_HELPER,
    ) -> None:
        self.settings = settings
        self.runner = runner
        self.health_reader = health_reader
        self.helper = helper
        self._helper_active = False

    @property
    def enabled(self) -> bool:
        return bool(self.settings.get("enabled", True))

    def emulator_settings(self, current: Mapping[str, object]) -> dict[str, object]:
        """Return a launch-only copy; never overwrite the saved game profile."""
        result = dict(current)
        test_mode = bool(self.settings.get("hardware_test_mode", False))
        result["telemetry_enabled"] = bool(
            self.settings.get("telemetry_enabled", True)
        )
        result["telemetry_interval_seconds"] = (
            2.0
            if test_mode
            else max(
                1.0,
                min(30.0, float(self.settings.get("telemetry_interval_seconds", 5.0))),
            )
        )
        result["telemetry_trace"] = bool(
            self.settings.get("telemetry_trace", False) or test_mode
        )
        result["hardware_test_mode"] = test_mode
        if test_mode:
            result["live_performance"] = True
        if not self.enabled or not bool(self.settings.get("force_output_mode", True)):
            return result
        result["output_width"] = max(640, int(self.settings.get("output_width", 1280)))
        result["output_height"] = max(480, int(self.settings.get("output_height", 720)))
        result["output_refresh_hz"] = max(
            30.0, min(240.0, float(self.settings.get("output_refresh_hz", 60.0)))
        )
        return result

    def _helper(self, action: str) -> bool:
        if not self.helper.is_file():
            return False
        try:
            completed = self.runner(
                ["sudo", "-n", str(self.helper), action],
                check=False,
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        return completed.returncode == 0

    @staticmethod
    def _record_health(
        telemetry: MutableMapping[str, object], suffix: str, health: SystemHealth
    ) -> None:
        telemetry[f"temperature_{suffix}_c"] = health.temperature_c
        telemetry[f"throttled_{suffix}"] = health.throttled

    def start(self, telemetry: MutableMapping[str, object]) -> None:
        telemetry["performance_mode"] = self.enabled
        self._record_health(telemetry, "before", self.health_reader())
        if not self.enabled:
            telemetry["governor_applied"] = False
            return
        if bool(self.settings.get("force_output_mode", True)):
            telemetry["output_mode"] = (
                f"{int(self.settings.get('output_width', 1280))}x"
                f"{int(self.settings.get('output_height', 720))}@"
                f"{float(self.settings.get('output_refresh_hz', 60.0)):g}"
            )
        if str(self.settings.get("cpu_governor", "performance")) == "performance":
            self._helper_active = self._helper("start")
        telemetry["governor_applied"] = self._helper_active

    def stop(self, telemetry: MutableMapping[str, object]) -> None:
        restored = True
        if self._helper_active:
            restored = self._helper("stop")
            self._helper_active = False
        telemetry["governor_restored"] = restored
        self._record_health(telemetry, "after", self.health_reader())
