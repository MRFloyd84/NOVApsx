# SPDX-License-Identifier: GPL-3.0-only
import tempfile
import unittest
from pathlib import Path

from novapsx.drives import Drive
from novapsx.savegames import (
    choose_backup_root,
    create_backup,
    move_to_trash,
    restore_backup,
    scan_backups,
    scan_savegames,
    used_ps1_blocks,
)


class SavegameTests(unittest.TestCase):
    def test_standard_memory_card_reports_allocated_blocks(self):
        with tempfile.TemporaryDirectory() as raw:
            card = bytearray(128 * 1024)
            card[:2] = b"MC"
            card[128] = 0x51
            card[256] = 0x52
            path = Path(raw) / "Tekken 2.srm"
            path.write_bytes(card)
            self.assertEqual(used_ps1_blocks(path), 2)

    def test_scan_finds_savegames_and_states_but_ignores_other_files(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            saves = home / ".local" / "share" / "novapsx" / "saves"
            states = home / ".local" / "share" / "novapsx" / "states"
            saves.mkdir(parents=True)
            states.mkdir(parents=True)
            (saves / "Tekken 2.srm").write_bytes(b"save")
            (saves / "notes.txt").write_text("ignore", encoding="utf-8")
            (states / "Ridge Racer.state").write_bytes(b"state")

            entries = scan_savegames({}, home=home)

        self.assertEqual({entry.title for entry in entries}, {"Tekken 2", "Ridge Racer"})
        self.assertEqual({entry.kind for entry in entries}, {"SAVEGAME", "SAVESTATE"})

    def test_scan_finds_core_sorted_saves_recursively(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            root = home / ".local" / "share" / "novapsx"
            core_saves = root / "saves" / "PCSX-ReARMed"
            core_states = root / "states" / "PCSX-ReARMed"
            core_saves.mkdir(parents=True)
            core_states.mkdir(parents=True)
            (core_saves / "Hugo (Germany).srm").write_bytes(b"save")
            (core_states / "Hugo (Germany).state1").write_bytes(b"state")
            hidden = root / "saves" / ".staging"
            hidden.mkdir()
            (hidden / "Hidden.srm").write_bytes(b"hidden")

            entries = scan_savegames({}, home=home)

        self.assertEqual(
            {(entry.title, entry.kind) for entry in entries},
            {("Hugo (Germany)", "SAVEGAME"), ("Hugo (Germany)", "SAVESTATE")},
        )

    def test_backup_restore_and_trash_are_recoverable(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw)
            save = home / ".local" / "share" / "novapsx" / "saves" / "Hugo.srm"
            save.parent.mkdir(parents=True)
            save.write_bytes(b"old")
            entry = scan_savegames({}, home=home)[0]
            backup_root = home / "backups"
            backup = create_backup(entry, backup_root)
            save.write_bytes(b"new")

            restore_backup(entry, backup, backup_root)
            self.assertEqual(save.read_bytes(), b"old")
            self.assertGreaterEqual(len(scan_backups(entry, backup_root)), 2)

            moved = move_to_trash(entry, {}, home=home)
            self.assertFalse(save.exists())
            self.assertEqual(moved.read_bytes(), b"old")

    def test_writable_external_drive_is_preferred_but_read_only_is_not(self):
        with tempfile.TemporaryDirectory() as raw:
            home = Path(raw) / "home"
            mount = Path(raw) / "games"
            mount.mkdir()
            common = dict(
                device="/dev/sda1",
                label="PS1_GAMES",
                uuid="test",
                fstype="ext4",
                size="1G",
                mountpoint=str(mount),
                transport="usb",
                removable=False,
                hotplug=True,
            )
            writable = Drive(**common, read_only=False)
            read_only = Drive(**common, read_only=True)

            external, label = choose_backup_root({}, [writable], home=home)
            local, local_label = choose_backup_root({}, [read_only], home=home)

        self.assertEqual(external, mount / "NovaPSX-Backups")
        self.assertEqual(label, "PS1_GAMES")
        self.assertEqual(local, home / ".local" / "share" / "novapsx" / "backups")
        self.assertEqual(local_label, "LOKALER SPEICHER")

    def test_restore_blocks_backup_outside_selected_root(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            save = root / "saves" / "Game.srm"
            save.parent.mkdir()
            save.write_bytes(b"save")
            entry = scan_savegames({"data_root": str(root)})[0]
            outside = root / "outside.srm"
            outside.write_bytes(b"bad")
            backup = create_backup(entry, root / "backups")
            forged = type(backup)(outside, outside.stat().st_size, outside.stat().st_mtime)

            with self.assertRaises(RuntimeError):
                restore_backup(entry, forged, root / "backups")


if __name__ == "__main__":
    unittest.main()
