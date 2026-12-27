# SPDX-License-Identifier: GPL-3.0-only
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from novapsx.game_intro import (IntroCleanupError, SkipButton, controller_identity,
    play_game_intro, skip_input, stop_player, video_path)
from novapsx.ui import NovaPSXApp


class GameIntroTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.clip=Path(self.temp.name)/'game_intro.mp4';self.clip.write_bytes(b'synthetic')
        self.settings={'enabled':True,'path':str(self.clip),'volume':70}

    def test_disabled_or_missing_intro_never_starts_player(self):
        with patch('novapsx.game_intro.subprocess.Popen') as spawn:
            self.assertEqual(play_game_intro({'enabled':False},{},Mock())['game_intro'],'disabled')
            self.assertEqual(play_game_intro({'path':str(self.clip.parent/'missing')},{},Mock())['game_intro'],'missing')
        spawn.assert_not_called()

    def test_missing_mpv_does_not_block_launch(self):
        with patch('novapsx.game_intro.shutil.which',return_value=None):
            self.assertEqual(play_game_intro(self.settings,{},Mock())['game_intro'],'unavailable')

    def process(self):
        process=Mock();process.poll.return_value=0;process.returncode=0
        return process

    def test_player_keeps_config_scripts_and_boot_intro_separate(self):
        process=self.process()
        with patch('novapsx.game_intro.shutil.which',return_value='/usr/bin/mpv'), \
             patch('novapsx.game_intro.subprocess.Popen',return_value=process) as spawn:
            result=play_game_intro(self.settings,{'audio_device':'plughw:1,0','game_volume':50},Mock())
        self.assertEqual(result['game_intro'],'played')
        cmd=spawn.call_args.args[0]
        self.assertIn('--no-config',cmd);self.assertIn('--load-scripts=no',cmd)
        self.assertIn('--audio-device=alsa/plughw:1,0',cmd);self.assertIn('--volume=35',cmd)
        self.assertEqual(cmd[-1],str(self.clip));self.assertNotIn('--loop-file=inf',cmd)

    def test_bad_intro_volume_does_not_abort_game_launch(self):
        process=self.process()
        with patch('novapsx.game_intro.shutil.which',return_value='mpv'), \
             patch('novapsx.game_intro.subprocess.Popen',return_value=process) as spawn:
            result=play_game_intro({**self.settings,'volume':'bad'},{},Mock())
        self.assertEqual(result['game_intro'],'played')
        self.assertIn('--volume=70',spawn.call_args.args[0])

    def test_intro_matches_configured_game_mode_instead_of_preferred_4k(self):
        process=self.process()
        for width,height,hz in ((1920,1080,60),(1280,720,50),(1920,1080,59.94)):
            with patch('novapsx.game_intro.shutil.which',return_value='mpv'), \
                 patch('novapsx.game_intro.subprocess.Popen',return_value=process) as spawn:
                play_game_intro({**self.settings,'diagnostic_log':False},
                    {'output_width':width,'output_height':height,'output_refresh_hz':hz},Mock())
            self.assertIn(f'--drm-mode={width}x{height}@{hz:g}',spawn.call_args.args[0])

    def test_unconfigured_or_invalid_mode_does_not_build_invalid_mpv_option(self):
        process=self.process()
        for settings in ({},{'output_width':'bad'},{'output_width':1920,'output_height':1080,'output_refresh_hz':float('nan')}):
            with patch('novapsx.game_intro.shutil.which',return_value='mpv'), \
                 patch('novapsx.game_intro.subprocess.Popen',return_value=process) as spawn:
                play_game_intro({**self.settings,'diagnostic_log':False},settings,Mock())
            self.assertFalse(any(arg.startswith('--drm-mode=') for arg in spawn.call_args.args[0]))

    def test_native_log_is_retained_for_diagnosis(self):
        process=self.process()
        with patch('novapsx.game_intro.shutil.which',return_value='mpv'), \
             patch('novapsx.game_intro.subprocess.Popen',return_value=process) as spawn:
            result=play_game_intro(self.settings,{'data_root':str(self.clip.parent/'data')},Mock())
        expected=self.clip.parent/'data/logs/game-intro.log'
        self.assertEqual(result['game_intro_log'],str(expected))
        self.assertIn('--log-file='+str(expected),spawn.call_args.args[0])

    def test_log_directory_failure_does_not_block_video(self):
        process=self.process();blocked=self.clip.parent/'not-a-directory';blocked.write_text('file')
        with patch('novapsx.game_intro.shutil.which',return_value='mpv'), \
             patch('novapsx.game_intro.subprocess.Popen',return_value=process):
            result=play_game_intro(self.settings,{'data_root':str(blocked)},Mock())
        self.assertEqual(result['game_intro'],'played');self.assertNotIn('game_intro_log',result)

    def test_decode_failure_continues_instead_of_raising(self):
        process=self.process();process.returncode=2;process.poll.return_value=2
        with patch('novapsx.game_intro.shutil.which',return_value='mpv'), \
             patch('novapsx.game_intro.subprocess.Popen',return_value=process):
            self.assertEqual(play_game_intro(self.settings,{},Mock())['game_intro'],'failed')

    def test_spawn_error_is_nonfatal(self):
        with patch('novapsx.game_intro.shutil.which',return_value='mpv'), \
             patch('novapsx.game_intro.subprocess.Popen',side_effect=OSError('missing')):
            self.assertEqual(play_game_intro(self.settings,{},Mock())['game_intro'],'failed')

    def test_watchdog_stops_stuck_video(self):
        process=self.process();process.poll.side_effect=[None,None]
        with patch('novapsx.game_intro.shutil.which',return_value='mpv'), \
             patch('novapsx.game_intro.subprocess.Popen',return_value=process), \
             patch('novapsx.game_intro.time.monotonic',side_effect=[0,11]):
            self.assertEqual(play_game_intro(self.settings,{},Mock())['game_intro'],'timeout')
        process.terminate.assert_called_once()

    def test_skip_releases_player_before_return(self):
        from contextlib import contextmanager
        @contextmanager
        def input_context(*args):yield lambda:True
        process=self.process();process.poll.side_effect=[None,None]
        with patch('novapsx.game_intro.shutil.which',return_value='mpv'), \
             patch('novapsx.game_intro.subprocess.Popen',return_value=process), \
             patch('novapsx.game_intro.skip_input',input_context):
            self.assertEqual(play_game_intro(self.settings,{},Mock())['game_intro'],'skipped')
        process.terminate.assert_called_once();process.wait.assert_called_once()

    def test_stubborn_player_is_killed_and_reaped(self):
        process=self.process();process.poll.return_value=None
        process.wait.side_effect=[subprocess.TimeoutExpired('mpv',1),0]
        stop_player(process);process.kill.assert_called_once();self.assertEqual(process.wait.call_count,2)

    def test_unkillable_player_aborts_instead_of_overlapping_emulator(self):
        process=self.process();process.poll.return_value=None
        process.wait.side_effect=subprocess.TimeoutExpired('mpv',1)
        with self.assertRaises(IntroCleanupError):stop_player(process)

    def test_permission_error_during_cleanup_cannot_be_ignored(self):
        process=self.process();process.poll.return_value=None;process.terminate.side_effect=PermissionError()
        with self.assertRaises(IntroCleanupError):stop_player(process)

    def test_skip_arms_only_after_launch_button_released(self):
        joystick=Mock();joystick.get_button.side_effect=[1,1,0,1]
        read=SkipButton(Mock(),joystick,2)
        self.assertEqual([read() for _ in range(4)],[False,False,False,True])
        joystick.get_button.assert_called_with(2)

    def test_controller_disconnect_does_not_abort_intro(self):
        joystick=Mock();joystick.get_button.side_effect=OSError('disconnected')
        read=SkipButton(Mock(),joystick,0);self.assertFalse(read());self.assertFalse(read())

    def test_sdl_identity_does_not_reuse_udev_player_index(self):
        joystick=Mock();joystick.get_guid.return_value='guid';joystick.get_name.return_value='pad'
        settings={'_launch_p1_sdl_index':0,'playstation_layout':{'player_index':2,'cross_button':3}}
        with patch('novapsx.game_intro.sdl_joystick_path',return_value='/dev/input/event8'):
            identity=controller_identity([joystick],settings)
        self.assertEqual(identity,{'guid':'guid','name':'pad','path':'/dev/input/event8','button':3})

    def test_ambiguous_unassigned_controllers_are_not_guessed(self):
        self.assertIsNone(controller_identity([Mock(),Mock()],{}))

    def test_dummy_input_restores_driver_even_after_initialization_failure(self):
        pg=Mock();pg.display.init.side_effect=RuntimeError('SDL failed')
        with patch.dict(os.environ,{'SDL_VIDEODRIVER':'kmsdrm'}):
            with skip_input(pg,{'guid':'g','name':'n','path':None,'button':0}) as skip:
                self.assertFalse(skip())
            self.assertEqual(os.environ['SDL_VIDEODRIVER'],'kmsdrm')
        pg.display.quit.assert_called_once();pg.joystick.quit.assert_called_once()

    def test_dummy_input_does_not_pick_duplicate_guids(self):
        pg=Mock();pg.joystick.get_count.return_value=2
        joystick=Mock();joystick.get_guid.return_value='g';joystick.get_name.return_value='n'
        pg.joystick.Joystick.return_value=joystick
        with skip_input(pg,{'guid':'g','name':'n','path':None,'button':0}) as skip:
            self.assertFalse(skip())
        joystick.get_button.assert_not_called()

    def test_toggle_is_independent_of_boot_and_menu_music(self):
        app=NovaPSXApp.__new__(NovaPSXApp);app.config={'display':{},'menu_music':{'enabled':True}}
        app.menu_graphics_selection=4;app._save_option=Mock();app._adjust_menu_graphics(1)
        self.assertFalse(app.config['game_intro']['enabled']);self.assertTrue(app.config['menu_music']['enabled'])
        app._adjust_menu_graphics(1);self.assertTrue(app.config['game_intro']['enabled'])

    def test_relative_path_is_project_based_not_current_directory(self):
        with patch('novapsx.game_intro.PROJECT_ROOT',Path('/opt/novapsx')):
            self.assertEqual(video_path({}),Path('/opt/novapsx/media/game_intro.mp4'))

    def test_actual_synthetic_player_exits_before_function_returns(self):
        player=self.clip.parent/'synthetic-player'
        player.write_text('#!'+sys.executable+'\nimport time\ntime.sleep(0.05)\n');player.chmod(0o755)
        with patch('novapsx.game_intro.shutil.which',return_value=str(player)):
            result=play_game_intro(self.settings,{},Mock())
        self.assertEqual(result['game_intro'],'played')

    def test_real_pygame_dummy_cycle_restores_previous_driver(self):
        import pygame
        pygame.display.quit();pygame.joystick.quit()
        with patch.dict(os.environ,{'SDL_VIDEODRIVER':'dummy'}):
            with skip_input(pygame,{'guid':'missing','name':'missing','path':None,'button':0}) as skip:
                self.assertEqual(pygame.display.get_driver(),'dummy');self.assertFalse(skip())
            self.assertFalse(pygame.display.get_init());self.assertEqual(os.environ['SDL_VIDEODRIVER'],'dummy')


