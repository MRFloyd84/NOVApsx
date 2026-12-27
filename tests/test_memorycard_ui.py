# SPDX-License-Identifier: GPL-3.0-only
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from novapsx.savegames import SaveEntry
from novapsx.ui import NovaPSXApp
from test_memorycards import blank_card, add_save


def app_for(root):
    app = NovaPSXApp.__new__(NovaPSXApp)
    app.config = {'emulator': {'data_root': str(root)}, 'memory': {'prefer_external_backup': False}}
    app.drives = []
    app.state = 'home'
    app.save_selection = app.save_scroll = 0
    app.memory_slot = app.memory_block = app.memory_button = 0
    app.memory_slots = [None, None]
    app.memory_focus = 'grid'
    app.memory_return_state = 'home'
    app.error = ''
    return app


class MemoryCardNavigationTests(unittest.TestCase):
    def test_empty_screen_can_reach_file_picker_and_back_without_keyboard(self):
        with tempfile.TemporaryDirectory() as raw:
            app = app_for(Path(raw)); app._open_memory(show_overview=False)
            app._move(1, 0); app._move(1, 0); app._move(1, 0)
            self.assertEqual(app.memory_focus, 'actions')
            app._confirm()
            self.assertEqual(app.state, 'memory_files')
            app._back()
            self.assertEqual(app.state, 'memory')
            app._back()
            self.assertEqual(app.state, 'memory')
            self.assertTrue(app.memory_overview)
            app._back()
            self.assertEqual(app.state, 'home')

    def test_navigation_between_banks_and_actions_does_not_change_file(self):
        with tempfile.TemporaryDirectory() as raw:
            app = app_for(Path(raw)); app._open_memory(show_overview=False)
            for _ in range(3): app._move(1, 0)
            app._move(1, 0)
            self.assertEqual((app.memory_slot, app.memory_focus), (1, 'grid'))
            app._move(-1, 0)
            self.assertEqual(app.memory_focus, 'actions')
            app._move(-1, 0)
            self.assertEqual(app.memory_slot, 0)
            for _ in range(10): app._move(0, 1)
            self.assertEqual(app.memory_block//3, 4)

    def test_file_selection_and_whole_card_backup_use_correct_bank(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); (root/'saves').mkdir()
            first = root/'saves'/'One.srm'; first.write_bytes(add_save(blank_card(), title='ONE'))
            second = root/'saves'/'Two.mcd'; second.write_bytes(add_save(blank_card(), title='TWO'))
            app = app_for(root); app._open_memory(show_overview=False)
            app.memory_slot = 1; app.memory_focus = 'actions'; app.memory_button = 0
            app._confirm()
            app.save_selection = next(i for i, entry in enumerate(app.savegames) if entry.path == second)
            app._confirm()
            self.assertEqual(app.memory_card_views[1].blocks[0].title, 'TWO')
            app.memory_focus = 'actions'; app.memory_button = 1
            before = second.read_bytes()
            app._confirm()
            backups = [path for path in (root/'backups').rglob('*.mcd') if path.is_file()]
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_bytes(), before)
            self.assertEqual(second.read_bytes(), before)

    def test_savestates_remain_accessible_in_file_picker(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); (root/'states').mkdir()
            (root/'states'/'Test.state').write_bytes(b'state')
            app = app_for(root); app._open_memory(show_overview=False)
            app.memory_focus = 'actions'; app.memory_button = 0
            app._confirm(); app._confirm()
            self.assertEqual(app.state, 'memory_actions')
            self.assertEqual(app._selected_save().kind, 'SAVESTATE')

    def test_unsupported_card_is_not_displayed_as_empty(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); (root/'saves').mkdir()
            (root/'saves'/'Broken.srm').write_bytes(b'broken')
            app = app_for(root); app._open_memory(show_overview=False)
            self.assertIsNone(app.memory_card_views[0])
            self.assertTrue(app.memory_card_errors[0])
            self.assertIsNotNone(app.memory_slots[0])

    def test_restore_refreshes_icons_and_preserves_pre_restore_backup(self):
        from novapsx.savegames import create_backup, scan_backups
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); (root/'saves').mkdir()
            path = root/'saves'/'Test.srm'
            path.write_bytes(add_save(blank_card(), title='BEFORE'))
            app = app_for(root); app._open_memory(show_overview=False)
            entry = app._selected_save()
            backup = create_backup(entry, app.backup_root)
            path.write_bytes(add_save(blank_card(), title='AFTER'))
            app.memory_backups = [backup]
            app.backup_selection = 0
            app.memory_pending = 'restore'
            app._execute_memory_action()
            self.assertEqual(app.memory_card_views[0].blocks[0].title, 'BEFORE')
            self.assertEqual(len(scan_backups(entry, app.backup_root)), 2)

    def test_backup_directory_error_stays_in_menu(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); (root/'saves').mkdir()
            path = root/'saves'/'Test.srm'; path.write_bytes(blank_card())
            app = app_for(root); app._open_memory(show_overview=False)
            before = path.read_bytes()
            app.memory_focus = 'actions'; app.memory_button = 1
            with patch('novapsx.ui.create_backup', side_effect=PermissionError('Read-only')):
                app._confirm()
            self.assertEqual(app.state, 'memory')
            self.assertIn('Read-only', app.error)
            self.assertEqual(path.read_bytes(), before)

    def test_render_uses_cached_data_without_reading_card(self):
        # Drawing smoke test is optional if pygame is absent on the test host.
        try:
            import pygame
        except ImportError:
            self.skipTest('pygame unavailable')
        pygame.font.init()
        from novapsx.memorycard_ui import draw_card_browser
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); (root/'saves').mkdir()
            (root/'saves'/'Test.srm').write_bytes(add_save(blank_card(), frames=3))
            app = app_for(root); app._open_memory(show_overview=False)
            app.pg = pygame; app.screen = pygame.Surface((960, 720))
            for key in ('font', 'font_small', 'font_large', 'font_title', 'font_tiny'):
                setattr(app, key, pygame.font.Font(None, 20))
            with patch('pathlib.Path.open', side_effect=AssertionError('render read')):
                draw_card_browser(app, 960, 720)
                draw_card_browser(app, 960, 720)
            self.assertTrue(app.memory_icon_cache)
