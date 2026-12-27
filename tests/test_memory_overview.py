# SPDX-License-Identifier: GPL-3.0-only
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from novapsx.memorycards import memory_overview
from novapsx.savegames import SaveEntry
from test_memorycards import blank_card, add_save
from test_memorycard_ui import app_for


class MemoryOverviewTests(unittest.TestCase):
    def make_card(self, root, name, used=True):
        path = root/'saves'/f'{name}.srm'
        path.write_bytes(add_save(blank_card(), title=name) if used else blank_card())
        return path

    def test_default_open_lists_all_cards_with_saved_icons_before_empty_cards(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw); (root/'saves').mkdir()
            self.make_card(root, 'Z-used')
            self.make_card(root, 'A-empty', False)
            app = app_for(root); app._open_memory()
            self.assertTrue(app.memory_overview)
            self.assertEqual(len(app.memory_overview_items), 2)
            self.assertEqual(app.memory_overview_items[0].entry.title, 'Z-used')
            self.assertTrue(app.memory_overview_items[0].block.icons)
            self.assertEqual(app.memory_overview_items[1].status, 'Leere Karte')

    def test_thirty_one_entries_are_reachable_on_second_page(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); (root/'saves').mkdir()
            for index in range(31): self.make_card(root, f'Game{index:02}')
            app=app_for(root); app._open_memory()
            app.memory_focus='actions'; app.memory_button=2
            app._confirm()
            self.assertEqual(app.memory_page, 1)
            app.memory_focus='grid'; app.memory_slot=0; app.memory_block=0
            self.assertEqual(app._selected_overview_item().entry.title, 'Game30')
            app._confirm()
            self.assertEqual(app.state,'memory_actions')
            self.assertEqual(app._selected_save().title,'Game30')

    def test_previous_next_pages_are_clamped(self):
        with tempfile.TemporaryDirectory() as raw:
            app=app_for(Path(raw)); app._open_memory()
            app.memory_focus='actions'
            for button in (1,2,2,1):
                app.memory_button=button; app._confirm()
                self.assertEqual(app.memory_page,0)

    def test_detail_view_is_optional_and_returns_to_overview(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); (root/'saves').mkdir(); self.make_card(root,'Test')
            app=app_for(root); app._open_memory()
            app.memory_focus='actions'; app.memory_button=0
            app._confirm()
            self.assertFalse(app.memory_overview)
            self.assertEqual(app.memory_card_views[0].blocks[0].title,'Test')
            app._back()
            self.assertTrue(app.memory_overview)
            self.assertEqual(app.state,'memory')

    def test_selected_overview_entry_owns_whole_file_backup(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); (root/'saves').mkdir()
            self.make_card(root,'First'); second=self.make_card(root,'Second')
            app=app_for(root); app._open_memory(); app.memory_block=1
            app._confirm()
            self.assertEqual(app._selected_save().path,second)
            app.memory_action_selection=0
            with patch('novapsx.ui.create_backup') as backup:
                app._confirm()
            self.assertEqual(backup.call_args.args[0].path,second)

    def test_each_multi_block_chain_is_listed_once_but_all_saves_are_listed(self):
        with tempfile.TemporaryDirectory() as raw:
            path=Path(raw)/'Shared.mcd'
            data=blank_card(); add_save(data,(1,2,3),'FIRST');add_save(data,(7,),'SECOND')
            path.write_bytes(data)
            items=memory_overview([SaveEntry(path,'Shared','SAVEGAME',131072,0)])
            self.assertEqual([item.block.title for item in items],['FIRST','SECOND'])
            self.assertEqual(items[0].block.chain,(1,2,3))

    def test_broken_files_and_savestates_remain_visible_without_preview_duplicates(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            broken=root/'Broken.srm';broken.write_bytes(b'broken')
            state=root/'Game.state1';state.write_bytes(b'state')
            png=root/'Game.state1.png';png.write_bytes(b'preview')
            items=memory_overview([SaveEntry(broken,'Broken','SAVEGAME',6,0),
                                  SaveEntry(state,'Game','SAVESTATE',5,0),
                                  SaveEntry(png,'Game preview','SAVESTATE',7,0)])
            self.assertEqual(len(items),2)
            self.assertEqual({item.status for item in items},{'Savestate','Karte nicht lesbar'})

    def test_overview_render_never_reads_card_files(self):
        try:
            import pygame
        except ImportError:
            self.skipTest('pygame unavailable')
        from novapsx.memorycard_ui import draw_card_browser
        pygame.font.init()
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); (root/'saves').mkdir();self.make_card(root,'Test')
            app=app_for(root);app._open_memory()
            app.pg=pygame;app.screen=pygame.Surface((960,720))
            for key in ('font','font_small','font_tiny','font_large','font_title'):
                setattr(app,key,pygame.font.Font(None,20))
            with patch('pathlib.Path.open',side_effect=AssertionError('render read')):
                draw_card_browser(app,960,720)
            self.assertTrue(app.memory_icon_cache)
