# SPDX-License-Identifier: GPL-3.0-only
import importlib.util
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('public_check', Path(__file__).resolve().parents[1] / 'scripts/check-public-source.py')
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


class PublicSourceCheckTests(unittest.TestCase):
    def test_release_guard_rejects_user_assets_and_external_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'firmware.bin').write_bytes(b'not real firmware')
            (root/'save.srm').write_bytes(b'test')
            (root/'external').symlink_to('/tmp', target_is_directory=True)
            (root/'private').mkdir()
            issues = checker.check(root)
            self.assertTrue(any('firmware.bin' in issue for issue in issues))
            self.assertTrue(any('save.srm' in issue for issue in issues))
            self.assertTrue(any('Symlink' in issue for issue in issues))
            self.assertTrue(any('Private/user-data' in issue for issue in issues))

    def test_public_defaults_cannot_reenable_firmware_staging(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root/'config').mkdir()
            config = root/'config/novapsx.json'
            config.write_text('{"emulator":{"install_bundled_bios":false}}')
            self.assertEqual(checker.check(root), [])
            config.write_text('{"emulator":{"install_bundled_bios":true}}')
            self.assertIn('Public default must not stage bundled firmware', checker.check(root))
