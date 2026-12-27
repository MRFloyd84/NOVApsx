# SPDX-License-Identifier: GPL-3.0-only
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from novapsx.config import load_config, migrate_config
from novapsx.i18n import DisplayText, translator
from novapsx.ui import NovaPSXApp


class LanguageTests(unittest.TestCase):
    def test_old_config_defaults_to_german_without_changing_mapping(self):
        config = {'emulator': {'playstation_layout': {'select_button': 6, 'start_button': 7}}}
        migrated = migrate_config(config)
        self.assertEqual(migrated['language'], 'de')
        self.assertEqual(migrated['emulator']['playstation_layout'], config['emulator']['playstation_layout'])
        self.assertNotIn('language', config)

    def test_unsupported_language_falls_back_to_german(self):
        self.assertEqual(migrate_config({'language': 'fr'})['language'], 'de')

    def make_app(self, path):
        app = NovaPSXApp.__new__(NovaPSXApp)
        app.config = {'language': 'de', 'emulator': {'playstation_layout': {'start_button': 7}}}
        app.config_path = path
        app.state = 'settings'
        app.error = ''
        return app

    def test_controller_operated_language_toggle_persists_and_retains_profiles(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw)/'config.json'
            app = self.make_app(path)
            before = copy.deepcopy(app.config['emulator'])
            app.settings_selection = 7
            app._activate_setting()
            self.assertEqual(app._t('SPIELE'), 'GAMES')
            self.assertEqual(load_config(path)['language'], 'en')
            self.assertEqual(app.config['emulator'], before)
            self.assertEqual(app.state, 'settings')
            app._activate_setting()
            self.assertEqual(load_config(path)['language'], 'de')
            self.assertEqual(app._t('SPIELE'), 'SPIELE')

    def test_failed_language_save_restores_previous_language(self):
        app = self.make_app(Path('/unused'))
        with patch('novapsx.ui.save_config', side_effect=RuntimeError('read-only')):
            app._toggle_language()
        self.assertEqual(app.config['language'], 'de')
        self.assertIn('read-only', app.error)

    def test_dynamic_title_and_path_are_preserved(self):
        tr = translator('en')
        self.assertEqual(tr.translate('SPIELE wird gestartet …'), 'SPIELE is starting …')
        self.assertEqual(tr.translate('Spieldatei fehlt: /games/SPIELE.chd'), 'Game file missing: /games/SPIELE.chd')

    def test_option_fields_translate_but_game_names_do_not(self):
        tr = translator('en')
        self.assertEqual(tr.translate('SSD 1: SPIELE · EXT4 · BEREIT'), 'SSD 1: SPIELE · EXT4 · READY')
        self.assertEqual(tr.translate('WIRKLICH NEUSTARTEN?'), 'CONFIRM RESTART?')

    def test_display_text_does_not_collide_with_cached_label(self):
        tr = translator('en')
        self.assertEqual(tr.translate('SPIELE'), 'GAMES')
        self.assertEqual(tr.translate(DisplayText('SPIELE')), 'SPIELE')

    def test_translated_label_is_measured_before_truncation(self):
        app = self.make_app(Path('/unused')); app.config['language'] = 'en'
        font = Mock(); font.size.side_effect = lambda text: (len(text), 1)
        label = app._ellipsize(font, app._t('NÄCHSTE SEITE'), 5)
        self.assertEqual(label, 'NEXT…')
        self.assertEqual(font.size.call_args_list[0].args[0], 'NEXT PAGE')

    def test_memory_card_and_controller_hints_are_english(self):
        tr = translator('en')
        expected = {'SPIELSTÄNDE': 'SAVES', 'SICHERUNGEN PRÜFEN': 'CHECK BACKUPS',
                    'KREUZ / X': 'CROSS / X', 'L3 / LINKEN STICK DRÜCKEN': 'L3 / PRESS LEFT STICK',
                    'KARTE WÄHLEN': 'SELECT CARD', 'WIEDERHERST.': 'RESTORE'}
        for source, english in expected.items():
            self.assertEqual(tr.translate(source), english)
        self.assertNotIn('Steuerkreuz', tr.translate('Steuerkreuz: Auswahl / Mitte · X: Aktionen · Kreis: zurück'))

    def test_english_memory_card_render_preserves_game_and_save_titles(self):
        import pygame
        from test_memorycard_ui import app_for
        from test_memorycards import blank_card, add_save
        from novapsx.memorycard_ui import draw_card_browser
        pygame.font.init()
        labels=[]
        class Font:
            def __init__(self): self.font=pygame.font.Font(None,20)
            def size(self,value): return self.font.size(value)
            def render(self,value,*args): labels.append(str(value));return self.font.render(value,*args)
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);(root/'saves').mkdir()
            (root/'saves'/'SPIELE.srm').write_bytes(add_save(blank_card(),title='SPIELE'))
            app=app_for(root);app.config['language']='en';app._open_memory(show_overview=False)
            app.pg=pygame;app.screen=pygame.Surface((960,720))
            for key in ('font','font_small','font_large','font_title','font_tiny'):setattr(app,key,Font())
            translator('en') # preload catalogue; rendering must not access the card.
            with patch('pathlib.Path.open',side_effect=AssertionError('render read')):
                draw_card_browser(app,960,720)
            self.assertIn('SELECT CARD',labels)
            self.assertIn('RESTORE',labels)
            self.assertIn('SPIELE',labels)
            self.assertIn('LOCAL STORAGE',labels)
            self.assertFalse(any(' belegt' in s or ' frei' in s for s in labels))
