# SPDX-License-Identifier: GPL-3.0-only
import tempfile
import unittest
from pathlib import Path

from novapsx.games import (
    Game,
    clean_title,
    collapse_game_variants,
    library_scan_required,
    scan_games,
)


class GameScanTests(unittest.TestCase):
    def test_scans_launchable_files_but_not_bin_tracks(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "Tekken 2 (Europe).chd").touch()
            (root / "Ridge Racer.cue").touch()
            (root / "Ridge Racer.bin").touch()
            (root / "cover.jpg").touch()
            games = scan_games([(root, "PS1_GAMES")])
        self.assertEqual([game.title for game in games], ["Ridge Racer", "Tekken 2"])

    def test_title_cleanup(self):
        self.assertEqual(clean_title(Path("Metal_Gear_Solid (Europe) [Disc 1].chd")), "Metal Gear Solid")

    def test_missing_root_is_ignored(self):
        games = scan_games([(Path("/definitely/not/here"), "missing")])
        self.assertEqual(games, [])

    def test_hidden_directories_and_directory_symlinks_are_skipped(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            hidden = root / ".Trash-1000"
            hidden.mkdir()
            (hidden / "Deleted Game.chd").touch()
            visible = root / "roms" / "psx"
            visible.mkdir(parents=True)
            (visible / "Wipeout.chd").touch()
            (root / "linked-roms").symlink_to(visible, target_is_directory=True)
            games = scan_games([(root, "PS1_GAMES")])

        self.assertEqual([game.title for game in games], ["Wipeout"])

    def test_overlapping_roots_do_not_duplicate_the_same_file(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            nested = root / "roms"
            nested.mkdir()
            (nested / "Tekken 3.chd").touch()
            games = scan_games([(root, "SSD"), (nested, "ROM-PFAD")])

        self.assertEqual(len(games), 1)

    def test_file_symlink_is_supported_without_duplicate_entry(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            game = root / "Ridge Racer.chd"
            game.touch()
            (root / "Ridge Racer Link.chd").symlink_to(game)
            games = scan_games([(root, "SSD")])

        self.assertEqual(len(games), 1)

    def test_periodic_drive_poll_reuses_library_until_rescan_is_due(self):
        roots = (("/mnt/ps1", "PS1"),)
        self.assertFalse(
            library_scan_required(
                force=False,
                scan_complete=True,
                previous_roots=roots,
                current_roots=roots,
                previous_scan_at=100.0,
                now=119.0,
                rescan_seconds=120.0,
            )
        )
        self.assertTrue(
            library_scan_required(
                force=False,
                scan_complete=True,
                previous_roots=roots,
                current_roots=(("/mnt/new", "NEW"),),
                previous_scan_at=100.0,
                now=101.0,
                rescan_seconds=120.0,
            )
        )

    def test_forced_and_timed_library_rescans_are_honored(self):
        roots = (("/mnt/ps1", "PS1"),)
        common = dict(
            scan_complete=True,
            previous_roots=roots,
            current_roots=roots,
            previous_scan_at=100.0,
            rescan_seconds=120.0,
        )
        self.assertTrue(library_scan_required(force=True, now=101.0, **common))
        self.assertTrue(library_scan_required(force=False, now=220.0, **common))

    def test_library_collapses_format_variants_without_deleting_scanner_entries(self):
        variants = [
            Game("Castlevania", Path("/games/Castlevania.cue"), ".cue", "SSD"),
            Game("Castlevania", Path("/games/Castlevania.pbp"), ".pbp", "SSD"),
            Game("Blade", Path("/games/Blade.chd"), ".chd", "SSD"),
        ]
        visible = collapse_game_variants(variants)
        self.assertEqual([game.title for game in visible], ["Blade", "Castlevania"])
        self.assertEqual(visible[1].extension, ".pbp")

    def test_library_prefers_multidisc_playlist(self):
        variants = [
            Game("Metal Gear Solid", Path("/games/Metal Gear Solid (Disc 1).chd"), ".chd", "SSD"),
            Game("Metal Gear Solid", Path("/games/Metal Gear Solid.m3u"), ".m3u", "SSD"),
        ]
        self.assertEqual(collapse_game_variants(variants)[0].extension, ".m3u")


if __name__ == "__main__":
    unittest.main()
