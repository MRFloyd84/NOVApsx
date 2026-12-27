# SPDX-License-Identifier: GPL-3.0-only
import subprocess
import unittest
from pathlib import Path
from unittest.mock import Mock

from novapsx.health import SystemHealth
from novapsx.performance import PerformanceManager


def health(temperature: float, throttled: bool) -> SystemHealth:
    return SystemHealth(temperature, 20, 30, 0.2, throttled, ())


class PerformanceManagerTests(unittest.TestCase):
    def test_performance_mode_applies_and_restores_governor(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        health_reader = Mock(side_effect=(health(51.0, False), health(57.0, False)))
        telemetry = {}
        manager = PerformanceManager(
            {"enabled": True, "cpu_governor": "performance"},
            runner=runner,
            health_reader=health_reader,
            helper=Path(__file__),
        )

        manager.start(telemetry)
        manager.stop(telemetry)

        self.assertEqual(runner.call_args_list[0].args[0][-1], "start")
        self.assertEqual(runner.call_args_list[1].args[0][-1], "stop")
        self.assertTrue(telemetry["governor_applied"])
        self.assertTrue(telemetry["governor_restored"])
        self.assertEqual(telemetry["temperature_before_c"], 51.0)
        self.assertEqual(telemetry["temperature_after_c"], 57.0)

    def test_output_mode_is_launch_only(self):
        original = {"video_vsync": True}
        manager = PerformanceManager(
            {
                "enabled": True,
                "force_output_mode": True,
                "output_width": 1920,
                "output_height": 1080,
                "output_refresh_hz": 60,
            }
        )

        prepared = manager.emulator_settings(original)

        self.assertEqual(prepared["output_width"], 1920)
        self.assertEqual(prepared["output_height"], 1080)
        self.assertEqual(prepared["output_refresh_hz"], 60.0)
        self.assertNotIn("output_width", original)

    def test_hardware_test_mode_uses_buffered_two_second_trace(self):
        manager = PerformanceManager(
            {
                "enabled": True,
                "force_output_mode": False,
                "hardware_test_mode": True,
                "telemetry_interval_seconds": 9,
            }
        )

        prepared = manager.emulator_settings({"live_performance": False})

        self.assertTrue(prepared["hardware_test_mode"])
        self.assertTrue(prepared["telemetry_trace"])
        self.assertTrue(prepared["live_performance"])
        self.assertEqual(prepared["telemetry_interval_seconds"], 2.0)

    def test_normal_telemetry_is_sparse_and_has_no_trace_by_default(self):
        manager = PerformanceManager(
            {
                "enabled": True,
                "force_output_mode": False,
                "telemetry_enabled": True,
                "telemetry_interval_seconds": 5,
                "telemetry_trace": False,
            }
        )

        prepared = manager.emulator_settings({})

        self.assertTrue(prepared["telemetry_enabled"])
        self.assertFalse(prepared["telemetry_trace"])
        self.assertEqual(prepared["telemetry_interval_seconds"], 5.0)

    def test_disabled_mode_never_calls_helper(self):
        runner = Mock()
        telemetry = {}
        manager = PerformanceManager(
            {"enabled": False},
            runner=runner,
            health_reader=lambda: health(48.0, False),
            helper=Path(__file__),
        )

        manager.start(telemetry)
        manager.stop(telemetry)

        runner.assert_not_called()
        self.assertFalse(telemetry["performance_mode"])


if __name__ == "__main__":
    unittest.main()
