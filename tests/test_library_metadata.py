# SPDX-License-Identifier: GPL-3.0-only
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from novapsx.games import Game
from novapsx.ps1_metadata import (PS1MetadataIndex, Match, title_key, load_metadata_index,
                                 ordered_games, MAX_BYTES, _download, MetadataCancelled)
from novapsx.catalog import NovaCatalog
from novapsx.metadata import batocera_metadata
from novapsx.artwork import find_cover, cache_cover_path, fetch_libretro_cover
from novapsx.ui import NovaPSXApp
from novapsx.session import GameplayWorkGate

# Synthetic titles and text, not copied database descriptions or game assets.
DAT='''clrmamepro ( name "Sony - PlayStation" )
game (
 name "Nova Test (Europe)"
 serial "SLES-12345"
 developer "Studio A"
 publisher "Publisher A"
 releaseyear "1998"
 releasemonth "9"
 releaseday "11"
 users "2"
 genre "Puzzle"
 description "Synthetic description (with parentheses)."
 rom ( name "WRONG TRACK TITLE.bin" serial "SLES-12345" )
)
'''


def game(filename='Nova Test (Europe).chd', root=Path('/games')):
    return Game('Nova Test',root/filename,Path(filename).suffix,'SSD')


class PS1MetadataTests(unittest.TestCase):
    def test_imports_actual_game_fields_not_nested_track(self):
        index=PS1MetadataIndex.from_dat(DAT);match=index.match(game())
        self.assertEqual(match.status,'matched')
        self.assertEqual(match.values['year'],1998)
        self.assertEqual(match.values['release_date'],'1998-09-11')
        self.assertEqual(match.values['players'],2)
        self.assertEqual(match.values['publisher'],'Publisher A')
        self.assertEqual(match.values['description'],'Synthetic description (with parentheses).')
        self.assertNotIn('WRONG TRACK',match.values['title'])

    def test_serial_identifies_renamed_game(self):
        match=PS1MetadataIndex.from_dat(DAT).match(game('Renamed [SLES12345].chd'))
        self.assertEqual(match.status,'matched');self.assertEqual(match.values['serial'],'SLES-12345')

    def test_unknown_explicit_serial_does_not_fall_back_to_title(self):
        self.assertEqual(PS1MetadataIndex.from_dat(DAT).match(game('Nova Test [SLES99999].chd')).status,'unmatched')

    def test_conflicting_regional_dates_remain_ambiguous_without_region(self):
        usa=DAT.replace('(Europe)','(USA)').replace('1998','1999').replace('SLES-12345','SLUS-12345')
        index=PS1MetadataIndex.from_dat(DAT+usa)
        self.assertEqual(index.match(game('Nova Test.chd')).status,'ambiguous')
        self.assertEqual(index.match(game()).values['year'],1998)

    def test_title_only_never_sets_emulator_region_or_claims_serial(self):
        match=PS1MetadataIndex.from_dat(DAT).match(game('Nova Test.chd'))
        self.assertEqual(match.status,'matched')
        for key in ('region','serial','release_date'):self.assertNotIn(key,match.values)

    def test_redump_alias_maps_localised_filename_through_serial(self):
        index=PS1MetadataIndex.from_dat(DAT)
        index.add_aliases('game ( name "Nova Test (Germany) (Disc 1)" serial "SLES-12345" )')
        match=index.match(game('Nova Test (Germany) (Disc 1).chd'))
        self.assertEqual(match.status,'matched');self.assertEqual(match.values['year'],1998)

    def test_multidisc_name_maps_without_reading_chd_or_playlist(self):
        index=PS1MetadataIndex.from_dat(DAT.replace('(Europe)','(Europe) (Disc 1 of 2)'))
        with patch('pathlib.Path.open',side_effect=AssertionError('ROM access')):
            self.assertEqual(index.match(game('Nova Test (Europe).m3u')).status,'matched')

    def test_special_edition_is_not_stripped_into_original(self):
        self.assertNotEqual(title_key('Nova Test (Special Edition)'),title_key('Nova Test'))

    def test_invalid_date_keeps_year_without_inventing_day(self):
        match=PS1MetadataIndex.from_dat(DAT.replace('releaseday "11"','releaseday "99"')).match(game())
        self.assertEqual(match.values['year'],1998);self.assertNotIn('release_date',match.values)

    def test_unknown_title_stays_unmatched(self):
        other=Game('Another game',Path('/Another game.chd'),'.chd','SSD')
        self.assertEqual(PS1MetadataIndex.from_dat(DAT).match(other).status,'unmatched')

    def test_cached_index_works_without_network(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'ps1-details.dat').write_text(DAT);(root/'ps1-aliases.dat').write_text('game ( name "Nova Test (Europe)" serial "SLES-12345" )')
            with patch('novapsx.ps1_metadata.urlopen',side_effect=AssertionError('network')):
                self.assertEqual(load_metadata_index(root).match(game()).status,'matched')

    def test_failed_refresh_preserves_existing_database(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'ps1-details.dat').write_text(DAT)
            with patch('novapsx.ps1_metadata.urlopen',side_effect=OSError('offline')):
                self.assertEqual(load_metadata_index(root,refresh=True).match(game()).status,'matched')
            self.assertEqual((root/'ps1-details.dat').read_text(),DAT)

    def test_download_validated_before_cache_replace(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with patch('novapsx.ps1_metadata._download',return_value=b'not a database'):
                with self.assertRaises(RuntimeError):load_metadata_index(root)
            self.assertFalse((root/'ps1-details.dat').exists())

    def test_launch_cancels_data_download_before_network_request(self):
        with patch('novapsx.ps1_metadata.urlopen') as network:
            with self.assertRaises(MetadataCancelled):_download('https://unused',999999999,lambda:True)
            network.assert_not_called()

    def test_cancelled_fetch_keeps_existing_cache(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'ps1-details.dat').write_text(DAT)
            with patch('novapsx.ps1_metadata._download',side_effect=MetadataCancelled):
                with self.assertRaises(MetadataCancelled):load_metadata_index(root,refresh=True)
            self.assertEqual((root/'ps1-details.dat').read_text(),DAT)


class LocalGameListTests(unittest.TestCase):
    def test_local_year_publisher_description_cover_and_max_players(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'images').mkdir();cover=root/'images/cover.png';cover.write_bytes(b'local')
            (root/'gamelist.xml').write_text('<gameList><game><path>./Nova Test.chd</path><releasedate>19980911T000000</releasedate><publisher>Local publisher</publisher><desc>Local description</desc><players>1-2</players><image>./images/cover.png</image></game></gameList>')
            g=game('Nova Test.chd',root);values=batocera_metadata(g)
            self.assertEqual(values['players'],2);self.assertEqual(values['publisher'],'Local publisher')
            self.assertEqual(values['year'],1998);self.assertEqual(values['description'],'Local description')
            self.assertEqual(find_cover(g),cover)

    def test_same_basename_in_two_folders_cannot_mix_years(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'a').mkdir();(root/'b').mkdir()
            (root/'gamelist.xml').write_text('<gameList><game><path>./a/Nova Test.chd</path><releasedate>19950101</releasedate></game><game><path>./b/Nova Test.chd</path><releasedate>20000101</releasedate></game></gameList>')
            self.assertEqual(batocera_metadata(game('Nova Test.chd',root/'a'))['year'],1995)
            self.assertEqual(batocera_metadata(game('Nova Test.chd',root/'b'))['year'],2000)

    def test_unknown_gamelist_day_does_not_become_fake_date(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'gamelist.xml').write_text('<gameList><game><path>./Nova Test.chd</path><releasedate>19980000</releasedate></game></gameList>')
            values=batocera_metadata(game('Nova Test.chd',root))
            self.assertEqual(values['year'],1998);self.assertEqual(values['release_date'],'')


class CatalogEnrichmentTests(unittest.TestCase):
    def test_auto_fill_and_manual_override_survive_refresh(self):
        with tempfile.TemporaryDirectory() as d:
            catalog=NovaCatalog(Path(d)/'catalog.json');g=game();catalog.sync([g])
            match=PS1MetadataIndex.from_dat(DAT).match(g);catalog.apply_metadata_matches([(g,match)])
            self.assertEqual(catalog.record(g)['metadata']['players'],2)
            catalog.update_metadata(g,'year',2001)
            catalog.apply_metadata_matches([(g,match)])
            loaded=NovaCatalog(catalog.path)
            self.assertEqual(loaded.record(g)['metadata']['year'],2001)
            self.assertEqual(loaded.record(g)['metadata_sources']['year'],'manual')

    def test_legacy_nonempty_fields_and_controller_profile_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            catalog=NovaCatalog(Path(d)/'catalog.json');g=game();record=catalog.record(g)
            record['metadata']['year']=2000;record['profile']={'controller_type':'digital','player1_device_guid':'working'}
            profile=dict(record['profile']);catalog.apply_metadata_matches([(g,PS1MetadataIndex.from_dat(DAT).match(g))])
            self.assertEqual(catalog.record(g)['metadata']['year'],2000)
            self.assertEqual(catalog.record(g)['profile'],profile)

    def test_failed_save_rolls_back_in_memory_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            catalog=NovaCatalog(Path(d)/'catalog.json');g=game();catalog.sync([g]);before=json.dumps(catalog.data)
            with patch.object(catalog,'save',side_effect=OSError('full')):
                with self.assertRaises(OSError):catalog.apply_metadata_matches([(g,PS1MetadataIndex.from_dat(DAT).match(g))])
            self.assertEqual(json.dumps(catalog.data),before)

    def test_year_order_places_unknown_last_and_never_drops_games(self):
        with tempfile.TemporaryDirectory() as d:
            catalog=NovaCatalog(Path(d)/'catalog.json')
            games=[Game(n,Path('/'+n+'.chd'),'.chd','SSD') for n in ('A','B','C')]
            catalog.record(games[0])['metadata']['year']=2000
            catalog.record(games[1])['metadata']['year']=1995
            result=ordered_games(games,catalog)
            self.assertEqual([g.title for g in result],['B','A','C']);self.assertEqual(set(result),set(games))

    def test_manual_year_without_date_does_not_gain_conflicting_auto_date(self):
        with tempfile.TemporaryDirectory() as d:
            catalog=NovaCatalog(Path(d)/'catalog.json');g=game();catalog.sync([g])
            catalog.update_metadata(g,'year',2001)
            catalog.apply_metadata_matches([(g,PS1MetadataIndex.from_dat(DAT).match(g))])
            self.assertEqual(catalog.record(g)['metadata']['year'],2001)
            self.assertFalse(catalog.record(g)['metadata']['release_date'])

    def test_empty_local_genre_does_not_block_online_enrichment(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);g=game('Nova Test (Europe).chd',root)
            (root/'gamelist.xml').write_text('<gameList><game><path>./Nova Test (Europe).chd</path><releasedate>19980911</releasedate></game></gameList>')
            catalog=NovaCatalog(root/'catalog.json');catalog.sync([g])
            catalog.apply_metadata_matches([(g,PS1MetadataIndex.from_dat(DAT).match(g))])
            self.assertEqual(catalog.record(g)['metadata']['genre'],'Puzzle')


class CoverBatchTests(unittest.TestCase):
    def test_cache_identity_does_not_collide_on_equal_basenames(self):
        self.assertNotEqual(cache_cover_path(game(root=Path('/disk/a')),Path('/cache')),cache_cover_path(game(root=Path('/disk/b')),Path('/cache')))

    def test_database_cover_name_is_tried_first(self):
        with tempfile.TemporaryDirectory() as d:
            response=Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False);response.read.return_value=b'\x89PNG\r\n\x1a\nsynthetic'
            with patch('novapsx.artwork.urlopen',return_value=response) as open_url:
                path=fetch_libretro_cover(game(),Path(d),extra_titles=('Database Title (Europe)',))
            self.assertIsNotNone(path);self.assertIn('Database%20Title',open_url.call_args.args[0].full_url)
            self.assertEqual(list(Path(d).iterdir()),[path])


