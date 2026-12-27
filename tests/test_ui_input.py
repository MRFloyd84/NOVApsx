# SPDX-License-Identifier: GPL-3.0-only
import queue
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path

from novapsx.games import Game
from novapsx.launcher import retroarch_playstation_bindings
from novapsx.ui import (
    GAME_PROFILE_COUNT,
    NovaPSXApp,
    _RefreshResult,
    axis_navigation_delta,
    playstation_button_conflict,
)


class FakeFont:
    def size(self, text):
        return (len(text) * 10, 20)


class FakeJoystick:
    def __init__(self, name, guid, instance_id):
        self.name = name
        self.guid = guid
        self.instance_id = instance_id

    def get_name(self):
        return self.name

    def get_guid(self):
        return self.guid

    def get_instance_id(self):
        return self.instance_id

    def get_numaxes(self):
        return 8

    def get_axis(self, index):
        return -1.0 if index in (4, 5) else 0.0

    def get_numhats(self):
        return 0


class AxisNavigationTests(unittest.TestCase):
    def test_profile_count_matches_fields_plus_back_row(self):
        app = NovaPSXApp.__new__(NovaPSXApp)
        fields = dict(app._profile_values())

        self.assertEqual(GAME_PROFILE_COUNT, len(fields) + 2)
        self.assertEqual(fields["audio_latency_ms"], (64, 96, 128, 48))

    def test_controller_menu_can_toggle_hardware_test_mode(self):
        app = NovaPSXApp.__new__(NovaPSXApp)
        app.config = {"emulator": {}, "performance": {"hardware_test_mode": False}}
        app.game_graphics_selection = 7
        app._save_option = lambda _status: None

        app._adjust_game_graphics(1)

        self.assertTrue(app.config["performance"]["hardware_test_mode"])

    def test_ellipsize_never_draws_into_zero_width(self):
        self.assertEqual(NovaPSXApp._ellipsize(FakeFont(), "Beschreibung", 0), "")
        self.assertEqual(NovaPSXApp._ellipsize(FakeFont(), "Beschreibung", 35), "Be…")

    def test_left_stick_and_axis_dpad_are_supported(self):
        self.assertEqual(axis_navigation_delta(0, -0.9, 0), (-1, 0, -1))
        self.assertEqual(axis_navigation_delta(1, 0.9, 0), (0, 1, 1))
        self.assertEqual(axis_navigation_delta(6, 0.9, 0), (1, 0, 1))
        self.assertEqual(axis_navigation_delta(7, -0.9, 0), (0, -1, -1))

    def test_held_axis_does_not_repeat_until_recentered(self):
        self.assertEqual(axis_navigation_delta(0, 0.9, 1), (0, 0, 1))
        self.assertEqual(axis_navigation_delta(0, 0.1, 1), (0, 0, 0))
        self.assertEqual(axis_navigation_delta(0, 0.9, 0), (1, 0, 1))

    def test_trigger_and_small_movements_are_ignored(self):
        self.assertEqual(axis_navigation_delta(4, 1.0, 0), (0, 0, 0))
        self.assertEqual(axis_navigation_delta(0, 0.3, 0), (0, 0, 0))

    def test_home_recent_detail_shows_latest_title_or_clear_empty_state(self):
        self.assertEqual(NovaPSXApp._recent_home_detail([]), "Noch kein Spiel gestartet")
        recent = [SimpleNamespace(title="Tekken 2")]
        self.assertEqual(NovaPSXApp._recent_home_detail(recent), "Tekken 2")


