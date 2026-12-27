# SPDX-License-Identifier: GPL-3.0-only
import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from novapsx.launcher import EmulatorSpec, prepare_runtime_config, launch_game
from novapsx.quickstates import (QuickStateError, QuickStateSession, available_states,
    checked_entry, compatibility, read_index, state_root, supported, validate_state)
from novapsx.ui import NovaPSXApp
from novapsx.savegames import scan_savegames


def state(value=b'state123'):
    return b'RASTATE\x01MEM ' + struct.pack('<I',len(value)) + value + b'\0'*((-len(value))%8) + b'END '+b'\0'*4


class QuickStateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.media=self.root/'Game.iso';self.media.write_bytes(b'disc')
        self.core=self.root/'pcsx_rearmed_libretro.so';self.core.write_bytes(b'core version 1')
        self.spec=EmulatorSpec('retroarch','retroarch',self.core)
        self.settings={'quick_save_enabled':True,'data_root':str(self.root/'data'),'install_bundled_bios':False}
        self.data=self.root/'data'

    def session(self,choice='normal'):
        return QuickStateSession(self.spec,{**self.settings,'_quick_resume':choice},self.media,self.data)

    def save_auto(self,payload=b'first'):
        session=self.session();session.auto.write_bytes(state(payload));session.finish(0)
        return read_index(session.root)

    def test_valid_container_and_aligned_blocks(self):
        for value in (b'1',b'12345678',b'123456789'):
            path=self.root/'test.state';path.write_bytes(state(value));validate_state(path)

    def test_rejects_truncation_empty_raw_and_bad_blocks(self):
        for payload in (b'',b'RAW',state()[:-1],state()+b'extra',b'RASTATE\x01END '+b'\0'*4,
                        b'RASTATE\x01MEM '+struct.pack('<I',9999999)+b'END '+b'\0'*4):
            path=self.root/'bad.state';path.write_bytes(payload)
            with self.assertRaises(QuickStateError):validate_state(path)

    def test_auto_and_manual_states_are_independent(self):
        session=self.session();session.auto.write_bytes(state(b'auto'));session.quick.write_bytes(state(b'quick'))
        result=session.finish(0);index=read_index(session.root)
        self.assertTrue(result['auto_state_saved']);self.assertTrue(result['quick_state_saved'])
        self.assertNotEqual(index['auto']['file'],index['quick']['file'])
        again=self.session('auto')
        self.assertEqual(again.auto.read_bytes(),state(b'auto'))
        self.assertEqual(again.quick.read_bytes(),state(b'quick'))

    def test_normal_start_does_not_load_previous_auto(self):
        self.save_auto();session=self.session()
        self.assertFalse(session.auto.exists());self.assertFalse(session.settings['_quick_auto_load'])

    def test_manual_and_previous_can_be_selected_on_start(self):
        session=self.session();session.auto.write_bytes(state(b'old'));session.quick.write_bytes(state(b'manual'));session.finish(0)
        self.save_auto(b'new')
        self.assertEqual(self.session('quick').auto.read_bytes(),state(b'manual'))
        self.assertEqual(self.session('previous').auto.read_bytes(),state(b'old'))

    def test_two_autosaves_keep_verified_previous(self):
        old=self.save_auto(b'old');new=self.save_auto(b'new')
        self.assertEqual(new['previous'],old['auto'])
        self.assertEqual(set(available_states(self.spec,self.settings,self.media,self.data)),{'auto','previous'})

    def test_incomplete_auto_never_replaces_previous_index(self):
        old=self.save_auto();session=self.session();session.auto.write_bytes(state()[:-4])
        result=session.finish(0)
        self.assertEqual(read_index(session.root),old);self.assertTrue(result['quick_state_warning'])
        self.assertTrue(session.stage.exists())

    def test_full_disk_during_publish_keeps_original_index(self):
        old=self.save_auto();session=self.session();session.auto.write_bytes(state(b'new'))
        with patch('novapsx.quickstates.atomic_copy',side_effect=OSError('No space left')):
            result=session.finish(0)
        self.assertEqual(read_index(session.root),old);self.assertIn('No space',result['quick_state_warning'])

    def test_failed_atomic_index_commit_preserves_all_previous_files(self):
        old=self.save_auto();session=self.session();session.auto.write_bytes(state(b'new'))
        with patch('novapsx.quickstates.atomic_write',side_effect=OSError('read-only')):
            with self.assertRaises(OSError):session.finish(0)
        self.assertEqual(read_index(session.root),old)
        self.assertTrue((session.root/old['auto']['file']).exists())

    def test_crash_preserves_previous_auto_and_salvages_complete_manual(self):
        old=self.save_auto();session=self.session();session.auto.write_bytes(state(b'unsafe'))
        session.quick.write_bytes(state(b'manual'));result=session.finish(-11)
        self.assertEqual(read_index(session.root)['auto'],old['auto'])
        self.assertFalse(result['auto_state_saved']);self.assertTrue(result['quick_state_saved'])

    def test_missing_autosave_returns_warning_not_fake_success(self):
        session=self.session();result=session.finish(0)
        self.assertFalse(result['auto_state_saved']);self.assertTrue(result['quick_state_warning'])

    def test_copied_resume_is_not_reported_as_new_autosave(self):
        old=self.save_auto();session=self.session('auto');result=session.finish(0)
        self.assertFalse(result['auto_state_saved']);self.assertEqual(read_index(session.root),old)

    def test_core_update_hides_incompatible_states_but_keeps_old_bytes(self):
        old=self.save_auto();path=state_root(self.data,self.media)/old['auto']['file']
        self.core.write_bytes(b'core version 2')
        self.assertFalse(available_states(self.spec,self.settings,self.media,self.data))
        self.save_auto(b'new');self.assertTrue(path.exists())

    def test_checksum_tampering_removes_resume_option(self):
        old=self.save_auto();(state_root(self.data,self.media)/old['auto']['file']).write_bytes(state(b'tampered'))
        self.assertFalse(available_states(self.spec,self.settings,self.media,self.data))

    def test_same_game_basename_on_other_drive_has_different_identity(self):
        self.assertNotEqual(state_root(self.data,self.media),state_root(self.data,self.root/'other'/self.media.name))

    def test_cue_track_change_invalidates_compatibility(self):
        cue=self.root/'Disc.cue';binary=self.root/'Disc.bin';binary.write_bytes(b'first')
        cue.write_text('FILE "Disc.bin" BINARY\n TRACK 01 MODE2/2352\n INDEX 01 00:00:00\n')
        before=compatibility(self.spec,cue);binary.write_bytes(b'second')
        self.assertNotEqual(before,compatibility(self.spec,cue))

    def test_multidisc_signature_includes_second_disc_and_uses_playlist_identity(self):
        second=self.root/'Disc2.iso';second.write_bytes(b'disc2');playlist=self.root/'Set.m3u'
        playlist.write_text('Game.iso\nDisc2.iso\n');before=compatibility(self.spec,playlist)
        second.write_bytes(b'changed');self.assertNotEqual(before,compatibility(self.spec,playlist))

    def test_symlinked_state_root_is_rejected(self):
        (self.data/'states').mkdir(parents=True)
        target=self.root/'outside';target.mkdir()
        (self.data/'states'/'NovaPSX-Quick').symlink_to(target,target_is_directory=True)
        with self.assertRaises(QuickStateError):self.session()

    def test_unsafe_index_filename_and_corrupt_index_are_rejected(self):
        with self.assertRaises(QuickStateError):checked_entry(self.root,{'file':'../outside','compatibility':{}},{})
        root=state_root(self.data,self.media);root.mkdir(parents=True);(root/'index.json').write_text('[]')
        with self.assertRaises(QuickStateError):self.session()

    def test_unwritable_stage_aborts_before_any_save_is_touched(self):
        old=self.save_auto()
        with patch('novapsx.quickstates.tempfile.mkdtemp',side_effect=OSError('read-only')):
            with self.assertRaises(OSError):self.session()
        self.assertEqual(read_index(state_root(self.data,self.media)),old)

    def test_legacy_states_and_memory_cards_unchanged(self):
        for folder,name in (('states','Game.state'),('saves','Game.srm')):
            path=self.data/folder/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'old')
        self.save_auto()
        self.assertEqual((self.data/'states/Game.state').read_bytes(),b'old')
        self.assertEqual((self.data/'saves/Game.srm').read_bytes(),b'old')

    def test_committed_states_are_found_by_existing_backup_browser(self):
        self.save_auto();entries=scan_savegames(self.settings,home=self.root)
        self.assertTrue(any(e.kind=='SAVESTATE' and e.path.name.startswith('auto-') for e in entries))
        self.assertFalse(any('.session-' in str(e.path) for e in entries))
        self.assertEqual(entries[0].title,'Game')

    def test_only_pcsx_backend_enabled(self):
        self.assertTrue(supported(self.spec,self.settings))
        self.assertFalse(supported(self.spec,{'quick_save_enabled':False}))
        self.assertFalse(supported(EmulatorSpec('duckstation','duckstation',None),self.settings))
        self.assertFalse(supported(EmulatorSpec('retroarch','retroarch',Path('/cores/other.so')),self.settings))

    def test_rejected_native_resume_keeps_auto(self):
        old=self.save_auto();session=self.session('auto');session.auto.write_bytes(state(b'fresh boot'))
        session.log_path=session.stage/'retroarch.log'
        session.log_path.write_text('[State]: Loading "'+str(session.auto)+'" failed.\n')
        result=session.finish(0)
        self.assertEqual(read_index(session.root),old);self.assertIn('abgelehnt',result['quick_state_warning'])

    def test_hotkeys_use_translated_buttons_without_disc_collision(self):
        settings={**self.settings,'_quick_state_directory':str(self.root/'stage'),
            'playstation_layout':{'enabled':True,'device_name':'8BitDo Ultimate Wireless / Pro 2 Wired Controller',
                'player_index':0,'square_button':2,'circle_button':1,'l1_button':4,'r1_button':5,
                'triangle_button':3,'select_button':6,'start_button':7},
            'exit_hotkey':{'enable_button':6,'exit_button':7}}
        original=json.loads(json.dumps(settings));text=prepare_runtime_config(settings,self.root).read_text()
        for line in ('input_save_state_btn = "2"','input_load_state_btn = "1"','input_disk_prev_btn = "4"',
                     'input_disk_next_btn = "5"','input_exit_emulator_btn = "7"','state_slot = "0"',
                     'savestate_auto_save = "true"','core_info_savestate_bypass = "true"','auto_overrides_enable = "false"','block_sram_overwrite = "true"','savestate_auto_load = "false"'):
            self.assertIn(line,text)
        self.assertEqual(settings,original)

    def test_core_info_bypass_is_not_a_global_override(self):
        # The generated session directory is only created by the supported
        # PCSX-ReARMed launcher branch, not by a global opt-in flag alone.
        text=prepare_runtime_config(self.settings,self.root).read_text()
        self.assertNotIn('core_info_savestate_bypass',text)

    def test_conflicting_hotkey_is_disabled_instead_of_double_assigned(self):
        text=prepare_runtime_config({**self.settings,'_quick_state_directory':str(self.root/'stage'),
            'playstation_layout':{'enabled':True,'square_button':4,'circle_button':5,'l1_button':4,'r1_button':5}},self.root).read_text()
        self.assertIn('input_save_state_btn = "nul"',text);self.assertIn('input_load_state_btn = "nul"',text)

    def test_resume_menu_uses_controller_and_normal_start_choice(self):
        app=NovaPSXApp.__new__(NovaPSXApp);app.state='resume_game';app.resume_selection=0
        app.resume_options=('auto','normal','cancel');app.resume_request=('game',True,'gameroom')
        app._launch_selected_game=Mock();app.error='';app._move(0,1);app._confirm()
        app._launch_selected_game.assert_called_once_with('game',True,resume_choice='normal')
        self.assertEqual(app.state,'gameroom')

    def test_cancel_resume_returns_without_launch(self):
        app=NovaPSXApp.__new__(NovaPSXApp);app.state='resume_game';app.resume_request=('game',True,'games')
        self.assertTrue(app._back());self.assertEqual(app.state,'games');self.assertIsNone(app.resume_request)

    def test_diagnostic_log_is_exported_before_successful_stage_cleanup(self):
        session=self.session();session.auto.write_bytes(state(b'new'))
        session.log_path=session.stage/'retroarch.log';session.log_path.write_text('fresh session')
        session.export_log=self.root/'logs/latest.log'
        result=session.finish(0)
        self.assertFalse(result['quick_state_warning'])
        self.assertEqual(session.export_log.read_text(),'fresh session')
        self.assertFalse(session.stage.exists())

    def test_unicode_game_title_does_not_exceed_filename_byte_limit(self):
        media=self.root/('遊'*70+'.iso');media.write_bytes(b'disc')
        session=QuickStateSession(self.spec,self.settings,media,self.data)
        session.auto.write_bytes(state(b'new'));result=session.finish(0)
        self.assertTrue(result['auto_state_saved'])
        index=read_index(session.root)
        self.assertLess(len(index['auto']['file'].encode()),255)

    def test_real_child_process_stages_state_then_launcher_commits_it(self):
        # Synthetic process exercises real Popen/wait/config publication; this
        # intentionally does not pretend to run a PS1 emulator or Pi hardware.
        frontend=self.root/'synthetic-retroarch'
        frontend.write_text('#!'+sys.executable+'\nimport sys,re\nfrom pathlib import Path\n'
            'cfg=Path(sys.argv[sys.argv.index("--config")+1]).read_text()\n'
            'folder=Path(re.search(r\'savestate_directory = "(.*)"\',cfg).group(1))\n'
            'game=Path(sys.argv[-1])\n'
            '(folder/(game.stem+".state.auto")).write_bytes('+repr(state(b'synthetic'))+')\n')
        frontend.chmod(0o755);spec=EmulatorSpec('retroarch',str(frontend),self.core)
        telemetry={}
        with patch('novapsx.launcher.prepare_bios_check',return_value=''), \
             patch('novapsx.launcher.Path.home',return_value=self.root):
            code=launch_game(spec,{**self.settings,'telemetry_enabled':False},self.media,telemetry=telemetry)
        self.assertEqual(code,0);self.assertTrue(telemetry['auto_state_saved'])
        self.assertTrue(telemetry['emulator_group_cleaned'])
        self.assertEqual(available_states(spec,self.settings,self.media,self.data),('auto',))

    def test_live_group_blocks_publication_even_on_zero_exit(self):
        with patch('novapsx.launcher._launch_game_locked',side_effect=lambda *args: args[4].update(emulator_group_cleaned=False) or 0), \
             patch('novapsx.quickstates.QuickStateSession.finish') as finish:
            telemetry={};self.assertEqual(launch_game(self.spec,self.settings,self.media,telemetry=telemetry),0)
        finish.assert_not_called();self.assertIn('läuft noch',telemetry['quick_state_warning'])