class LibraryQueueTests(unittest.TestCase):
    def app(self):
        app=NovaPSXApp.__new__(NovaPSXApp);app._init_library_info()
        app.config={'library':{'download_game_details':True}};app.games=[game()];app.library_games=[game()]
        app.cover_downloads=set();app.cover_failures=set();app.cover_cache={};app.state='home';app.background_work=GameplayWorkGate();return app

    def test_repeated_drive_poll_does_not_restart_metadata_queue(self):
        app=self.app();app._schedule_library_info();app.metadata_pending.clear()
        app._schedule_library_info();self.assertEqual(len(app.metadata_pending),0)

    def test_gameplay_gate_prevents_metadata_and_cover_work(self):
        app=self.app();app._schedule_library_info();app.background_work.pause(0);app._start_background_task=Mock()
        app._advance_library_info();app._start_background_task.assert_not_called()

    def test_stale_worker_batch_cannot_replace_new_library(self):
        app=self.app();app._schedule_library_info();generation=app.metadata_generation
        app._schedule_library_info(refresh=True);app.catalog=Mock()
        app.metadata_results.put(('matches',[(game(),Match('matched',{'year':1998}))],generation))
        app._apply_library_info_results();app.catalog.apply_metadata_matches.assert_not_called()

    def test_year_resort_keeps_currently_selected_game(self):
        with tempfile.TemporaryDirectory() as d:
            app=self.app();app.catalog=NovaCatalog(Path(d)/'catalog.json')
            a=game('A.chd');b=Game('B',Path('/games/B.chd'),'.chd','SSD')
            app.library_games=[a,b];app.game_selection=0
            app.catalog.record(a)['metadata']['year']=2000;app.catalog.record(b)['metadata']['year']=1995
            app._sort_library();self.assertEqual(app.library_games[app.game_selection],a)


