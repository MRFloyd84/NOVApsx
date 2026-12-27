# SPDX-License-Identifier: GPL-3.0-only
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_memorycards import blank_card, add_save
from novapsx.card_safety import protect_cards
from novapsx.memorycards import MemoryCardError
from novapsx.savegames import scan_savegames, create_backup, restore_backup, scan_backups, verify_backup, adopt_legacy_backup
from novapsx.storage import atomic_write, atomic_copy


class SaveHardeningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = {'data_root': str(self.root)}
        self.card = self.root/'saves/PCSX-ReARMed/Test.srm'
        self.card.parent.mkdir(parents=True)
        self.original = bytes(add_save(blank_card()))
        self.card.write_bytes(self.original)
        self.entry = scan_savegames(self.settings, home=self.root)[0]
        self.backups = self.root/'backups'

    def test_recursive_snapshot_recovers_same_size_corruption(self):
        protect_cards(self.root)
        self.card.write_bytes(b'X'*131072)
        protect_cards(self.root)
        self.assertEqual(self.card.read_bytes(), self.original)
        self.assertEqual(self.card.with_suffix('.srm.corrupt').read_bytes(), b'X'*131072)

    def test_corruption_without_valid_snapshot_blocks_launch(self):
        self.card.write_bytes(b'X'*131072)
        with self.assertRaises(MemoryCardError):
            protect_cards(self.root)
        self.assertEqual(self.card.read_bytes(), b'X'*131072)

    def test_repair_write_failure_keeps_damaged_original_at_live_path(self):
        protect_cards(self.root)
        self.card.write_bytes(b'broken')
        with patch('novapsx.card_safety.atomic_write', side_effect=OSError('full')):
            with self.assertRaises(OSError):
                protect_cards(self.root)
        self.assertEqual(self.card.read_bytes(), b'broken')
        self.assertEqual(self.card.with_suffix('.srm.corrupt').read_bytes(), b'broken')

    def test_nested_card_cannot_inherit_ambiguous_flat_legacy_snapshot(self):
        old = self.root/'memory-card-safety/saves/Test.srm'
        old.parent.mkdir(parents=True)
        old.write_bytes(self.original)
        self.card.write_bytes(b'broken')
        with self.assertRaises(MemoryCardError):
            protect_cards(self.root)

    def test_valid_flat_legacy_snapshot_is_migrated_without_deletion(self):
        self.card.unlink()
        self.card = self.root/'saves/Old.srm'
        old = self.root/'memory-card-safety/saves/Old.srm'
        old.parent.mkdir(parents=True)
        old.write_bytes(self.original)
        self.card.write_bytes(b'broken')
        protect_cards(self.root)
        self.assertEqual(self.card.read_bytes(), self.original)
        self.assertEqual(old.read_bytes(), self.original)

    def test_three_valid_generations_are_retained(self):
        for index in range(5):
            self.card.write_bytes(add_save(blank_card(), title=f'SAVE {index}'))
            protect_cards(self.root)
        self.assertEqual(len(list((self.root/'memory-card-safety').rglob('*.card'))), 3)

    def test_same_basename_in_different_core_folders_has_distinct_backups(self):
        other = self.root/'saves/Other/Test.srm'
        other.parent.mkdir()
        other.write_bytes(blank_card())
        entries = scan_savegames(self.settings, home=self.root)
        backups = [create_backup(entry, self.backups) for entry in entries]
        self.assertNotEqual(backups[0].path.parent, backups[1].path.parent)
        with self.assertRaises(RuntimeError):
            restore_backup(entries[0], backups[1], self.backups)

    def test_hash_mismatch_blocks_restore_without_touching_live_card(self):
        backup = create_backup(self.entry, self.backups)
        backup.path.write_bytes(blank_card())
        with self.assertRaises(RuntimeError):
            restore_backup(self.entry, backup, self.backups)
        self.assertEqual(self.card.read_bytes(), self.original)

    def test_corrupted_live_card_can_be_restored_with_quarantine_backup(self):
        backup = create_backup(self.entry, self.backups)
        damaged = b'X'*131072
        self.card.write_bytes(damaged)
        restore_backup(self.entry, backup, self.backups)
        self.assertEqual(self.card.read_bytes(), self.original)
        snapshots = scan_backups(self.entry, self.backups)
        self.assertTrue(all(item.path.read_bytes() != damaged for item in snapshots))
        quarantine_path = next(path for path in self.backups.rglob('*.srm') if path.read_bytes() == damaged)
        from novapsx.savegames import BackupEntry
        quarantine = BackupEntry(quarantine_path, len(damaged), quarantine_path.stat().st_mtime, True)
        with self.assertRaises(RuntimeError):
            verify_backup(self.entry, quarantine, self.backups)

    def test_restore_io_failure_keeps_previous_card(self):
        backup = create_backup(self.entry, self.backups)
        changed = bytes(blank_card())
        self.card.write_bytes(changed)
        with patch('novapsx.savegames.atomic_copy', side_effect=OSError('readonly')):
            with self.assertRaises(RuntimeError):
                restore_backup(self.entry, backup, self.backups)
        self.assertEqual(self.card.read_bytes(), changed)

    def test_malformed_backup_manifest_is_ignored(self):
        backup = create_backup(self.entry, self.backups)
        backup.path.with_name(backup.path.name+'.json').write_text('[]')
        self.assertEqual(scan_backups(self.entry, self.backups), [])

    def test_legacy_backup_requires_explicit_adoption(self):
        legacy = self.backups/'savegame/Test.srm/old.srm'
        legacy.parent.mkdir(parents=True)
        legacy.write_bytes(self.original)
        old = scan_backups(self.entry, self.backups)[0]
        self.assertFalse(old.has_manifest)
        with self.assertRaises(RuntimeError):
            restore_backup(self.entry, old, self.backups)
        migrated = adopt_legacy_backup(self.entry, old, self.backups)
        self.assertEqual(verify_backup(self.entry, migrated, self.backups)['format'], 'raw-ps1')
        self.assertTrue(legacy.exists())

    def test_states_inside_saves_and_duckstation_cards_are_listed(self):
        (self.card.parent/'Test.state1').write_bytes(b'state')
        (self.card.parent/'Test.state1.png').write_bytes(b'png')
        duck = self.root/'.local/share/duckstation/memcards/Test.mcd'
        duck.parent.mkdir(parents=True)
        duck.write_bytes(blank_card())
        entries = scan_savegames(self.settings, home=self.root)
        self.assertEqual(len(entries), 3)
        self.assertEqual(sum(entry.kind == 'SAVESTATE' for entry in entries), 1)
        self.assertEqual(len({entry.identity for entry in entries}), 3)

    def test_atomic_write_validation_failure_preserves_target_and_cleans_temp(self):
        with self.assertRaises(ValueError):
            atomic_write(self.card, b'bad', lambda path: (_ for _ in ()).throw(ValueError('invalid')))
        self.assertEqual(self.card.read_bytes(), self.original)
        self.assertEqual(list(self.card.parent.glob('.*.tmp')), [])

    def test_atomic_copy_fsync_failure_preserves_target(self):
        source = self.root/'source'
        source.write_bytes(b'new')
        with patch('novapsx.storage.os.fsync', side_effect=OSError('full')):
            with self.assertRaises(OSError):
                atomic_copy(source, self.card)
        self.assertEqual(self.card.read_bytes(), self.original)
        self.assertEqual(list(self.card.parent.glob('.*.tmp')), [])

    def test_symlink_restore_target_is_rejected(self):
        backup = create_backup(self.entry, self.backups)
        outside = self.root/'outside.srm'
        self.card.rename(outside)
        self.card.symlink_to(outside)
        with self.assertRaises(RuntimeError):
            restore_backup(self.entry, backup, self.backups)
        self.assertEqual(outside.read_bytes(), self.original)
