# SPDX-License-Identifier: GPL-3.0-only
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from novapsx.controller_devices import (
    ControllerDeviceError, UdevPad, _openable_pad, enumerate_udev_pads, resolve_udev_index,
)
from novapsx.games import Game
from novapsx.ui import NovaPSXApp


NAME = '8BitDo Ultimate Wireless / Pro 2 Wired Controller'
GUID = '030002afc82d00000631000014010000'


class Joystick:
    def __init__(self, name=NAME, guid=GUID, instance=22):
        self.name, self.guid, self.instance = name, guid, instance

    def get_name(self):
        return self.name

    def get_guid(self):
        return self.guid

    def get_instance_id(self):
        return self.instance


class ControllerDeviceTests(unittest.TestCase):
    def setUp(self):
        self.pads = (UdevPad('/dev/input/event8', NAME, 0x2dc8, 0x3106),
                     UdevPad('/dev/input/event1', 'Twin USB Joystick', 0x20bc, 0x5500),
                     UdevPad('/dev/input/event2', 'Twin USB Joystick', 0x20bc, 0x5500))

    def test_exact_event_path_beats_numeric_device_order(self):
        self.assertEqual(resolve_udev_index(Joystick(), self.pads,
                                           device_path='/dev/input/event8'), 0)
        self.assertEqual(resolve_udev_index(Joystick(), self.pads,
                                           device_path='/dev/input/event2'), 2)

    @patch('novapsx.controller_devices.sdl_joystick_path', return_value=None)
    def test_unique_identity_fallback_on_older_sdl(self, _path):
        self.assertEqual(resolve_udev_index(Joystick(), self.pads), 0)
        self.assertEqual(resolve_udev_index(Joystick(), tuple(reversed(self.pads))), 2)

    @patch('novapsx.controller_devices.sdl_joystick_path', return_value=None)
    def test_identical_devices_are_not_guessed(self, _path):
        with self.assertRaises(ControllerDeviceError):
            resolve_udev_index(Joystick('Twin USB Joystick', '0300ef68bc2000000055000011010000'), self.pads)

    @patch('novapsx.controller_devices.sdl_joystick_path', return_value=None)
    def test_vendor_product_mismatch_is_rejected(self, _path):
        with self.assertRaises(ControllerDeviceError):
            resolve_udev_index(Joystick(guid='030002afc82d00009999000014010000'), self.pads)

    def test_disconnected_path_does_not_fall_back_to_same_named_device(self):
        with self.assertRaises(ControllerDeviceError):
            resolve_udev_index(Joystick(), self.pads, device_path='/dev/input/event99')

    @patch('novapsx.controller_devices.os.close')
    @patch('novapsx.controller_devices.fcntl.ioctl', side_effect=OSError('unplugged'))
    @patch('novapsx.controller_devices.os.open', return_value=12)
    def test_failed_capability_query_closes_descriptor(self, _open, _ioctl, close):
        self.assertFalse(_openable_pad('/dev/input/event8'))
        close.assert_called_once_with(12)

    def test_libudev_order_is_used_and_keyboard_nodes_are_filtered(self):
        lib = Mock()
        lib.udev_new.return_value = 1
        lib.udev_enumerate_new.return_value = 2
        lib.udev_enumerate_add_match_property.return_value = 0
        lib.udev_enumerate_add_match_subsystem.return_value = 0
        lib.udev_enumerate_scan_devices.return_value = 0
        lib.udev_enumerate_get_list_entry.return_value = 10
        lib.udev_list_entry_get_next.side_effect = [11, 12, None]
        lib.udev_list_entry_get_name.side_effect = [b'/sys/input12/event8', b'/sys/input13/event9', b'/sys/input1/event1']
        lib.udev_device_new_from_syspath.side_effect = [20, 21, 22]
        lib.udev_device_get_devnode.side_effect = [b'/dev/input/event8', b'/dev/input/event9', b'/dev/input/event1']
        def read(path, *args, **kwargs):
            if path.name == 'name':
                return NAME if 'input12' in str(path) else 'Twin USB Joystick'
            if path.name == 'vendor':
                return '2dc8' if 'input12' in str(path) else '20bc'
            return '3106' if 'input12' in str(path) else '5500'
        with patch('novapsx.controller_devices.ctypes.CDLL', return_value=lib), \
             patch('novapsx.controller_devices._openable_pad', side_effect=[True, False, True]), \
             patch.object(Path, 'read_text', read):
            self.assertEqual(enumerate_udev_pads(), (self.pads[0], self.pads[1]))
        lib.udev_enumerate_add_match_property.assert_called_once_with(2, b'ID_INPUT_JOYSTICK', b'1')
        lib.udev_enumerate_unref.assert_called_once_with(2)
        lib.udev_unref.assert_called_once_with(1)
        self.assertEqual(lib.udev_device_unref.call_count, 3)

    def app(self):
        app = NovaPSXApp.__new__(NovaPSXApp)
        app.joysticks = [Joystick('Twin USB Joystick', 'twin-a', 20),
                         Joystick('Twin USB Joystick', 'twin-b', 21), Joystick()]
        layout = {'enabled': True, 'device_name': NAME, 'device_guid': GUID,
                  'player_index': 2, 'cross_button': 0, 'select_button': 6, 'start_button': 7}
        app.config = {'emulator': {'playstation_layout': layout.copy()}}
        app.catalog = SimpleNamespace(record=lambda game: {'profile': {}})
        settings = {'playstation_layout': layout.copy()}
        return app, settings

    @patch('novapsx.ui.enumerate_udev_pads')
    @patch('novapsx.controller_devices.sdl_joystick_path', return_value='/dev/input/event8')
    def test_launch_translates_sdl_two_to_udev_zero_without_changing_profile(self, _path, enumerate_pads):
        enumerate_pads.return_value = self.pads
        app, settings = self.app()
        game = Game('Tekken 3', Path('/games/Tekken.chd'), '.chd', 'SSD')
        app._apply_launch_controller_assignments(game, settings, emulator_name='retroarch')
        self.assertEqual(settings['playstation_layout']['player_index'], 0)
        self.assertEqual(app.config['emulator']['playstation_layout']['player_index'], 2)
        self.assertEqual(settings['playstation_layout']['select_button'], 6)
        self.assertEqual(settings['playstation_layout']['start_button'], 7)
        self.assertEqual(settings['playstation_layout']['cross_button'], 0)

    @patch('novapsx.ui.enumerate_udev_pads')
    def test_duckstation_and_sdl2_keep_sdl_index(self, enumerate_pads):
        for emulator, driver in [('duckstation', 'udev'), ('retroarch', 'sdl2')]:
            app, settings = self.app()
            settings['joypad_driver'] = driver
            game = Game('Tekken 3', Path('/games/Tekken.chd'), '.chd', 'SSD')
            app._apply_launch_controller_assignments(game, settings, emulator_name=emulator)
            self.assertEqual(settings['playstation_layout']['player_index'], 2)
        enumerate_pads.assert_not_called()

    @patch('novapsx.ui.enumerate_udev_pads')
    @patch('novapsx.controller_devices.sdl_joystick_path', return_value='/dev/input/event2')
    def test_explicit_port_override_selects_then_translates_controller(self, _path, enumerate_pads):
        enumerate_pads.return_value = self.pads
        app, settings = self.app()
        app.catalog = SimpleNamespace(record=lambda game: {'profile': {'controller_port_p1': 2}})
        settings['controller_port_p1'] = 2
        game = Game('Tekken 3', Path('/games/Tekken.chd'), '.chd', 'SSD')
        app._apply_launch_controller_assignments(game, settings, emulator_name='retroarch')
        self.assertEqual(settings['playstation_layout']['player_index'], 2)

    @patch('novapsx.ui.launch_game')
    @patch('novapsx.ui.prepare_bios_check', return_value='')
    @patch('novapsx.ui.detect_emulator', return_value=SimpleNamespace(name='retroarch'))
    @patch('novapsx.ui.prepare_ps1_launch_settings', side_effect=lambda settings, *args: settings)
    def test_resolution_error_returns_to_menu_without_starting_emulator(self, _prepare, _detect, _bios, launch):
        app, settings = self.app()
        app.room_game = None
        app.error = ''
        app.catalog = SimpleNamespace(record=lambda game: {}, effective_settings=lambda *args: settings)
        app._apply_launch_controller_assignments = Mock(side_effect=ControllerDeviceError('Nicht eindeutig'))
        game = Game('Tekken 3', Path('/games/Tekken.chd'), '.chd', 'SSD')
        app._launch_selected_game(game)
        self.assertEqual(app.error, 'Nicht eindeutig')
        launch.assert_not_called()
