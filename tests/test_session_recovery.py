# SPDX-License-Identifier: GPL-3.0-only
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from novapsx.games import Game
from novapsx.launcher import LaunchError
from novapsx.session import GameplayWorkGate
from novapsx.ui import NovaPSXApp


class SessionRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.game = Game('Test', root/'Test.chd', '.chd', 'SSD')
        self.game.path.write_bytes(b'media')
        self.app = app = NovaPSXApp.__new__(NovaPSXApp)
        app.config = {'emulator': {}, 'display': {}, 'library': {'diagnostic_logs': True}}
        app.catalog = Mock()
        app.catalog.path = root/'catalog.json'
        app.catalog.effective_settings.return_value = {}
        app.catalog.record.return_value = {}
        app.catalog.finish_session.return_value = {}
        app.catalog.recent.return_value = []
        app.room_game = None
        app.games = app.library_games = [self.game]
        app.background_work = GameplayWorkGate()
        app.state = 'games'
        app.error = ''
        app.pg = Mock()
        app.menu_music = Mock()
        app.joysticks = []
        app.axis_directions = {}; app.axis_repeat_at = {}
        app.held_hats = {}; app.hat_repeat_at = {}
        for name in ('_draw','_present','_open_display','_open_joysticks','refresh_async','_apply_launch_controller_assignments'):
            setattr(app, name, Mock())
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch('novapsx.ui.prepare_ps1_launch_settings', side_effect=lambda settings,*args: settings))
        self.stack.enter_context(patch('novapsx.ui.prepare_bios_check', return_value=''))
        self.stack.enter_context(patch('novapsx.ui.detect_emulator', return_value=SimpleNamespace(name='retroarch')))
        self.stack.enter_context(patch('novapsx.ui.validate_ps1_media'))
        self.stack.enter_context(patch('novapsx.ui.ensure_runtime_playlist', return_value=self.game.path))
        self.manager = self.stack.enter_context(patch('novapsx.ui.PerformanceManager')).return_value
        self.manager.emulator_settings.side_effect = lambda settings: settings
        self.launch = self.stack.enter_context(patch('novapsx.ui.launch_game', return_value=0))
        self.stack.enter_context(patch('novapsx.ui.parse_performance_log', return_value={}))
        self.stack.enter_context(patch('novapsx.ui.read_system_health', return_value=SimpleNamespace(temperature_c=None)))
        self.stack.enter_context(patch('novapsx.ui.logging.getLogger'))

    def assert_menu(self):
        self.assertEqual(self.app.state, 'games')
        self.assertFalse(self.app.background_work.paused)

    def test_start_session_write_failure_never_releases_display(self):
        self.app.catalog.start_session.side_effect = OSError('full')
        self.app._launch_selected_game(self.game)
        self.assert_menu()
        self.launch.assert_not_called()
        self.app.pg.display.quit.assert_not_called()

    def test_log_directory_failure_returns_without_emulator_start(self):
        (self.app.catalog.path.parent/'logs').write_text('not a directory')
        self.app._launch_selected_game(self.game)
        self.assert_menu()
        self.launch.assert_not_called()
        self.app.catalog.finish_session.assert_called_once()
        self.app.pg.display.quit.assert_not_called()

    def test_catalog_finish_failure_does_not_block_menu_controller_or_music(self):
        self.app.catalog.finish_session.side_effect = OSError('readonly')
        self.app._launch_selected_game(self.game)
        self.assert_menu()
        self.app._open_joysticks.assert_called_once()
        self.app.menu_music.start.assert_called_once()
        self.assertIn('Statistik nicht gespeichert', self.app.error)
        self.manager.stop.assert_called_once()

    def test_emulator_launch_failure_returns_and_records_once(self):
        self.launch.side_effect = LaunchError('failed')
        self.app._launch_selected_game(self.game)
        self.assert_menu()
        self.app.catalog.finish_session.assert_called_once()
        args = self.app.catalog.finish_session.call_args.args
        self.assertEqual(args[2], 127)
        self.assertTrue(args[3]['returned_to_menu'])
        self.app.menu_music.start.assert_called_once()

    def test_nonzero_emulator_exit_returns_with_error(self):
        self.launch.return_value = 139
        self.app._launch_selected_game(self.game)
        self.assert_menu()
        self.assertIn('139', self.app.error)
        self.assertEqual(self.app.catalog.finish_session.call_args.args[2], 139)

    def test_music_failure_does_not_prevent_next_game(self):
        self.app.menu_music.start.side_effect = OSError('alsa')
        for _ in range(2):
            self.app._launch_selected_game(self.game)
            self.assert_menu()
        self.assertEqual(self.launch.call_count, 2)

    def test_performance_cleanup_failure_still_restores_menu(self):
        self.manager.stop.side_effect = OSError('helper')
        self.app._launch_selected_game(self.game)
        self.assert_menu()
        self.app._open_joysticks.assert_called_once()

    def test_preparation_failure_does_not_escape_event_loop(self):
        self.app.catalog.effective_settings.side_effect = OSError('catalog')
        self.app._launch_selected_game(self.game)
        self.assert_menu()
        self.launch.assert_not_called()
        self.assertIn('Spielstart abgebrochen', self.app.error)

    def test_failed_display_return_is_recorded_as_failure(self):
        self.app._open_display.side_effect = OSError('drm')
        self.app._launch_selected_game(self.game)
        self.assert_menu()
        self.assertFalse(self.app.catalog.finish_session.call_args.args[3]['returned_to_menu'])
        self.app.menu_music.start.assert_not_called()
