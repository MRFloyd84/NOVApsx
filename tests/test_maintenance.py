# SPDX-License-Identifier: GPL-3.0-only
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock
from novapsx.catalog import NovaCatalog
from novapsx.games import Game
from novapsx.health import SystemHealth
from novapsx.maintenance import (save_compatibility, game_sessions, collect_snapshot,
                                backup_archives, export_snapshot, session_settings)
from novapsx.maintenance_ui import MaintenanceMixin


class MaintenanceTests(unittest.TestCase):
    def fixture(self, root):
        return NovaCatalog(root / "catalog.json"), Game("Test", root/"Test.chd", ".chd", "PS1")

    def test_preset_keeps_bios_card_and_unrelated_game(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); catalog, game=self.fixture(root)
            record=catalog.record(game)
            record["profile"]={"memory_card_1":"shared", "backend":"duckstation", "game_volume":40}
            other=Game("Other",root/"Other.chd",".chd","PS1")
            save_compatibility(catalog, game, status="AUFFÄLLIG", issue="BILD", note="Test\nline", preset="GRAFIK 2X")
            profile=record["profile"]
            self.assertEqual(profile["internal_resolution"],"2x")
            self.assertEqual(profile["memory_card_1"],"shared")
            self.assertEqual(profile["backend"],"duckstation")
            self.assertEqual(profile["game_volume"],40)
            self.assertEqual(catalog.record(other)["profile"],{})
            self.assertEqual(NovaCatalog(catalog.path).record(game)["compatibility"]["note"],"Testline")

    def test_failed_write_restores_record(self):
        with tempfile.TemporaryDirectory() as raw:
            catalog,game=self.fixture(Path(raw))
            with patch.object(catalog,"save",side_effect=OSError("disk")):
                with self.assertRaises(OSError):
                    save_compatibility(catalog,game,status="FUNKTIONIERT")
            self.assertNotIn("compatibility",catalog.record(game))

    def test_session_comparison_preserves_missing_and_excludes_running(self):
        with tempfile.TemporaryDirectory() as raw:
            catalog,game=self.fixture(Path(raw))
            first=catalog.start_session(game)
            catalog.finish_session(game,first,0,{"fps":50,"peak_rss_mb":42})
            second=catalog.start_session(game)
            catalog.finish_session(game,second,0,{"fps":None,"average_cpu_percent":22})
            catalog.start_session(game)
            records=game_sessions(catalog,game)
            self.assertEqual(len(records),2)
            self.assertIsNone(records[0]["fps"])
            self.assertEqual(records[1]["fps"],50)
            self.assertIsNone(records[1]["average_cpu_percent"])

    def test_session_settings_excludes_private_paths_and_controller(self):
        emulator=SimpleNamespace(name="retroarch",core_path=Path("/private/pcsx.so"))
        result=session_settings(emulator,{"internal_resolution":"native","data_root":"/private","controller_port_p1":9})
        self.assertEqual(result,{"internal_resolution":"native","backend":"retroarch","core":"pcsx.so"})

    def test_archive_scan_ignores_unmounted_empty_symlink_and_other_files(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw); backup=root/"NovaPSX-Backups";backup.mkdir()
            (backup/"novapsx-2026-12-27_01-00-00.tar.gz").write_bytes(b"fixture")
            (backup/"novapsx-2026-12-27_02-00-00.tar.gz").touch()
            (backup/"novapsx-2026-12-27_03-00-00.tar.gz").symlink_to(backup/"novapsx-2026-12-27_01-00-00.tar.gz")
            (backup/"private.txt").write_text("private")
            drives=[SimpleNamespace(mountpoint=str(root))]
            with patch("novapsx.maintenance.os.path.ismount",return_value=False):
                self.assertEqual(backup_archives(drives)["archive_count"],0)
            with patch("novapsx.maintenance.os.path.ismount",return_value=True):
                result=backup_archives(drives)
            self.assertEqual(result["archive_count"],1)
            self.assertEqual(result["mounted_targets"],1)

    def test_local_export_does_not_include_arbitrary_systemctl_fields(self):
        result=Mock(stdout="LoadState=loaded\nActiveState=active\nFragmentPath=/private\nResult=success\n",returncode=0)
        runner=Mock(return_value=result)
        snapshot=collect_snapshot([],2,runner=runner,health_reader=lambda:SystemHealth(50,20,30,0.2,False,(),0))
        with tempfile.TemporaryDirectory() as raw:
            path=export_snapshot(Path(raw),snapshot)
            payload=path.read_text()
        self.assertNotIn("/private",payload)
        self.assertEqual(json.loads(payload)["controller_count"],2)
        self.assertEqual(runner.call_count,3)
        for call in runner.call_args_list:
            self.assertEqual(call.args[0][:2],["systemctl","show"])

    def test_preset_cancel_does_not_change_profile(self):
        with tempfile.TemporaryDirectory() as raw:
            catalog,game=self.fixture(Path(raw))
            app=MaintenanceMixin(); app._init_maintenance()
            app.catalog=catalog;app.room_game=game;app.state="compatibility";app.compat_selection=3
            app._maintenance_confirm()
            self.assertEqual(app.state,"preset_confirm")
            self.assertEqual(app.compat_selection,1)
            app._maintenance_confirm()
            self.assertEqual(catalog.record(game)["profile"],{})

    def test_all_new_screens_draw_in_both_languages(self):
        try:
            import pygame
        except ImportError:
            self.skipTest("pygame unavailable")
        from novapsx.ui import NovaPSXApp
        pygame.font.init()
        with tempfile.TemporaryDirectory() as raw:
            app=NovaPSXApp.__new__(NovaPSXApp);app._init_maintenance();app._init_update()
            app.pg=pygame;app.screen=pygame.Surface((960,720),pygame.SRCALPHA)
            app.catalog,app.room_game=self.fixture(Path(raw))
            app._panel_cache={};app.font=pygame.font.Font(None,23);app.font_small=pygame.font.Font(None,17)
            app.font_title=pygame.font.Font(None,44)
            app.maintenance_snapshot=collect_snapshot([],0,runner=Mock(return_value=Mock(stdout="")),health_reader=lambda:SystemHealth(50,20,30,.1,False,(),0))
            app.compare_sessions=[{"started":100,"fps":50,"settings":{"backend":"retroarch"}}]
            app.compat_note="Test"
            for language in ("de","en"):
                app.config={"language":language}
                for state in ("maintenance","compatibility","compat_note","preset_confirm","session_compare"):
                    app.state=state;app._draw_maintenance()
                for state in ("updates","update_rollback","update_notes"):
                    app.state=state;app._draw_updates()
        pygame.font.quit()