class ControllerMappingTests(unittest.TestCase):
    def test_player_one_device_picker_starts_on_controller_used_to_confirm(self):
        app = NovaPSXApp.__new__(NovaPSXApp)
        twin = FakeJoystick("Twin USB Joystick", "twin", 20)
        eightbitdo = FakeJoystick(
            "8BitDo Ultimate Wireless / Pro 2 Wired Controller", "eightbitdo", 22
        )
        app.joysticks = [twin, eightbitdo]
        app.player_joysticks = {1: twin}
        app.last_active_controller_instance_id = 22

        app._open_controller_devices(1)

        self.assertEqual(app.controller_device_selection, 1)
        self.assertEqual(app.state, "controller_devices")

    def test_game_uses_guid_matched_third_device_instead_of_default_port_one(self):
        app = NovaPSXApp.__new__(NovaPSXApp)
        app.joysticks = [
            FakeJoystick("Twin USB Joystick", "twin-a", 20),
            FakeJoystick("Twin USB Joystick", "twin-b", 21),
            FakeJoystick("8BitDo Controller", "8bitdo", 22),
        ]
        app.config = {"emulator": {"playstation_layout": {
            "enabled": True, "device_name": "8BitDo Controller",
            "device_guid": "8bitdo", "player_index": 0,
            "cross_button": 0,
        }}}
        game = Game("Test", Path("/games/Test.chd"), ".chd", "SSD")
        profile = {}
        app.catalog = SimpleNamespace(record=lambda _game: {"profile": profile})
        settings = {"controller_port_p1": 1, "playstation_layout": {
            "enabled": True, "cross_button": 5, "player_index": 0,
        }}

        app._apply_launch_controller_assignments(game, settings)

        self.assertEqual(settings["playstation_layout"]["player_index"], 2)
        self.assertEqual(settings["playstation_layout"]["cross_button"], 5)
        self.assertIn('input_player1_joypad_index = "2"',
                      retroarch_playstation_bindings(settings["playstation_layout"]))
        profile["controller_port_p1"] = 1
        app._apply_launch_controller_assignments(game, settings)
        self.assertEqual(settings["playstation_layout"]["player_index"], 0)

    def test_analog_triggers_can_complete_wizard_without_overwriting_other_layouts(self):
        app = NovaPSXApp.__new__(NovaPSXApp)
        stick = FakeJoystick("8BitDo Adapter", "guid-adapter", 23)
        old = {"enabled": True, "l2_button": 8, "r2_button": 9, "custom": "keep"}
        app.joysticks = [stick]
        app.player_joysticks = {1: stick}
        app.config = {"emulator": {"playstation_layout": old, "player2_layout": {"enabled": True}}, "input": {}}
        app.config_path = Path("/unused")
        app._sync_controller_assignments = lambda: None
        app._start_controller_wizard(1, stick)
        for button in range(6):
            app._capture_controller_button(button)
        self.assertEqual(app.controller_wizard_step, 6)
        app._capture_controller_axis(4, -0.75)
        self.assertEqual(app.controller_wizard_step, 6)  # Not pressed yet.
        app._capture_controller_axis(4, 1.0)
        app._capture_controller_axis(5, 1.0)
        for button in range(6, 8):
            app._capture_controller_button(button)
        with patch("novapsx.ui.save_config"):
            app._capture_controller_button(8)
            app._capture_controller_button(9)
        layout = app.config["emulator"]["playstation_layout"]
        self.assertEqual((layout["l2_axis"], layout["r2_axis"]), ("+4", "+5"))
        self.assertNotIn("l2_button", layout)
        self.assertNotIn("r2_button", layout)
        self.assertNotIn("dpad_hat", layout)
        self.assertEqual((layout["dpad_x_axis"], layout["dpad_y_axis"]), (6, 7))
        self.assertEqual(layout["custom"], "keep")
        self.assertTrue(app.config["emulator"]["player2_layout"]["enabled"])

    def test_playstation_buttons_must_be_distinct(self):
        captured = {"cross_button": 2, "circle_button": 1}
        self.assertTrue(playstation_button_conflict(1, captured))
        self.assertFalse(playstation_button_conflict(3, captured))

    def test_saved_guids_restore_players_after_device_order_changes(self):
        app = NovaPSXApp.__new__(NovaPSXApp)
        first = FakeJoystick("Pad", "guid-player-2", 21)
        second = FakeJoystick("Pad", "guid-player-1", 22)
        app.joysticks = [first, second]
        app.config = {
            "emulator": {
                "playstation_layout": {
                    "enabled": True,
                    "device_name": "Pad",
                    "device_guid": "guid-player-1",
                    "player_index": 0,
                },
                "player2_layout": {
                    "enabled": True,
                    "device_name": "Pad",
                    "device_guid": "guid-player-2",
                    "player_index": 1,
                },
            }
        }
        app.player_joysticks = {}

        app._sync_controller_assignments()

        self.assertIs(app.player_joysticks[1], second)
        self.assertIs(app.player_joysticks[2], first)
        self.assertEqual(app.config["emulator"]["playstation_layout"]["player_index"], 1)
        self.assertEqual(app.config["emulator"]["player2_layout"]["player_index"], 0)


class FakeCatalog:
    def __init__(self):
        self.synced = []

    def sync(self, games):
        self.synced.append(list(games))

    def recent(self, games):
        return list(games)

    def today_then(self, games):
        return f"{len(list(games))} Spiele geprüft"


class RefreshCommitTests(unittest.TestCase):
    def test_worker_result_is_committed_as_one_ui_snapshot(self):
        app = NovaPSXApp.__new__(NovaPSXApp)
        game = Game("Wipeout", Path("/games/Wipeout.chd"), ".chd", "SSD")
        app._refresh_results = queue.SimpleQueue()
        app._refresh_results.put(
            _RefreshResult(
                drives=[],
                roots=(("/games", "SSD"),),
                games=[game],
                scanned=True,
                scanned_at=42.0,
                status="1 Spiel",
            )
        )
        app.catalog = FakeCatalog()
        app.drives = []
        app.games = []
        app.library_games = []
        app.library_variant_counts = {}
        app.game_selection = 0
        app.scroll = 0
        app._library_roots = ()
        app._library_scan_complete = False
        app._library_last_scan = 0.0
        app._refresh_force_pending = False
        app.busy = True
        app.error = ""

        app._apply_refresh_results()

        self.assertEqual(app.games, [game])
        self.assertEqual(app.library_games, [game])
        self.assertEqual(app.catalog.synced, [[game]])
        self.assertEqual(app._library_last_scan, 42.0)
        self.assertEqual(app.today_then_text, "1 Spiele geprüft")
        self.assertFalse(app.busy)


if __name__ == "__main__":
    unittest.main()
