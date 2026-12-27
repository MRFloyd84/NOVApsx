# SPDX-License-Identifier: GPL-3.0-only
import json
import tempfile
import unittest
from pathlib import Path

from novapsx.config import load_config, save_config


class ConfigTests(unittest.TestCase):
    def test_old_user_config_receives_new_input_defaults(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "config.json"
            path.write_text('{"display": {"fullscreen": false}}\n', encoding="utf-8")
            config = load_config(path)

        self.assertFalse(config["display"]["fullscreen"])
        self.assertEqual(config["input"]["settings_button"], 7)
        self.assertEqual(config["input"]["menu_repeat_delay_ms"], 300)
        self.assertEqual(config["display"]["menu_filter"], "smooth")
        self.assertEqual(config["menu_music"]["volume"], 65)
        self.assertEqual(config["library"]["rescan_seconds"], 120)
        self.assertFalse(config["emulator"]["low_latency"])
        self.assertTrue(config["memory"]["prefer_external_backup"])
        self.assertTrue(config["performance"]["enabled"])
        self.assertEqual(config["performance"]["output_width"], 1280)
        self.assertEqual(config["performance"]["output_height"], 720)
        self.assertEqual(config["performance"]["telemetry_interval_seconds"], 5)
        self.assertFalse(config["performance"]["telemetry_trace"])
        self.assertFalse(config["library"]["diagnostic_logs"])
        self.assertFalse(config["storage"]["mount_read_only"])
        self.assertEqual(config["emulator"]["ps1_region"], "auto")
        self.assertTrue(config["emulator"]["match_content_refresh"])
        self.assertEqual(config["emulator"]["controller_type"], "digital")
        self.assertEqual(config["emulator"]["controller_type_p1"], "digital")
        self.assertEqual(config["emulator"]["memory_card_1"], "per_game")
        self.assertEqual(config["emulator"]["memory_card_2"], "disabled")
        self.assertTrue(config["emulator"]["vibration"])
        self.assertEqual(config["emulator"]["multitap"], "auto")

    def test_legacy_ps1_profile_is_migrated_without_losing_other_settings(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "config.json"
            path.write_text(
                '{"emulator": {"controller_type": "analog", "memory_card_2": true, '
                '"audio_device": "plughw:2,0"}}\n',
                encoding="utf-8",
            )
            config = load_config(path)

        self.assertEqual(config["config_version"], 3)
        self.assertEqual(config["emulator"]["controller_type_p1"], "dualshock")
        self.assertEqual(config["emulator"]["memory_card_2"], "shared")
        self.assertEqual(config["emulator"]["audio_device"], "plughw:2,0")

    def test_v020_defaults_migrate_to_pi_safe_runtime_defaults(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "config.json"
            path.write_text(
                '{"config_version": 2, "performance": {'
                '"output_width": 1920, "output_height": 1080}, '
                '"emulator": {"live_performance": true}}\n',
                encoding="utf-8",
            )
            config = load_config(path)

        self.assertEqual(config["performance"]["output_width"], 1280)
        self.assertEqual(config["performance"]["output_height"], 720)
        self.assertFalse(config["emulator"]["live_performance"])

    def test_save_config_writes_complete_valid_json(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "nested" / "config.json"
            config = {"input": {"confirm_button": 2}, "display": {"fullscreen": True}}
            target = save_config(config, path)
            saved = json.loads(target.read_text(encoding="utf-8"))

        self.assertEqual(saved, config)


if __name__ == "__main__":
    unittest.main()
