# SPDX-License-Identifier: GPL-3.0-only
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from novapsx.launcher import EmulatorSpec, launch_game, LaunchError
from novapsx.games import Game
import test_session_recovery


class DirectDiscTests(unittest.TestCase):
    setUp = test_session_recovery.SessionRecoveryTests.setUp
    assert_menu = test_session_recovery.SessionRecoveryTests.assert_menu

    def prepare_ui_disc(self):
        first = Game('Test', self.game.path.parent/'Test (Disc 1).chd', '.chd', 'SSD')
        first.path.write_bytes(b'media')
        self.app.room_game = first
        self.app.games = [first, self.game]
        playlist = self.game.path.parent/'Set.m3u'
        playlist.write_text(str(first.path)+'\n'+str(self.game.path)+'\n')
        self.stack.enter_context(patch('novapsx.ui.ensure_runtime_playlist', return_value=playlist))
        self.stack.enter_context(patch('novapsx.ui.detect_emulator', return_value=EmulatorSpec(
            'retroarch','retroarch',Path('/core/pcsx_rearmed_libretro.so'))))
        return playlist

    def test_ui_direct_selection_starts_playlist_with_initial_disc(self):
        playlist=self.prepare_ui_disc()
        self.app._launch_selected_game(self.game, use_multidisc_playlist=False)
        args=self.launch.call_args.args
        self.assertEqual(args[2],playlist)
        self.assertEqual(args[1]['_initial_disc_path'],str(self.game.path.resolve()))
        self.app.catalog.start_session.assert_called_once_with(self.app.room_game)
        self.assertEqual(self.app.state,'gameroom')
        self.assertFalse(self.app.background_work.paused)

    def test_normal_start_does_not_force_or_reset_disc(self):
        self.prepare_ui_disc()
        self.app._launch_selected_game(self.game)
        self.assertNotIn('_initial_disc_path',self.launch.call_args.args[1])

    def test_unsupported_backend_reports_limit_before_releasing_menu(self):
        self.prepare_ui_disc()
        self.stack.enter_context(patch('novapsx.ui.detect_emulator', return_value=EmulatorSpec(
            'duckstation','duckstation',None)))
        self.app._launch_selected_game(self.game,use_multidisc_playlist=False)
        self.launch.assert_not_called();self.app.pg.display.quit.assert_not_called()
        self.assertIn('PCSX-ReARMed',self.app.error)
        self.assertFalse(self.app.background_work.paused)

    def test_launcher_writes_record_before_process_and_keeps_playlist_argument(self):
        playlist=self.prepare_ui_disc();root=self.game.path.parent/'runtime'
        spec=EmulatorSpec('retroarch','retroarch',Path('/core/pcsx_rearmed_libretro.so'))
        process=Mock();process.pid=None;process.poll.return_value=0;process.wait.return_value=0
        def spawn(command,**kw):
            record=root/'saves'/'PCSX-ReARMed'/'Set.ldci'
            self.assertEqual(json.loads(record.read_text())['image_index'],1)
            self.assertEqual(command[-1],str(playlist))
            return process
        with patch('novapsx.launcher.novapsx_data_root',return_value=root), \
             patch('novapsx.launcher.validate_ps1_media'), \
             patch('novapsx.launcher.prepare_runtime_config',return_value=Path('/runtime.cfg')), \
             patch('novapsx.launcher.prepare_bios_check',return_value=''), \
             patch('novapsx.launcher.protect_memory_card_files',return_value=()), \
             patch('novapsx.launcher.subprocess.Popen',side_effect=spawn), \
             patch('novapsx.launcher._terminate_process_group',return_value=True):
            code=launch_game(spec,{'_initial_disc_path':str(self.game.path),'telemetry_enabled':False},playlist)
        self.assertEqual(code,0)

    def test_failed_record_write_never_starts_emulator(self):
        playlist=self.prepare_ui_disc();root=self.game.path.parent/'runtime'
        spec=EmulatorSpec('retroarch','retroarch',Path('/core/pcsx_rearmed_libretro.so'))
        with patch('novapsx.launcher.novapsx_data_root',return_value=root), \
             patch('novapsx.launcher.validate_ps1_media'), \
             patch('novapsx.launcher.prepare_runtime_config'), \
             patch('novapsx.launcher.prepare_bios_check',return_value=''), \
             patch('novapsx.launcher.protect_memory_card_files',return_value=()), \
             patch('novapsx.launcher.prepare_initial_disc',side_effect=OSError('full')), \
             patch('novapsx.launcher.subprocess.Popen') as popen:
            with self.assertRaises(LaunchError):
                launch_game(spec,{'_initial_disc_path':str(self.game.path)},playlist)
            popen.assert_not_called()