class FullLibraryRescanTests(unittest.TestCase):
    app = LibraryQueueTests.app

    def test_button_forces_filesystem_scan_and_coalesces_repeated_clicks(self):
        app=self.app();app.refresh_async=Mock()
        app._rescan_all_game_info();app._rescan_all_game_info()
        app.refresh_async.assert_called_once_with(clear_error=False,force_library_scan=True)
        self.assertTrue(app.metadata_full_scan_requested)

    def test_online_matching_waits_for_filesystem_scan(self):
        app=self.app();app.refresh_async=Mock();app._start_background_task=Mock()
        app._schedule_library_info();app._rescan_all_game_info();app._advance_library_info()
        app._start_background_task.assert_not_called()

    def test_new_games_included_when_scan_completes(self):
        app=self.app();app.refresh_async=Mock();app._rescan_all_game_info()
        new=game('New Game.chd');app.games.append(new)
        self.assertTrue(app._finish_game_info_scan(scanned=True,error=''))
        self.assertIn(new,app.metadata_pending)
        self.assertTrue(app.metadata_refresh_requested)
        self.assertFalse(app.metadata_full_scan_requested)

    def test_explicit_action_works_with_automatic_downloads_disabled(self):
        app=self.app();app.config['library']['download_game_details']=False
        app.config['library']['download_missing_covers']=False
        app.refresh_async=Mock();app._rescan_all_game_info()
        app._finish_game_info_scan(scanned=True,error='')
        self.assertEqual(len(app.metadata_pending),1)
        self.assertTrue(app.metadata_manual_covers)
        self.assertFalse(app.config['library']['download_game_details'])

    def test_failed_scan_does_not_start_online_matching(self):
        app=self.app();app.refresh_async=Mock();app._rescan_all_game_info()
        app._finish_game_info_scan(scanned=False,error='SSD missing')
        self.assertFalse(app.metadata_full_scan_requested)
        self.assertFalse(app.metadata_refresh_requested)
        self.assertEqual(len(app.metadata_pending),0)

    def test_confirmation_invokes_full_scan(self):
        app=self.app();app.state='metadata_status';app.metadata_selection_status=1
        app.refresh_async=Mock();app._info_confirm()
        app.refresh_async.assert_called_once()

    def test_manual_rescan_retries_previously_failed_covers(self):
        app=self.app();app.cover_failures.add('old');app.cover_cache['old']=None
        app._schedule_library_info(refresh=True)
        self.assertFalse(app.cover_failures)
        self.assertFalse(app.cover_cache)
