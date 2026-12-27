# SPDX-License-Identifier: GPL-3.0-only
import copy
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from novapsx.controller_devices import ControllerDeviceError
from novapsx.games import Game
from novapsx.ui import NovaPSXApp
from test_ui_input import FakeJoystick


class MultiplayerCheckTests(unittest.TestCase):
    def setUp(self):
        self.app = NovaPSXApp.__new__(NovaPSXApp)
        self.a = FakeJoystick("Pad A", "a", 9)
        self.b = FakeJoystick("Pad B", "b", 10)
        self.app.joysticks = [self.b, self.a]
        self.app.player_joysticks = {1: self.a, 2: self.b}
        self.app.config = {"emulator": {
            "playstation_layout": {"enabled": True, "device_name": "Pad A", "cross_button": 3},
            "player2_layout": {"enabled": True, "device_name": "Pad B"},
            "player3_layout": {"enabled": True, "device_name": "Missing"},
            "joypad_driver": "udev",
        }}

    def check(self, backend="retroarch", indices=(4, 2)):
        with patch("novapsx.ui.detect_emulator", return_value=SimpleNamespace(name=backend)), \
             patch("novapsx.ui.enumerate_udev_pads", return_value=()), \
             patch("novapsx.ui.resolve_udev_index", side_effect=indices):
            self.app._open_controller_check("controller")
        return self.app.controller_check_rows

    def test_check_reports_indices_and_missing_layout_without_mutation(self):
        before = copy.deepcopy(self.app.config)
        rows = self.check()
        self.assertIn("SDL #1", rows[0][1])
        self.assertIn("udev #4", rows[0][2])
        self.assertTrue(rows[0][3])
        self.assertEqual(rows[2][2], "Nicht verbunden / nicht zugeordnet")
        self.assertEqual(rows[3][2], "Kein eigenes Layout")
        self.assertEqual(self.app.config, before)

    def test_duplicate_device_and_duplicate_udev_index(self):
        self.app.config["emulator"]["controller_port_p2"] = 2
        self.app.player_joysticks[2] = self.a
        self.assertEqual(self.check()[1][2], "Doppelte Gerätezuordnung")
        self.app.player_joysticks[2] = self.b
        self.assertEqual(self.check(indices=(4, 4))[1][2], "Doppelte Emulator-Zuordnung")

    def test_ambiguous_udev_controller_is_not_marked_ok(self):
        rows = self.check(indices=(ControllerDeviceError("ambiguous"), 2))
        self.assertFalse(rows[0][3])
        self.assertEqual(rows[0][2], "Emulator-Zuordnung nicht eindeutig")
        self.assertTrue(rows[1][3])

    def test_udev_discovery_failure_is_not_ready(self):
        with patch("novapsx.ui.detect_emulator", return_value=SimpleNamespace(name="retroarch")), \
             patch("novapsx.ui.enumerate_udev_pads", side_effect=ControllerDeviceError("fail")):
            self.app._open_controller_check("controller")
        self.assertEqual(self.app.controller_check_rows[0][2], "udev-Erkennung fehlgeschlagen")

    def test_game_override_and_multitap_check(self):
        self.app.room_game = Game("Test", Path("/games/test.chd"), ".chd", "SSD")
        record = {"profile": {"controller_port_p1": 1, "multitap": "disabled"},
                  "metadata": {"players": 4, "region": "PAL"}}
        self.app.catalog = SimpleNamespace(record=lambda _: record,
            effective_settings=lambda _, base: {**base, **record["profile"]})
        before = copy.deepcopy(self.app.config)
        with patch("novapsx.ui.detect_emulator", return_value=SimpleNamespace(name="duckstation")):
            self.app._open_controller_check("game_profile")
        self.assertIn("Pad B", self.app.controller_check_rows[0][1])
        self.assertEqual(self.app.controller_check_rows[1][2], "Doppelte Gerätezuordnung")
        self.assertIn("Multitap fehlt", self.app.controller_check_summary)
        self.assertEqual(self.app.config, before)

    def test_button_event_identifies_logical_control_and_player(self):
        self.app._open_controller_test()
        self.app._controller_test_event(SimpleNamespace(instance_id=9, button=3),
                                       "BUTTON 3", {"cross_button": 3})
        self.assertIn("P1 · SDL #1 · Pad A", self.app.controller_test_device)
        self.assertIn("KREUZ / X", self.app.controller_test_message)

    def test_circle_hold_exits_only_after_threshold(self):
        self.app._open_controller_test()
        self.app.controller_test_exit = (9, 1)
        self.app.held_controller_buttons = {(9, 1): 10.0}
        with patch.object(self.app, "_back") as back, patch("novapsx.ui.time.monotonic", return_value=11.0):
            self.app._controller_test_tick()
            back.assert_not_called()
        with patch.object(self.app, "_back") as back, patch("novapsx.ui.time.monotonic", return_value=11.3):
            self.app._controller_test_tick()
            back.assert_called_once()

    def test_no_backend_is_not_marked_ready(self):
        from novapsx.launcher import LaunchError
        with patch("novapsx.ui.detect_emulator", side_effect=LaunchError("not found")):
            self.app._open_controller_check("controller")
        self.assertFalse(self.app.controller_check_rows[0][3])
        self.assertEqual(self.app.controller_check_rows[0][2], "Emulator-Zuordnung ungeprüft")

    def test_check_render_and_test_screen_with_pygame(self):
        try:
            import pygame
        except ImportError:
            self.skipTest("pygame unavailable")
        pygame.font.init()
        self.app.pg = pygame
        self.app.screen = pygame.Surface((960, 720))
        self.app._panel_cache = {}
        for attr, size in (("font_title", 44), ("font_large", 30),
                           ("font", 23), ("font_small", 17)):
            setattr(self.app, attr, pygame.font.SysFont("DejaVu Sans", size))
        self.check()
        for language in ("de", "en"):
            self.app.config["language"] = language
            self.app._draw_controller_check()
            self.app.controller_selection = 6
            self.app._draw_controller(960, 720)
            self.app._open_controller_test()
            self.app._controller_test_event(SimpleNamespace(instance_id=9, button=3),
                                           "BUTTON 3", {"cross_button": 3})
            self.app._draw_controller_test(960, 720)

    def test_refresh_failure_leaves_readable_check_screen(self):
        with patch.object(self.app, "_build_controller_check", side_effect=ValueError("test")), \
             self.assertLogs("novapsx.ui", level="ERROR"):
            self.app._open_controller_check("controller")
        self.assertEqual(self.app.state, "controller_check")
        self.assertEqual(self.app.controller_check_rows, ())
        self.assertEqual(self.app.controller_check_title, "Prüfung fehlgeschlagen")