class IntroLaunchLifecycleTests(unittest.TestCase):
    def setUp(self):
        from test_session_recovery import SessionRecoveryTests
        SessionRecoveryTests.setUp(self)

    def test_intro_finishes_after_release_before_performance_and_emulator(self):
        events=[]
        self.app.menu_music.stop.side_effect=lambda:events.append('music-stop')
        self.app.pg.display.quit.side_effect=lambda:events.append('display-release')
        self.manager.start.side_effect=lambda *args:events.append('performance')
        self.launch.side_effect=lambda *args,**kwargs:events.append('emulator') or 0
        with patch('novapsx.ui.play_game_intro',side_effect=lambda *args:events.append('intro') or {'game_intro':'played'}):
            self.app._launch_selected_game(self.game)
        self.assertEqual(events,['music-stop','display-release','intro','performance','emulator'])
        self.assertEqual(self.app.state,'games');self.assertFalse(self.app.background_work.paused)

    def test_intro_cleanup_failure_restores_menu_without_launching_emulator(self):
        with patch('novapsx.ui.play_game_intro',side_effect=IntroCleanupError('cleanup')):
            self.app._launch_selected_game(self.game)
        self.launch.assert_not_called();self.assertEqual(self.app.state,'games')
        self.assertFalse(self.app.background_work.paused);self.app.menu_music.start.assert_called_once()

    def test_missing_intro_still_allows_game_and_resume_lifecycle(self):
        with patch('novapsx.ui.play_game_intro',return_value={'game_intro':'missing'}):
            self.app._launch_selected_game(self.game,resume_choice='normal')
        self.launch.assert_called_once();self.assertEqual(self.app.state,'games')


class IntroStatisticsTests(unittest.TestCase):
    def test_intro_time_is_excluded_from_playtime(self):
        from novapsx.catalog import NovaCatalog
        from novapsx.games import Game
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);catalog=NovaCatalog(root/'catalog.json');game=Game('Game',root/'Game.iso','.iso','SSD')
            with patch('novapsx.catalog.time.time',return_value=100):session=catalog.start_session(game)
            with patch('novapsx.catalog.time.time',return_value=120):
                record=catalog.finish_session(game,session,0,{'game_intro_seconds':4.48})
            self.assertEqual(record['seconds'],16)
