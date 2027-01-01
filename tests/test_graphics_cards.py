# SPDX-License-Identifier: GPL-3.0-only
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from novapsx import graphics_cards as gc
from novapsx.catalog import NovaCatalog
from novapsx.games import Game
from novapsx.launcher import import_graphics_card
from novapsx.ui import NovaPSXApp
from test_memorycards import blank_card, add_save


class GraphicsCardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "data"
        self.root.mkdir()
        self.game = Path(tmp.name) / "fixture.chd"
        self.game.write_bytes(b"synthetic test")
        self.source = self.root / "saves" / "PCSX-ReARMed" / "fixture.srm"
        self.flat = self.root / "saves" / "fixture.srm"
        self.target = gc.target_path(self.root, self.game)
        self.marker = gc.marker_path(self.root, self.game)
        self.old = bytes(add_save(blank_card(), title="ORIGINAL"))
        self.new = bytes(add_save(blank_card(), (1, 7), title="NEW"))
        self.empty = bytes(blank_card())

    def put(self, path, payload):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)

    def test_auto_missing_target_copies_verified_original(self):
        self.put(self.source, self.old)
        self.assertEqual(gc.auto_import(self.root, self.game, unique=True)["status"], "imported")
        self.assertEqual(self.target.read_bytes(), self.old)
        self.assertEqual(self.source.read_bytes(), self.old)
        self.assertTrue(self.marker.is_file())
        self.assertNotEqual(self.target.stat().st_ino, self.source.stat().st_ino)

    def test_empty_target_is_backed_up_before_copy(self):
        self.put(self.source, self.old)
        self.put(self.target, self.empty)
        result = gc.auto_import(self.root, self.game, unique=True)
        self.assertEqual(result["status"], "imported")
        self.assertEqual(Path(result["backup"]).read_bytes(), self.empty)
        self.assertEqual(self.target.read_bytes(), self.old)

    def test_conflict_requires_confirmation_and_preserves_backup(self):
        self.put(self.source, self.old)
        self.put(self.target, self.new)
        self.assertEqual(gc.auto_import(self.root, self.game, unique=True)["status"], "conflict")
        self.assertEqual(self.target.read_bytes(), self.new)
        self.assertFalse(self.marker.exists())
        plan = gc.inspect(self.root, self.game)
        with self.assertRaises(gc.CardImportError):
            gc.apply(self.root, self.game, plan)
        result = import_graphics_card(self.root, self.game, plan)
        self.assertEqual(Path(result["backup"]).read_bytes(), self.new)
        self.assertEqual(self.target.read_bytes(), self.old)
        self.assertEqual(self.source.read_bytes(), self.old)

    def test_identical_marks_without_copy(self):
        self.put(self.source, self.old)
        self.put(self.target, self.old)
        stamp = self.target.stat().st_mtime_ns
        self.assertEqual(gc.auto_import(self.root, self.game, unique=True)["status"], "identical")
        self.assertEqual(self.target.stat().st_mtime_ns, stamp)
        self.assertTrue(self.marker.is_file())

    def test_once_only_not_a_sync(self):
        self.put(self.source, self.old)
        gc.auto_import(self.root, self.game, unique=True)
        self.put(self.target, self.new)
        self.put(self.source, self.empty)
        self.assertEqual(gc.auto_import(self.root, self.game, unique=True)["status"], "already_imported")
        self.assertEqual(self.target.read_bytes(), self.new)

    def test_ambiguous_source_and_duplicate_game_are_blocked(self):
        self.put(self.source, self.old)
        self.put(self.flat, self.new)
        self.assertEqual(gc.auto_import(self.root, self.game, unique=True)["status"], "ambiguous")
        self.flat.unlink()
        self.assertFalse(gc.unambiguous_game(self.game, [self.game, self.game.parent / "other" / self.game.name]))
        self.assertEqual(gc.auto_import(self.root, self.game, unique=False)["status"], "ambiguous")
        self.assertFalse(self.target.exists())

    def test_invalid_tar_or_source_not_overwritten(self):
        self.put(self.source, b"not a card")
        self.assertEqual(gc.auto_import(self.root, self.game, unique=True)["status"], "invalid")
        self.assertFalse(self.target.exists())
        self.put(self.source, self.old)
        self.put(self.target, b"not a card")
        self.assertEqual(gc.auto_import(self.root, self.game, unique=True)["status"], "invalid")
        self.assertEqual(self.target.read_bytes(), b"not a card")

    def test_symlink_is_blocked(self):
        self.put(self.flat, self.old)
        self.source.parent.mkdir(parents=True)
        self.source.symlink_to(self.flat)
        self.assertEqual(gc.auto_import(self.root, self.game, unique=True)["status"], "invalid")
        self.assertFalse(self.target.exists())

    def test_changed_card_invalidates_confirmed_plan(self):
        self.put(self.source, self.old)
        self.put(self.target, self.new)
        plan = gc.inspect(self.root, self.game)
        self.put(self.target, self.empty)
        with self.assertRaises(gc.CardImportError):
            gc.apply(self.root, self.game, plan, replace_occupied=True)
        self.assertEqual(self.target.read_bytes(), self.empty)

    def test_no_source_does_not_create_target_or_marker(self):
        result = gc.auto_import(self.root, self.game, unique=True)
        self.assertEqual(result["status"], "no_source")
        self.assertFalse(self.target.exists())
        self.assertFalse(self.marker.exists())

    def test_menu_confirmation_defaults_to_cancel(self):
        self.put(self.source, self.old)
        self.put(self.target, self.new)
        app = NovaPSXApp.__new__(NovaPSXApp)
        game = Game("Fixture", self.game, ".chd", "SSD")
        app.room_game = game
        app.games = [game]
        app.catalog = NovaCatalog(self.root / "catalog.json")
        app.config = {"emulator": {"data_root": str(self.root)}}
        app.state = "game_profile"
        with patch("novapsx.ui.validate_ps1_media"):
            app._open_nova_card_import()
            self.assertEqual(app.state, "nova_card_import")
            self.assertEqual(app.card_import_selection, 1)
            app._confirm_nova_card_import()
            self.assertEqual(app.state, "game_profile")
            self.assertEqual(self.target.read_bytes(), self.new)
            app._open_nova_card_import()
            app.card_import_selection = 0
            app._confirm_nova_card_import()
        self.assertEqual(self.target.read_bytes(), self.old)
        self.assertEqual(self.source.read_bytes(), self.old)
        self.assertEqual(app.error, "")


if __name__ == "__main__":
    unittest.main()
