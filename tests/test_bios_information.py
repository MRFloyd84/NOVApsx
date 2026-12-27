# SPDX-License-Identifier: GPL-3.0-only
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from bios_fixture import recognised_bios
from novapsx import diagnostics
from novapsx.launcher import EmulatorSpec
from novapsx.ui import NovaPSXApp


class BiosInformationTests(unittest.TestCase):
    def make_app(self, root):
        app=NovaPSXApp.__new__(NovaPSXApp)
        app.config={'emulator': {'data_root': str(root)}}
        app.emulator=EmulatorSpec('retroarch','retroarch',Path('/core/pcsx_rearmed_libretro.so'))
        app._draw_info_rows=Mock()
        return app

    def test_bios_screen_recognises_renamed_hash_verified_firmware(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);(root/'bios').mkdir();app=self.make_app(root)
            with recognised_bios(root/'bios'):
                app._draw_bios_info(None)
            rows=dict(app._draw_info_rows.call_args.args[1])
            self.assertIn('SCPH-1001 fixture',rows['NTSC-U'])
            self.assertEqual(rows['PAL'],'FEHLT ODER UNGÜLTIG')
            self.assertEqual(rows['BIOS-ORDNER'],str(root/'bios'))

    def test_repeated_frames_do_not_rehash_bios_and_refresh_after_interval(self):
        app=self.make_app(Path('/unused'))
        with patch('novapsx.ui.inspect_ps1_bios',return_value=()) as inspect, \
             patch('novapsx.ui.time.monotonic',side_effect=[0,1,4,5]):
            for _ in range(4):app._draw_bios_info(None)
            self.assertEqual(inspect.call_count,2)

    def test_duckstation_bios_screen_uses_its_actual_runtime_directory(self):
        app=self.make_app(Path('/nova-data'))
        app.emulator=EmulatorSpec('duckstation','duckstation',None)
        with patch('novapsx.ui.Path.home',return_value=Path('/test-home')), \
             patch('novapsx.ui.inspect_ps1_bios',return_value=()) as inspect:
            app._draw_bios_info(None)
        inspect.assert_called_once_with(Path('/test-home/.local/share/duckstation/bios'))

    def test_cli_reports_renamed_valid_bios_instead_of_requiring_private_filename(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);(root/'bios').mkdir();app=self.make_app(root);output=io.StringIO()
            with recognised_bios(root/'bios'), \
                 patch('novapsx.diagnostics.load_config',return_value=app.config), \
                 patch('novapsx.diagnostics.detect_emulator',return_value=app.emulator), \
                 patch('novapsx.diagnostics.prepare_runtime_config',return_value=root/'runtime.cfg'), \
                 redirect_stdout(output):
                self.assertEqual(diagnostics.main(),0)
            self.assertIn('BIOS NTSC-U: SCPH-1001 fixture (renamed.bin)',output.getvalue())
            self.assertIn('BIOS PAL: MISSING / INVALID',output.getvalue())
