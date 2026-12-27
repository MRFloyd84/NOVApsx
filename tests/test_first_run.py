# SPDX-License-Identifier: GPL-3.0-only
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from novapsx.config import load_config
from novapsx.first_run import PAGES, complete_setup, needs_setup
from novapsx.i18n import translator
from novapsx.ui import NovaPSXApp


class FirstRunTests(unittest.TestCase):
    def app(self, config, path):
        app = NovaPSXApp.__new__(NovaPSXApp)
        app.config = config; app.config_path = path; app.error = ''
        app._open_setup()
        return app

    def test_new_install_requires_setup_until_persisted_completion(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw)/'config.json'; config = load_config(path)
            self.assertTrue(needs_setup(config))
            self.assertTrue(needs_setup(load_config(path)))
            completed = complete_setup(config, path)
            self.assertTrue(needs_setup(config))
            self.assertFalse(needs_setup(completed))
            self.assertFalse(needs_setup(load_config(path)))

    def test_existing_install_not_forced_into_wizard_and_mapping_preserved(self):
        with tempfile.TemporaryDirectory() as raw:
            path=Path(raw)/'config.json'
            layout={'enabled':True,'device_guid':'working-guid','start_button':7,'select_button':6}
            path.write_text(json.dumps({'language':'en','emulator':{'playstation_layout':layout,'data_root':'/my/saves'}}))
            config=load_config(path)
            self.assertFalse(needs_setup(config))
            self.assertEqual(config['emulator']['playstation_layout']['device_guid'],'working-guid')
            self.assertEqual(config['emulator']['data_root'],'/my/saves')
            self.assertEqual(config['language'],'en')

    def test_failure_to_save_completion_keeps_wizard_and_config_unchanged(self):
        config={'setup':{'completed':False},'emulator':{'playstation_layout':{'start_button':7}}}
        original=copy.deepcopy(config); app=self.app(config,Path('/unused'))
        app.setup_page=len(PAGES)-1
        with patch('novapsx.first_run.save_config',side_effect=RuntimeError('read-only')):
            app._confirm()
        self.assertEqual(app.config,original)
        self.assertEqual(app.state,'setup')
        self.assertEqual(app.error,'read-only')

    def test_navigation_requires_explicit_finish_and_can_backtrack(self):
        with tempfile.TemporaryDirectory() as raw:
            app=self.app({'setup':{'completed':False}},Path(raw)/'config.json')
            app._confirm(); self.assertEqual(app.setup_page,1)
            app._back(); self.assertEqual(app.setup_page,0)
            self.assertTrue(needs_setup(app.config))
            for _ in PAGES: app._confirm()
            self.assertEqual(app.state,'home')
            self.assertFalse(needs_setup(app.config))

    def test_setup_child_menus_return_without_replacing_working_mapping(self):
        app=self.app({'setup':{'completed':False}},Path('/unused'))
        for action,state in (('controller','controller'),('bios','bios'),('audio','audio')):
            page=next(i for i,p in enumerate(PAGES) if p.action==action)
            app.setup_page=page; app.setup_selection=0; app.state='setup'
            app._confirm(); self.assertEqual(app.state,state)
            app._back(); self.assertEqual(app.state,'setup')
            self.assertEqual(app.setup_page,page)

    def test_start_opens_controller_settings_and_hub_can_reopen_guide(self):
        app=self.app({'setup':{'completed':True}},Path('/unused'))
        app._open_settings(); self.assertEqual(app.state,'controller')
        app.state='hub';app.hub_selection=5;app._confirm()
        self.assertEqual(app.state,'setup')
        self.assertFalse(needs_setup(app.config))

    def test_all_setup_text_has_english_translation(self):
        english=translator('en')
        for page in PAGES:
            for text in (page.title,page.action_label,*page.lines):
                self.assertNotEqual(english.translate(text),text,text)

    def test_continue_without_bios_or_drive_is_guidance_not_false_readiness(self):
        app=self.app({'setup':{'completed':False}},Path('/unused'))
        app.setup_page=2;app._confirm();app._confirm()
        self.assertEqual(app.setup_page,4)
        self.assertTrue(needs_setup(app.config))

    def test_settings_escape_returns_to_pending_setup_not_home(self):
        app=self.app({'setup':{'completed':False}},Path('/unused'))
        app.state='settings'; app._back()
        self.assertEqual(app.state,'setup')
        self.assertTrue(needs_setup(app.config))

    def test_reopened_completed_guide_can_be_cancelled_without_writing(self):
        app=self.app({'setup':{'completed':True}},Path('/unused'))
        with patch('novapsx.first_run.save_config') as save:
            app._back()
        self.assertEqual(app.state,'home'); self.assertFalse(app.setup_active)
        save.assert_not_called()

    def test_malformed_setup_flag_does_not_crash_or_falsely_skip(self):
        with tempfile.TemporaryDirectory() as raw:
            config={'setup':'invalid','language':'en'}
            self.assertTrue(needs_setup(config))
            result=complete_setup(config,Path(raw)/'config.json')
            self.assertFalse(needs_setup(result))
            self.assertEqual(result['language'],'en')
