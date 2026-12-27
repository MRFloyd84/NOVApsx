# SPDX-License-Identifier: GPL-3.0-only
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from novapsx.catalog import NovaCatalog, game_key
from novapsx.config import save_config
from novapsx.games import Game


class CatalogRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'catalog.json'
        self.game = Game('Test', self.path.parent/'Test.chd', '.chd', 'SSD')

    def test_invalid_json_is_preserved_before_replacement(self):
        damaged = b'{"games": {broken'
        self.path.write_bytes(damaged)
        catalog = NovaCatalog(self.path)
        self.assertTrue(catalog.warning)
        self.assertEqual(self.path.read_bytes(), damaged)
        catalog.sync([self.game])
        self.assertEqual(catalog.recovery_path.read_bytes(), damaged)
        self.assertIn(game_key(self.game), json.loads(self.path.read_text())['games'])
        catalog.save()
        self.assertEqual(len(list(self.path.parent.glob('catalog.json.corrupt-*'))), 1)

    def test_invalid_nested_schema_is_quarantined(self):
        for record in ([], {'metadata':[]}, {'profile':[]}, {'seconds':'bad'}, {'seconds':float('nan')}):
            with self.subTest(record=record):
                damaged=json.dumps({'games':{'key':record},'sessions':[]}).encode()
                self.path.write_bytes(damaged)
                catalog=NovaCatalog(self.path)
                catalog.save()
                self.assertEqual(catalog.recovery_path.read_bytes(), damaged)

    def test_invalid_root_and_session_shapes_do_not_crash_loader(self):
        for value in ([], {'games':[]}, {'sessions':[None]}, {'sessions':[{'started':'bad'}]}):
            with self.subTest(value=value):
                self.path.write_text(json.dumps(value))
                catalog=NovaCatalog(self.path)
                self.assertTrue(catalog.warning)
                self.assertEqual(catalog.data['sessions'], [])

    def test_quarantine_failure_blocks_replacement(self):
        damaged=b'broken'
        self.path.write_bytes(damaged)
        catalog=NovaCatalog(self.path)
        with patch('novapsx.catalog.atomic_copy', side_effect=OSError('full')):
            with self.assertRaises(OSError):catalog.save()
        self.assertEqual(self.path.read_bytes(),damaged)
        self.assertTrue(catalog._damaged)

    def test_replacement_failure_keeps_original_and_recovery_copy(self):
        damaged=b'broken'
        self.path.write_bytes(damaged)
        catalog=NovaCatalog(self.path)
        with patch('novapsx.catalog.atomic_write',side_effect=OSError('readonly')):
            with self.assertRaises(OSError):catalog.save()
        self.assertEqual(self.path.read_bytes(),damaged)
        self.assertEqual(catalog.recovery_path.read_bytes(),damaged)

    def test_valid_catalog_fsync_failure_preserves_persistent_data(self):
        catalog=NovaCatalog(self.path)
        catalog.sync([self.game]);before=self.path.read_bytes()
        with patch('novapsx.storage.os.fsync',side_effect=OSError('full')):
            with self.assertRaises(OSError):catalog.toggle(self.game,'favorite')
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(list(self.path.parent.glob('.*.tmp')),[])

    def test_interrupted_session_readonly_catalog_still_loads(self):
        payload={'games':{},'sessions':[{'status':'running','started':100}]}
        self.path.write_text(json.dumps(payload));before=self.path.read_bytes()
        with patch('novapsx.catalog.atomic_write',side_effect=OSError('readonly')):
            with self.assertLogs('novapsx.catalog',level='WARNING'):
                catalog=NovaCatalog(self.path)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(catalog.data['sessions'][0]['status'],'interrupted')
        self.assertIn('nicht gespeichert',catalog.warning)

    def test_valid_legacy_profiles_survive_load_and_save(self):
        payload={'games':{'key':{'metadata':{'players':1},'profile':{'controller_type':'analog'},'custom':'retain'}},'sessions':[],'extension':{'value':1}}
        self.path.write_text(json.dumps(payload));catalog=NovaCatalog(self.path);catalog.save()
        self.assertEqual(json.loads(self.path.read_text()),{**payload,'version':1})
        self.assertIsNone(catalog.recovery_path)

    def test_config_parent_directory_error_is_reported_as_runtime_error(self):
        parent=self.path.with_name('not-directory');parent.write_text('retain')
        with self.assertRaises(RuntimeError):save_config({},parent/'config.json')
        self.assertEqual(parent.read_text(),'retain')

    def test_config_sync_failure_preserves_controller_mapping(self):
        path=self.path.with_name('config.json')
        old={'emulator':{'playstation_layout':{'select_button':6,'start_button':7}}}
        save_config(old,path);before=path.read_bytes()
        with patch('novapsx.storage.os.fsync',side_effect=OSError('full')):
            with self.assertRaises(RuntimeError):save_config({'emulator':{}},path)
        self.assertEqual(path.read_bytes(),before)
