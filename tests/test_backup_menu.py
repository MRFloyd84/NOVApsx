# SPDX-License-Identifier: GPL-3.0-only
import tempfile
import unittest
from pathlib import Path
from test_memorycard_ui import app_for
from test_memorycards import blank_card, add_save
from novapsx.savegames import create_backup
from novapsx.ui import MEMORY_ACTION_COUNT


class BackupMenuTests(unittest.TestCase):
    def app(self, root):
        (root/'saves').mkdir()
        (root/'saves/Test.srm').write_bytes(add_save(blank_card()))
        app = app_for(root)
        app._open_memory()
        app.memory_focus = 'grid'
        app._confirm()
        return app

    def test_backup_status_is_reachable_and_can_return_without_keyboard(self):
        with tempfile.TemporaryDirectory() as raw:
            app = self.app(Path(raw))
            create_backup(app._selected_save(), app.backup_root)
            app.memory_action_selection = 3
            app._confirm()
            self.assertEqual(app.state, 'memory_status')
            self.assertIn(('PRÜFUNG', 'PRÜFSUMME UND ZUORDNUNG OK'), app.backup_status_rows)
            app._back()
            self.assertEqual(app.state, 'memory_actions')
            app.memory_action_selection = MEMORY_ACTION_COUNT - 1
            app._confirm()
            self.assertEqual(app.state, 'memory')

    def test_backup_status_reports_damage(self):
        with tempfile.TemporaryDirectory() as raw:
            app = self.app(Path(raw))
            backup = create_backup(app._selected_save(), app.backup_root)
            backup.path.write_bytes(blank_card())
            app._open_backup_status()
            self.assertIn('beschädigt', dict(app.backup_status_rows)['PRÜFUNG'])

    def test_legacy_restore_has_a_distinct_confirmation(self):
        with tempfile.TemporaryDirectory() as raw:
            app = self.app(Path(raw))
            old = app.backup_root/'savegame/Test.srm/old.srm'
            old.parent.mkdir(parents=True)
            old.write_bytes(blank_card())
            app.memory_action_selection = 1
            app._confirm()
            app._confirm()
            self.assertEqual(app.memory_pending, 'restore_legacy')
            self.assertEqual(app.state, 'memory_confirm')
            app._back()
            self.assertEqual(app.state, 'memory_backups')
            self.assertTrue(old.exists())
