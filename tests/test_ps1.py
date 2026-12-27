# SPDX-License-Identifier: GPL-3.0-only
import tempfile
import unittest
from pathlib import Path
from bios_fixture import recognised_bios

from novapsx.ps1 import (
    PS1MediaError,
    detect_ps1_region,
    inspect_ps1_bios,
    normalize_controller_type,
    normalize_memory_card_mode,
    prepare_ps1_launch_settings,
    protect_memory_card_files,
    select_ps1_bios,
    validate_ps1_media,
)


class PS1MediaTests(unittest.TestCase):
    def test_cue_requires_every_referenced_track(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            cue = root / "Ridge Racer (Europe).cue"
            cue.write_text('FILE "Ridge Racer.bin" BINARY\n  TRACK 01 MODE2/2352\n', encoding="utf-8")
            with self.assertRaisesRegex(PS1MediaError, "CUE-Spur fehlt"):
                validate_ps1_media(cue)
            (root / "Ridge Racer.bin").write_bytes(b"disc-data")
            check = validate_ps1_media(cue)

        self.assertEqual(check.extension, ".cue")
        self.assertEqual(len(check.referenced_files), 1)

    def test_m3u_checks_all_discs_recursively(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "Disc 1.chd").write_bytes(b"MComprHD")
            playlist = root / "Game.m3u"
            playlist.write_text("Disc 1.chd\nDisc 2.chd\n", encoding="utf-8")
            with self.assertRaisesRegex(PS1MediaError, "Spieldatei fehlt"):
                validate_ps1_media(playlist)
            (root / "Disc 2.chd").write_bytes(b"MComprHD")
            check = validate_ps1_media(playlist)

        self.assertEqual(len(check.referenced_files), 2)

    def test_invalid_chd_and_pbp_headers_are_rejected(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            chd = root / "bad.chd"
            pbp = root / "bad.pbp"
            chd.write_bytes(b"not-a-chd")
            pbp.write_bytes(b"PBP0")
            with self.assertRaisesRegex(PS1MediaError, "CHD-Header"):
                validate_ps1_media(chd)
            with self.assertRaisesRegex(PS1MediaError, "PBP-Header"):
                validate_ps1_media(pbp)


class PS1RegionTests(unittest.TestCase):
    def test_metadata_wins_and_filename_is_safe_fallback(self):
        self.assertEqual(detect_ps1_region(Path("Game (USA).chd"), "PAL"), "PAL")
        self.assertEqual(detect_ps1_region(Path("Game (Japan).chd")), "NTSC-J")
        self.assertEqual(detect_ps1_region(Path("Game.chd")), "AUTO")

    def test_serial_prefixes_identify_all_three_ps1_regions(self):
        self.assertEqual(detect_ps1_region(Path("SCES-00967.chd")), "PAL")
        self.assertEqual(detect_ps1_region(Path("SLUS_00402.chd")), "NTSC-U")
        self.assertEqual(detect_ps1_region(Path("SLPS-01222.chd")), "NTSC-J")

    def test_pal_launch_uses_50hz_and_four_players_enable_one_multitap(self):
        settings = prepare_ps1_launch_settings(
            {"ps1_region": "auto", "match_content_refresh": True, "multitap": "auto"},
            Path("Micro Machines (Europe).chd"),
            {"players": 4},
        )
        self.assertEqual(settings["ps1_region"], "pal")
        self.assertEqual(settings["output_refresh_hz"], 50.0)
        self.assertEqual(settings["multitap"], "port 1 only")

    def test_unknown_region_keeps_selected_output_and_two_players_disable_multitap(self):
        settings = prepare_ps1_launch_settings(
            {"output_refresh_hz": 60, "multitap": "auto"},
            Path("Unknown Game.iso"),
            {"players": 2},
        )
        self.assertEqual(settings["output_refresh_hz"], 60)
        self.assertEqual(settings["multitap"], "disabled")

    def test_legacy_analog_profile_becomes_dualshock_without_changing_layout(self):
        settings = prepare_ps1_launch_settings(
            {"controller_type": "analog", "memory_card_2": True},
            Path("Game (USA).chd"),
            {"players": 2},
        )
        self.assertEqual(settings["controller_type_p1"], "dualshock")
        self.assertEqual(settings["controller_type_p2"], "dualshock")
        self.assertEqual(settings["memory_card_1"], "per_game")
        self.assertEqual(settings["memory_card_2"], "shared")
        self.assertEqual(settings["players"], 2)

    def test_connected_second_controller_is_kept_when_metadata_is_missing(self):
        settings = prepare_ps1_launch_settings(
            {"player2_layout": {"enabled": True}},
            Path("Unknown Game.chd"),
        )
        self.assertEqual(settings["players"], 2)
        self.assertEqual(settings["multitap"], "disabled")


class PS1BiosTests(unittest.TestCase):
    def test_hash_registered_fixture_is_identified_as_ntsc_u(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            with recognised_bios(root):
                bios = inspect_ps1_bios(root)
                selected = select_ps1_bios(root, "NTSC-U")
        self.assertEqual(len(bios), 1)
        self.assertEqual(bios[0].region, "NTSC-U")
        self.assertIsNotNone(selected.selected)
        self.assertEqual(selected.warning, "")

    def test_wrong_region_bios_is_reported_not_silently_selected(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            with recognised_bios(root):
                selected = select_ps1_bios(root, "PAL")
        self.assertIsNone(selected.selected)
        self.assertIn("Kein passendes PAL-BIOS", selected.warning)


class PS1ControllerAndMemoryTests(unittest.TestCase):
    def test_controller_and_memory_names_are_normalized(self):
        self.assertEqual(normalize_controller_type("analog"), "dualshock")
        self.assertEqual(normalize_controller_type("Dual Analog"), "dual_analog")
        self.assertEqual(normalize_controller_type("unknown"), "digital")
        self.assertEqual(normalize_memory_card_mode(True, slot=2), "shared")
        self.assertEqual(normalize_memory_card_mode("per-game", slot=1), "per_game")

    def test_valid_card_is_snapshotted_and_bad_card_is_recovered(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            saves = root / "saves"
            saves.mkdir()
            card = saves / "Tekken 2.srm"
            from test_memorycards import blank_card
            original = bytes(blank_card())
            card.write_bytes(original)
            self.assertEqual(protect_memory_card_files(root), (card,))
            card.write_bytes(b"broken")
            self.assertEqual(protect_memory_card_files(root), (card,))
            self.assertEqual(card.read_bytes(), original)
            self.assertEqual(card.with_suffix(".srm.corrupt").read_bytes(), b"broken")

    def test_bad_card_without_snapshot_blocks_launch(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            saves = root / "saves"
            saves.mkdir()
            (saves / "bad.srm").write_bytes(b"broken")
            with self.assertRaisesRegex(PS1MediaError, "Start abgebrochen"):
                protect_memory_card_files(root)


if __name__ == "__main__":
    unittest.main()
