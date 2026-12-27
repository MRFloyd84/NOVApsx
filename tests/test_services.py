# SPDX-License-Identifier: GPL-3.0-only
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from novapsx.services import (
    BluetoothError,
    BluetoothManager,
    MenuMusic,
    parse_bluetooth_devices,
    request_power_action,
)


class MenuMusicTests(unittest.TestCase):
    def test_menu_music_loops_on_selected_alsa_device(self):
        with tempfile.TemporaryDirectory() as raw:
            music = Path(raw) / "menu.mp3"
            music.write_bytes(b"test")
            process = Mock()
            process.poll.return_value = None
            with patch("novapsx.services.subprocess.Popen", return_value=process) as popen:
                player = MenuMusic({"enabled": True, "path": str(music), "volume": 42}, "plughw:0,0")
                self.assertTrue(player.start())

        command = popen.call_args.args[0]
        self.assertIn("--no-config", command)
        self.assertIn("--loop-file=inf", command)
        self.assertIn("--volume=42", command)
        self.assertIn("--audio-device=alsa/plughw:0,0", command)

    def test_missing_music_file_is_ignored(self):
        with patch("novapsx.services.subprocess.Popen") as popen:
            player = MenuMusic({"path": "/missing/menu.mp3"}, "plughw:0,0")
            self.assertFalse(player.start())
            popen.assert_not_called()


class PowerActionTests(unittest.TestCase):
    def test_only_whitelisted_systemctl_action_is_called(self):
        with patch("novapsx.services.subprocess.run") as run:
            request_power_action("reboot")
        self.assertEqual(run.call_args.args[0], ["sudo", "-n", "/usr/bin/systemctl", "reboot"])

    def test_unknown_power_action_is_rejected(self):
        with self.assertRaises(RuntimeError):
            request_power_action("shell")


class BluetoothTests(unittest.TestCase):
    def test_helper_device_rows_are_parsed_and_sorted(self):
        devices = parse_bluetooth_devices(
            "AA:BB:CC:DD:EE:01\t1\t1\t0\tDualSense Wireless Controller\n"
            "AA:BB:CC:DD:EE:02\t1\t1\t1\tXbox Wireless Controller\n"
            "untrusted output\n"
        )
        self.assertEqual([device.name for device in devices], ["Xbox Wireless Controller", "DualSense Wireless Controller"])
        self.assertTrue(devices[0].connected)
        self.assertFalse(devices[1].connected)

    def test_invalid_address_never_reaches_privileged_helper(self):
        runner = Mock()
        manager = BluetoothManager(helper=Path(__file__), runner=runner)
        with self.assertRaises(BluetoothError):
            manager.pair("AA:BB; reboot")
        runner.assert_not_called()

    def test_extended_helper_protocol_contains_battery_and_signal(self):
        devices = parse_bluetooth_devices(
            "AA:BB:CC:DD:EE:02\t1\t1\t1\t74\t-58\tDualSense Wireless Controller\n"
        )
        self.assertEqual(devices[0].battery, 74)
        self.assertEqual(devices[0].rssi, -58)


if __name__ == "__main__":
    unittest.main()
