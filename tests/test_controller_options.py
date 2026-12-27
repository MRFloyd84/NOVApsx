# SPDX-License-Identifier: GPL-3.0-only
"""Regressions for saved PS1 assignments and single-device double input."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from novapsx.controller_devices import ControllerDeviceError
from novapsx.games import Game
from novapsx.launcher import prepare_runtime_config, configure_duckstation_profile
from novapsx.ui import NovaPSXApp, PLAYSTATION_BUTTON_STEPS


class Pad:
    def __init__(self, name, guid, instance):
        self.name, self.guid, self.instance = name, guid, instance

    def get_name(self): return self.name
    def get_guid(self): return self.guid
    def get_instance_id(self): return self.instance
    def get_numaxes(self): return 6
    def get_numhats(self): return 1
    def get_axis(self, axis): return 0.0


def layout(pad, index=0):
    return {"enabled": True, "device_name": pad.name, "device_guid": pad.guid,
            "player_index": index, "cross_button": 0, "select_button": 6, "start_button": 7}


def app_for(pads, layouts):
    app = NovaPSXApp.__new__(NovaPSXApp)
    app.joysticks = pads
    app.config = {"emulator": copy.deepcopy(layouts), "input": {"custom": "retain"}}
    app.player_joysticks = {}
    app.config_path = Path("/unused")
    app.catalog = SimpleNamespace(record=lambda game: {"profile": {}})
    app._sync_controller_assignments()
    return app


GAME = Game("Test", Path("/games/Test.chd"), ".chd", "SSD")


class ControllerOptionsTests(unittest.TestCase):
    def wizard_finish(self, app, pad, player=1):
        app._start_controller_wizard(player, pad)
        app.controller_wizard_buttons = {
            key: index for index, (key, _) in enumerate(PLAYSTATION_BUTTON_STEPS)
        }
        app.controller_wizard_step = len(PLAYSTATION_BUTTON_STEPS) - 1
        app._advance_controller_wizard()

    def test_missing_guid_does_not_match_unrelated_index_or_same_name(self):
        old = Pad("Receiver", "old-guid", 1)
        replacement = Pad("Receiver", "new-guid", 2)
        app = app_for([replacement], {"playstation_layout": layout(old)})
        self.assertEqual(app.player_joysticks, {})
        with self.assertRaises(ControllerDeviceError):
            app._apply_launch_controller_assignments(GAME, copy.deepcopy(app.config["emulator"]))

    def test_valid_identity_survives_invalid_legacy_index(self):
        pad = Pad("Pad", "guid", 1)
        saved = layout(pad)
        saved["player_index"] = None
        app = app_for([pad], {"playstation_layout": saved})
        self.assertIs(app.player_joysticks[1], pad)

    def test_config_directory_failure_keeps_previous_mapping(self):
        pad = Pad("Pad", "guid", 1)
        app = app_for([pad], {"playstation_layout": layout(pad)})
        before = copy.deepcopy(app.config)
        with patch("novapsx.ui.save_config", side_effect=OSError("Permission denied")):
            self.wizard_finish(app, pad)
        self.assertEqual(app.config, before)
        self.assertIn("Permission denied", app.error)

    def test_name_only_legacy_identity_does_not_match_unrelated_index(self):
        app = app_for([Pad("Other", "other", 1)], {
            "playstation_layout": {"enabled": True, "device_name": "Missing", "player_index": 0}})
        self.assertEqual(app.player_joysticks, {})

    def test_identityless_legacy_mapping_still_uses_index(self):
        pad = Pad("Pad", "guid", 1)
        app = app_for([pad], {"playstation_layout": {"enabled": True, "player_index": 0}})
        self.assertIs(app.player_joysticks[1], pad)

    def test_missing_player_two_is_disconnected_without_overwriting_saved_mapping(self):
        one, two = Pad("One", "one", 1), Pad("Two", "two", 2)
        app = app_for([one], {"playstation_layout": layout(one), "player2_layout": layout(two)})
        settings = copy.deepcopy(app.config["emulator"])
        before = copy.deepcopy(app.config)
        app._apply_launch_controller_assignments(GAME, settings)
        self.assertFalse(settings["player2_layout"]["enabled"])
        self.assertEqual(settings["_controller_active_players"], [1])
        self.assertEqual(app.config, before)
        with tempfile.TemporaryDirectory() as raw:
            cfg = prepare_runtime_config(settings, home=Path(raw)).read_text()
        self.assertIn('input_libretro_device_p2 = "0"', cfg)
        self.assertNotIn('input_player2_joypad_index = "0"', cfg)

    def test_duplicate_game_port_cannot_send_one_press_to_two_players(self):
        one, two = Pad("One", "one", 1), Pad("Two", "two", 2)
        app = app_for([one, two], {"playstation_layout": layout(one), "player2_layout": layout(two, 1)})
        app.catalog = SimpleNamespace(record=lambda game: {"profile": {"controller_port_p2": 1}})
        settings = copy.deepcopy(app.config["emulator"])
        settings["controller_port_p2"] = 1
        with self.assertLogs(level="WARNING"):
            app._apply_launch_controller_assignments(GAME, settings)
        self.assertEqual(settings["_controller_active_players"], [1])
        self.assertFalse(settings["player2_layout"]["enabled"])
        self.assertTrue(app.config["emulator"]["player2_layout"]["enabled"])

    def test_two_real_devices_remain_enabled_after_order_changes(self):
        one, two = Pad("Pad", "one", 1), Pad("Pad", "two", 2)
        app = app_for([two, one], {"playstation_layout": layout(one), "player2_layout": layout(two, 1)})
        settings = copy.deepcopy(app.config["emulator"])
        app._apply_launch_controller_assignments(GAME, settings)
        self.assertEqual(settings["_controller_active_players"], [1, 2])
        self.assertEqual(settings["playstation_layout"]["player_index"], 1)
        self.assertEqual(settings["player2_layout"]["player_index"], 0)

    def test_four_distinct_devices_remain_enabled(self):
        pads = [Pad("Pad", str(i), i) for i in range(4)]
        layouts = {key: layout(pads[player-1], player-1)
                   for player, key in NovaPSXApp._controller_layout_keys()}
        app = app_for(list(reversed(pads)), layouts)
        settings = copy.deepcopy(app.config["emulator"])
        app._apply_launch_controller_assignments(GAME, settings)
        self.assertEqual(settings["_controller_active_players"], [1, 2, 3, 4])
        self.assertEqual([settings[key]["player_index"] for _, key in app._controller_layout_keys()], [3, 2, 1, 0])

    def test_udev_translation_and_disabled_ports_work_together(self):
        one, two = Pad("One", "one", 1), Pad("Two", "two", 2)
        app = app_for([two, one], {"playstation_layout": layout(one), "player2_layout": layout(two)})
        settings = copy.deepcopy(app.config["emulator"])
        with patch("novapsx.ui.enumerate_udev_pads", return_value=("pads",)), \
             patch("novapsx.ui.resolve_udev_index", side_effect=lambda pad, pads: 0 if pad is one else 1):
            app._apply_launch_controller_assignments(GAME, settings, emulator_name="retroarch")
        self.assertEqual(settings["playstation_layout"]["player_index"], 0)
        self.assertEqual(settings["player2_layout"]["player_index"], 1)

    def test_wizard_saves_actual_device_and_hotkeys_and_survives_reload(self):
        old, chosen = Pad("Old", "old", 1), Pad("Chosen", "chosen", 2)
        app = app_for([old, chosen], {"playstation_layout": layout(old)})
        with tempfile.TemporaryDirectory() as raw:
            app.config_path = Path(raw) / "config.json"
            self.wizard_finish(app, chosen)
            saved = json.loads(app.config_path.read_text())
            mapping = saved["emulator"]["playstation_layout"]
            self.assertEqual((mapping["device_guid"], mapping["player_index"]), ("chosen", 1))
            self.assertEqual(saved["emulator"]["exit_hotkey"], {"enable_button": 8, "exit_button": 9})
            self.assertEqual(saved["input"]["settings_button"], 9)
            self.assertEqual(saved["input"]["custom"], "retain")
            reloaded = app_for([chosen, old], saved["emulator"])
            settings = copy.deepcopy(reloaded.config["emulator"])
            reloaded._apply_launch_controller_assignments(GAME, settings)
            self.assertEqual(settings["playstation_layout"]["player_index"], 0)
            self.assertEqual(settings["playstation_layout"]["start_button"], 9)

    def test_failed_save_keeps_live_config_and_on_disk_config(self):
        old, chosen = Pad("Old", "old", 1), Pad("Chosen", "chosen", 2)
        app = app_for([old, chosen], {"playstation_layout": layout(old)})
        before = copy.deepcopy(app.config)
        with tempfile.TemporaryDirectory() as raw:
            app.config_path = Path(raw) / "config.json"
            app.config_path.write_text(json.dumps(before))
            with patch("novapsx.ui.save_config", side_effect=RuntimeError("Read-only filesystem")):
                self.wizard_finish(app, chosen)
            self.assertEqual(json.loads(app.config_path.read_text()), before)
        self.assertEqual(app.config, before)
        self.assertIs(app.player_joysticks[1], old)
        self.assertIn("Read-only", app.error)

    def test_unplugged_wizard_cannot_save_a_stale_selection(self):
        chosen = Pad("Chosen", "chosen", 2)
        app = app_for([chosen], {"playstation_layout": layout(chosen)})
        before = copy.deepcopy(app.config)
        app._start_controller_wizard(1, chosen)
        app.controller_wizard_step = len(PLAYSTATION_BUTTON_STEPS) - 1
        app.joysticks = []
        with patch("novapsx.ui.save_config") as save:
            app._advance_controller_wizard()
        save.assert_not_called()
        self.assertEqual(app.config, before)
        self.assertIn("getrennt", app.error)

    def test_moving_device_to_player_one_deactivates_old_slot_only(self):
        one, two, three = [Pad(name, name, i) for i, name in enumerate(("One", "Two", "Three"))]
        app = app_for([one, two, three], {"playstation_layout": layout(one),
                      "player2_layout": layout(two, 1), "player3_layout": layout(three, 2)})
        with patch("novapsx.ui.save_config"):
            self.wizard_finish(app, two)
        self.assertFalse(app.config["emulator"]["player2_layout"]["enabled"])
        self.assertEqual(app.config["emulator"]["player2_layout"]["device_guid"], "Two")
        self.assertTrue(app.config["emulator"]["player3_layout"]["enabled"])

    def test_trigger_axes_are_not_saved_as_right_stick_axes(self):
        chosen = Pad("Chosen", "chosen", 2)
        app = app_for([chosen], {"playstation_layout": layout(chosen)})
        app._start_controller_wizard(1, chosen)
        app.controller_wizard_buttons = {key: i for i, (key, _) in enumerate(PLAYSTATION_BUTTON_STEPS)}
        app.controller_wizard_buttons.pop("l2_button")
        app.controller_wizard_buttons.pop("r2_button")
        app.controller_wizard_buttons.update(l2_axis="+2", r2_axis="+5")
        app.controller_wizard_step = len(PLAYSTATION_BUTTON_STEPS) - 1
        with patch("novapsx.ui.save_config"):
            app._advance_controller_wizard()
        saved = app.config["emulator"]["playstation_layout"]
        self.assertEqual((saved["right_x_axis"], saved["right_y_axis"]), (3, 4))
        self.assertEqual(saved["dpad_hat"], 0)
        self.assertNotIn("dpad_x_axis", saved)

    def test_same_device_keeps_existing_valid_stick_mapping(self):
        chosen = Pad("Chosen", "chosen", 2)
        saved = layout(chosen)
        saved.update(left_x_axis=1, left_y_axis=0, right_x_axis=3, right_y_axis=2)
        app = app_for([chosen], {"playstation_layout": saved})
        with patch("novapsx.ui.save_config"):
            self.wizard_finish(app, chosen)
        current = app.config["emulator"]["playstation_layout"]
        self.assertEqual([current[key] for key in ("left_x_axis", "left_y_axis", "right_x_axis", "right_y_axis")], [1, 0, 3, 2])

    def test_duckstation_disables_unassigned_physical_ports(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "settings.ini"
            configure_duckstation_profile(path, {"players": 2, "_controller_active_players": [1]})
            content = path.read_text()
        self.assertIn("[Pad2]\nType = None", content)


if __name__ == "__main__":
    unittest.main()
