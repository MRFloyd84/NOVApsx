# SPDX-License-Identifier: GPL-3.0-only
"""Public builds must keep real verification paths without real BIOS fixtures."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bios_fixture import PAYLOAD, recognised_bios, synthetic_bundled_source
from novapsx.launcher import LaunchError, prepare_runtime_config, prepare_duckstation_runtime, stage_bundled_bios
from novapsx.ps1 import inspect_ps1_bios, select_ps1_bios


class PublicBiosTests(unittest.TestCase):
    def test_synthetic_bytes_are_not_a_valid_bios_in_production(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);(root/'scph1001.bin').write_bytes(PAYLOAD)
            self.assertEqual(inspect_ps1_bios(root),())
            with recognised_bios(root):
                self.assertEqual(len(inspect_ps1_bios(root)),2)
            self.assertEqual(inspect_ps1_bios(root),())

    def test_hash_verification_rejects_a_modified_registered_fixture(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            with recognised_bios(root) as path:
                data=bytearray(path.read_bytes());data[-1]^=1;path.write_bytes(data)
                self.assertEqual(inspect_ps1_bios(root),())
                self.assertIsNone(select_ps1_bios(root,'NTSC-U').selected)

    def test_wrong_size_is_rejected_despite_known_fixture_hash(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            with recognised_bios(root) as path:
                path.write_bytes(PAYLOAD[:-1])
                self.assertEqual(inspect_ps1_bios(root),())

    def test_corrupt_optional_source_never_creates_target_bios(self):
        with synthetic_bundled_source() as source, tempfile.TemporaryDirectory() as raw:
            (source/'scph1001.bin').write_bytes(b'corrupt source')
            destination=Path(raw)
            with self.assertRaises(LaunchError):stage_bundled_bios(destination)
            self.assertFalse((destination/'bios'/'scph1001.bin').exists())

    def test_missing_optional_assets_allow_both_runtime_configs(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);empty_project=root/'empty-project';empty_project.mkdir()
            with patch('novapsx.launcher.PROJECT_ROOT',empty_project):
                config=prepare_runtime_config({},home=root/'retroarch')
                duck=prepare_duckstation_runtime({},home=root/'duckstation')
            self.assertTrue(config.is_file())
            self.assertTrue((duck/'settings.ini').is_file())
            self.assertFalse((duck/'bios'/'scph1001.bin').exists())
            self.assertTrue(select_ps1_bios(duck/'bios','PAL').warning)
