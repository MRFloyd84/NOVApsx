# SPDX-License-Identifier: GPL-3.0-only
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from novapsx.games import Game
from novapsx.multidisc import (ensure_runtime_playlist, playlist_legacy_warning,
                              prepare_initial_disc, prepare_playlist_card)
from novapsx.ps1 import PS1MediaError
from test_memorycards import blank_card, add_save


class PlaylistIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.target = self.root/'data'/'playlists'
        self.saves = self.root/'data'/'saves'/'PCSX-ReARMed'
        self.saves.mkdir(parents=True)

    def discs(self, folder, title='Game'):
        directory = self.root/folder; directory.mkdir(exist_ok=True)
        games = []
        for number in (1, 2):
            p = directory/f'{title} (Disc {number}).chd'; p.write_bytes(b'content')
            games.append(Game(title, p, '.chd', 'SSD'))
        return games

    def test_identical_titles_in_different_directories_do_not_overwrite(self):
        a, b = self.discs('one'), self.discs('two')
        first = ensure_runtime_playlist(a[0], a+b, self.target)
        original = first.read_bytes()
        second = ensure_runtime_playlist(b[0], a+b, self.target)
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_bytes(), original)
        self.assertEqual(ensure_runtime_playlist(a[1], a+b, self.target), first)
        self.assertEqual(playlist_legacy_warning(a[0], a+b, self.target), '')

    def test_sanitised_titles_have_distinct_identities(self):
        a, b = self.discs('one', 'Game?'), self.discs('one', 'Game!')
        self.assertNotEqual(ensure_runtime_playlist(a[0], a+b, self.target),
                            ensure_runtime_playlist(b[0], a+b, self.target))

    def test_verified_unique_legacy_name_and_existing_card_are_retained(self):
        games = self.discs('one'); self.target.mkdir(parents=True)
        old = self.target/'Game.m3u'; old.write_text(''.join(str(g.path.resolve())+'\n' for g in games))
        card = self.saves/'Game.srm'; card.write_bytes(add_save(blank_card(), title='ORIGINAL'))
        before = card.read_bytes()
        self.assertEqual(ensure_runtime_playlist(games[1], games, self.target), old)
        self.assertEqual(card.read_bytes(), before)

    def test_missing_legacy_playlist_with_unique_save_keeps_save_basename(self):
        games = self.discs('one'); card=self.saves/'Game.srm'; card.write_bytes(blank_card())
        playlist = ensure_runtime_playlist(games[0], games, self.target)
        self.assertEqual(playlist.stem, 'Game')
        self.assertEqual(prepare_playlist_card(playlist, self.saves), card)

    def test_ambiguous_old_save_is_preserved_and_requires_explicit_assignment(self):
        a, b = self.discs('one'), self.discs('two')
        card = self.saves/'Game.srm'; card.write_bytes(blank_card()); before=card.read_bytes()
        ensure_runtime_playlist(a[0], a+b, self.target)
        self.assertTrue(playlist_legacy_warning(a[0], a+b, self.target))
        self.assertEqual(card.read_bytes(), before)

    def test_explicit_valid_card_assignment_resolves_legacy_conflict(self):
        a,b=self.discs('one'),self.discs('two')
        old=self.saves/'Game.srm';old.write_bytes(blank_card())
        playlist=ensure_runtime_playlist(a[0],a+b,self.target)
        assigned=self.saves/(playlist.stem+'.srm');assigned.write_bytes(b'bad')
        self.assertTrue(playlist_legacy_warning(a[0],a+b,self.target,playlist))
        assigned.write_bytes(add_save(blank_card(),title='ASSIGNED'))
        self.assertEqual(playlist_legacy_warning(a[0],a+b,self.target,playlist),'')
        self.assertEqual(old.read_bytes(),blank_card())

    def test_colliding_explicit_playlists_are_copied_not_modified(self):
        a,b=self.discs('one'),self.discs('two'); library=[]
        for games in (a,b):
            path=games[0].path.parent/'Game.m3u'
            path.write_text('\n'.join(g.path.name for g in games)+'\n')
            library.append(Game('Game',path,'.m3u','SSD'))
        before=library[0].path.read_bytes()
        first=ensure_runtime_playlist(library[0],library,self.target)
        second=ensure_runtime_playlist(library[1],library,self.target)
        self.assertNotEqual(first,second)
        self.assertEqual(library[0].path.read_bytes(),before)
        self.assertEqual(first.read_text().splitlines(),[str(g.path.resolve()) for g in a])

    def test_direct_disc_uses_ldci_without_reordering_or_touching_card(self):
        games=self.discs('one'); playlist=ensure_runtime_playlist(games[0],games,self.target)
        before=playlist.read_bytes(); card=self.saves/(playlist.stem+'.srm')
        card.write_bytes(add_save(blank_card(),title='KEEP')); original=card.read_bytes()
        record=prepare_initial_disc(playlist,games[1].path,self.saves)
        self.assertEqual(json.loads(record.read_text()),{'version':'1.0','image_index':1,'image_path':str(games[1].path.resolve())})
        self.assertEqual(playlist.read_bytes(),before); self.assertEqual(card.read_bytes(),original)
        prepare_initial_disc(playlist,games[0].path,self.saves)
        self.assertEqual(json.loads(record.read_text())['image_index'],0)

    def test_invalid_disc_does_not_overwrite_previous_selection(self):
        games=self.discs('one'); playlist=ensure_runtime_playlist(games[0],games,self.target)
        record=prepare_initial_disc(playlist,games[0].path,self.saves); before=record.read_bytes()
        with self.assertRaises(PS1MediaError):prepare_initial_disc(playlist,self.root/'missing.chd',self.saves)
        self.assertEqual(record.read_bytes(),before)
        games[1].path.unlink()
        with self.assertRaises(PS1MediaError):prepare_initial_disc(playlist,games[1].path,self.saves)
        self.assertEqual(record.read_bytes(),before)

    def test_unique_per_disc_card_migrates_without_overwriting_original(self):
        games=self.discs('one'); playlist=ensure_runtime_playlist(games[0],games,self.target)
        source=self.saves/(games[1].path.stem+'.srm'); source.write_bytes(add_save(blank_card(),title='SAVE'))
        original=source.read_bytes(); card=prepare_playlist_card(playlist,self.saves)
        self.assertEqual(card.read_bytes(),original); self.assertEqual(source.read_bytes(),original)
        source.write_bytes(blank_card());prepare_playlist_card(playlist,self.saves)
        self.assertEqual(card.read_bytes(),original)

    def test_different_per_disc_cards_are_never_merged_or_overwritten(self):
        games=self.discs('one');playlist=ensure_runtime_playlist(games[0],games,self.target)
        for n,g in enumerate(games):
            (self.saves/(g.path.stem+'.srm')).write_bytes(add_save(blank_card(),title=str(n)))
        with self.assertRaises(PS1MediaError):prepare_playlist_card(playlist,self.saves)
        self.assertFalse((self.saves/(playlist.stem+'.srm')).exists())

    def test_bad_per_disc_card_and_write_failure_preserve_original(self):
        games=self.discs('one');playlist=ensure_runtime_playlist(games[0],games,self.target)
        source=self.saves/(games[0].path.stem+'.srm');source.write_bytes(b'bad')
        with self.assertRaises(PS1MediaError):prepare_playlist_card(playlist,self.saves)
        self.assertEqual(source.read_bytes(),b'bad')
        source.write_bytes(blank_card())
        with patch('novapsx.multidisc.atomic_write',side_effect=OSError('full')):
            with self.assertRaises(OSError):prepare_playlist_card(playlist,self.saves)
        self.assertEqual(source.read_bytes(),blank_card())
        self.assertFalse((self.saves/(playlist.stem+'.srm')).exists())