class QuickStateUITests(unittest.TestCase):
    def setUp(self):
        from test_session_recovery import SessionRecoveryTests
        SessionRecoveryTests.setUp(self)
        self.game.path.write_bytes(b'MComprHDsynthetic')
        self.core=self.game.path.parent/'pcsx_rearmed_libretro.so';self.core.write_bytes(b'core')
        self.spec=EmulatorSpec('retroarch','retroarch',self.core)
        self.settings={'data_root':str(self.game.path.parent/'data'),'quick_save_enabled':True}
        self.app.catalog.effective_settings.return_value=dict(self.settings)
        self.stack.enter_context(patch('novapsx.ui.detect_emulator',return_value=self.spec))

    def create_previous(self):
        session=QuickStateSession(self.spec,self.settings,self.game.path,Path(self.settings['data_root']))
        session.auto.write_bytes(state(b'previous'));session.finish(0)

    def test_previous_session_prompts_before_releasing_menu(self):
        self.create_previous();self.app._launch_selected_game(self.game)
        self.assertEqual(self.app.state,'resume_game');self.launch.assert_not_called()
        self.app.pg.display.quit.assert_not_called();self.assertFalse(self.app.background_work.paused)
        self.assertIn('auto',self.app.resume_options);self.assertIn('normal',self.app.resume_options)

    def test_confirm_resume_passes_choice_through_full_lifecycle(self):
        self.create_previous();self.app._launch_selected_game(self.game);self.app._confirm()
        self.assertEqual(self.launch.call_args.args[1]['_quick_resume'],'auto')
        self.assertEqual(self.app.state,'games');self.assertFalse(self.app.background_work.paused)

    def test_new_game_enables_feature_without_reassigning_buttons(self):
        self.app.catalog.effective_settings.return_value={**self.settings,'playstation_layout':{'start_button':7,'select_button':6}}
        self.app._launch_selected_game(self.game)
        settings=self.launch.call_args.args[1]
        self.assertTrue(settings['quick_save_enabled'])
        self.assertEqual(settings['playstation_layout'],{'start_button':7,'select_button':6})

    def test_write_warning_returns_to_menu_and_is_visible(self):
        def run(*args,**kwargs):
            kwargs['telemetry']['quick_state_warning']='No space left'
            return 0
        self.launch.side_effect=run;self.app._launch_selected_game(self.game)
        self.assertEqual(self.app.state,'games');self.assertIn('No space left',self.app.error)
        self.assertFalse(self.app.background_work.paused)

    def test_disabled_game_profile_launches_without_resume_prompt(self):
        self.create_previous();self.app.catalog.effective_settings.return_value={**self.settings,'quick_save_enabled':False}
        self.app._launch_selected_game(self.game)
        self.launch.assert_called_once();self.assertEqual(self.app.state,'games')
