# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import hashlib
import json
import platform
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from novapsx import graphics
from novapsx.catalog import NovaCatalog, parse_performance_log
from novapsx.games import Game
from novapsx.launcher import (detect_emulator, launch_game, prepare_runtime_config,
                              LaunchError, build_launch_command)
from novapsx.maintenance import session_settings, save_compatibility
from novapsx.quickstates import supported
from novapsx.ui import NovaPSXApp, GAME_PROFILE_COUNT


class NovaGraphicsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.root = self.home / ".local/share/novapsx"
        self.root.mkdir(parents=True)
        self.bios = self.root / "bios"
        self.bios.mkdir()
        (self.bios / "fixture.bin").write_bytes(b"X" * (512 * 1024))
        (self.bios / "swanstation").mkdir()
        (self.bios / "swanstation/original-cache").write_text("unchanged")
        self.game = Game("Fixture", self.home / "fixture.chd", ".chd", "SSD")
        self.game.path.write_bytes(b"synthetic test")
        self.other_game = Game("Other", self.home / "other.chd", ".chd", "SSD")
        self.other_game.path.write_bytes(b"synthetic test")
        self.catalog = NovaCatalog(self.root / "catalog.json")
        self.settings = {"nova_graphics_enabled": True, "install_bundled_bios": False,
                         "data_root": str(self.root), "audio_latency_ms": 64,
                         "telemetry_enabled": False, "exit_hotkey": {"enable_button": 8, "exit_button": 9}}
        self.fixture_runtime()

    def fixture_runtime(self):
        lab = graphics.lab_root(self.home)
        core_dir = lab / "cores"
        core_dir.mkdir(parents=True)
        self.core = core_dir / "swanstation_libretro.so"
        header = bytearray(64)
        header[:4] = b"\x7fELF"
        header[4] = 2 if struct.calcsize("P") == 8 else 1
        header[5] = 1
        machine = {"x86_64": 62, "amd64": 62, "aarch64": 183, "arm64": 183,
                   "armv7l": 40, "i686": 3}.get(platform.machine().lower(), 62)
        struct.pack_into("<HH", header, 16, 3, machine)
        self.core.write_bytes(header)
        (core_dir / "upstream-commit.txt").write_text(graphics.CORE_COMMIT + "\n")
        (core_dir / "sha256.txt").write_text(graphics.digest(self.core) + "  " + str(self.core))
        frontend_dir = lab / "frontends/retroarch-vulkan-fixed"
        frontend_dir.mkdir(parents=True)
        self.frontend = frontend_dir / "retroarch"
        self.frontend.write_text("#!/bin/sh\nexit 0\n")
        self.frontend.chmod(0o755)
        self.manifest = frontend_dir / "build.json"
        self.manifest.write_text(json.dumps({"schema": 1, "upstream_commit": graphics.FRONTEND_COMMIT,
                                "configure_features": list(graphics.REQUIRED_FEATURES),
                                "binary_sha256": graphics.digest(self.frontend)}))

    def test_existing_games_no_opt_in_even_if_global_setting_present(self):
        result = self.catalog.effective_settings(self.game, self.settings)
        self.assertFalse(graphics.enabled(result))
        self.catalog.update_profile(self.game, "nova_graphics_enabled", True)
        result = self.catalog.effective_settings(self.game, {})
        self.assertTrue(graphics.enabled(result))
        self.assertFalse(graphics.enabled(self.catalog.effective_settings(self.other_game, {})))
        self.assertEqual(graphics.values(result)["nova_graphics_output"], "1080p")

    def test_safe_mode_disables_mode_without_deleting_saved_preferences(self):
        self.catalog.update_profile(self.game, "nova_graphics_enabled", True)
        self.catalog.update_profile(self.game, "nova_graphics_output", "720p")
        self.catalog.toggle(self.game, "safe_mode")
        self.assertFalse(graphics.enabled(self.catalog.effective_settings(self.game, {})))
        self.catalog.toggle(self.game, "safe_mode")
        self.assertTrue(graphics.enabled(self.catalog.effective_settings(self.game, {})))
        self.assertEqual(self.catalog.record(self.game)["profile"]["nova_graphics_output"], "720p")

    def test_legacy_preset_turns_graphics_off(self):
        self.catalog.update_profile(self.game, "nova_graphics_enabled", True)
        save_compatibility(self.catalog, self.game, preset="ORIGINALGETREU")
        self.assertFalse(graphics.enabled(self.catalog.effective_settings(self.game, {})))

    def test_verified_build_uses_exact_existing_core_frontend(self):
        spec = detect_emulator(self.settings, home=self.home)
        self.assertEqual(spec.frontend, str(self.frontend))
        self.assertEqual(spec.core_path, self.core)
        self.assertFalse(supported(spec, {"quick_save_enabled": True}))
        self.core.write_bytes(b"corrupt")
        with self.assertRaises(LaunchError):
            detect_emulator(self.settings, home=self.home)

    def test_missing_or_unverified_frontend_never_silent_fallback(self):
        self.manifest.unlink()
        with self.assertRaises(LaunchError):
            detect_emulator(self.settings, home=self.home, which=lambda _: "/stock/retroarch")

    def test_normal_path_does_not_need_lab_build(self):
        self.manifest.unlink()
        spec = detect_emulator({"command": ["custom", "{game}"]}, home=self.home)
        self.assertEqual(spec.name, "custom")
        self.assertEqual(graphics.launch_settings({"internal_resolution": "native"}), {"internal_resolution": "native"})

    def test_defaults_match_tested_lab_and_single_fields_override(self):
        result = graphics.launch_settings(self.settings)
        self.assertEqual((result["output_width"], result["output_height"]), (1920,1080))
        opts = graphics.core_options(result)
        self.assertEqual(opts["swanstation_GPU_ResolutionScale"], "2")
        self.assertEqual(opts["swanstation_GPU_PGXPEnable"], "true")
        self.assertEqual(opts["swanstation_GPU_TextureFilter"], "BilinearBinAlpha")
        self.assertEqual(opts["swanstation_GPU_MSAA"], "1")
        self.assertFalse(result["quick_save_enabled"])
        result = graphics.launch_settings(dict(self.settings, nova_graphics_output="720p",
                    nova_graphics_scale="1x", nova_graphics_pgxp=False,
                    nova_graphics_filter="Nearest", nova_graphics_sharpen=False,
                    nova_graphics_true_color=False))
        self.assertEqual((result["output_width"], result["output_height"]), (1280,720))
        opts = graphics.core_options(result)
        self.assertEqual(opts["swanstation_GPU_PGXPEnable"], "false")
        self.assertEqual(opts["swanstation_GPU_PGXPTextureCorrection"], "false")
        self.assertEqual(opts["swanstation_GPU_TrueColor"], "false")
        self.assertEqual(opts["swanstation_GPU_ResolutionScale"], "1")
        self.assertEqual(opts["swanstation_GPU_TextureFilter"], "Nearest")
        self.assertEqual(result["shader"], "none")

    def test_config_uses_separate_saves_cache_and_normal_profile_is_unchanged(self):
        base = dict(self.settings, nova_graphics_enabled=False)
        normal = prepare_runtime_config(base, home=self.home)
        normal_bytes = normal.read_bytes()
        original_opts = (normal.parent / "core-options-generated.cfg").read_bytes()
        runtime = dict(self.settings, _nova_graphics_game_id=graphics.save_identity(self.game.path))
        cfg = prepare_runtime_config(runtime, home=self.home)
        self.assertNotEqual(cfg, normal)
        self.assertEqual(normal.read_bytes(), normal_bytes)
        self.assertEqual((normal.parent / "core-options-generated.cfg").read_bytes(), original_opts)
        data = dict((line.split("=", 1)[0].strip(), line.split("=", 1)[1].strip().strip('"'))
                    for line in cfg.read_text().splitlines() if "=" in line)
        self.assertEqual(data["video_driver"], "vulkan")
        self.assertEqual(data["video_windowed_fullscreen"], "false")
        self.assertEqual(data["video_fullscreen_x"], "1920")
        self.assertEqual(data["video_fullscreen_y"], "1080")
        self.assertEqual(data["audio_latency"], "64")
        self.assertEqual(data["input_enable_hotkey_btn"], "8")
        self.assertEqual(data["input_exit_emulator_btn"], "9")
        self.assertIn("NOVA-Graphics", data["savefile_directory"])
        self.assertTrue(Path(data["savefile_directory"]).is_dir())
        self.assertIn("bios-sources", data["system_directory"])
        self.assertEqual((Path(data["system_directory"]) / "fixture.bin").read_bytes(), (self.bios / "fixture.bin").read_bytes())
        self.assertFalse((Path(data["system_directory"]) / "swanstation").exists())
        self.assertEqual((self.bios / "swanstation/original-cache").read_text(), "unchanged")
        self.assertEqual(data["video_shader_enable"], "true")
        self.assertTrue(Path(data["video_shader"]).is_file())
        spec = detect_emulator(self.settings, home=self.home)
        cmd = build_launch_command(spec, self.game.path, cfg, shader_path=Path(data["video_shader"]))
        self.assertIn("--set-shader=" + data["video_shader"], cmd)
        self.assertEqual(cmd[-1], str(self.game.path))
        off = prepare_runtime_config(dict(runtime, nova_graphics_sharpen=False), home=self.home)
        self.assertIn('video_shader_enable = "false"', off.read_text())
        self.assertNotIn('video_shader = ', off.read_text())

    def test_real_native_launcher_runs_mock_process_with_isolated_graphics_config(self):
        from novapsx import graphics_cards
        from test_memorycards import blank_card, add_save
        source = self.root / "saves" / "PCSX-ReARMed" / (self.game.path.stem + ".srm")
        source.parent.mkdir(parents=True)
        payload = bytes(add_save(blank_card()))
        source.write_bytes(payload)
        target = graphics_cards.target_path(self.root, self.game.path)
        self.settings["_nova_graphics_import_unique"] = True
        telemetry = {}
        spec = detect_emulator(self.settings, home=self.home)
        process = Mock(pid=1234)
        process.wait.return_value = 0
        with patch("novapsx.launcher.Path.home", return_value=self.home), \
             patch("novapsx.launcher.validate_ps1_media"), \
             patch("novapsx.launcher.prepare_bios_check", return_value=""), \
             patch("novapsx.launcher.protect_memory_card_files", return_value=()), \
             patch("novapsx.launcher._terminate_process_group", return_value=True), \
             patch("novapsx.launcher.subprocess.Popen", return_value=process) as spawn:
            self.assertEqual(launch_game(spec, self.settings, self.game.path, telemetry=telemetry), 0)
        self.assertEqual(target.read_bytes(), payload)
        self.assertEqual(source.read_bytes(), payload)
        self.assertEqual(telemetry["nova_graphics_card_import"]["status"], "imported")
        cmd = spawn.call_args.args[0]
        self.assertEqual(cmd[0], str(self.frontend))
        self.assertIn(str(self.core), cmd)
        self.assertTrue(any(x.startswith("--set-shader=") for x in cmd))
        self.assertTrue(any("nova-graphics-retroarch.cfg" in x for x in cmd))

    def test_profile_menu_stores_only_selected_game_and_default_true_can_toggle_off(self):
        app = NovaPSXApp.__new__(NovaPSXApp)
        app.room_game = self.game
        app.catalog = self.catalog
        app.config = {"emulator": {}}
        fields = app._profile_values()
        self.assertEqual(len(fields) + 2, GAME_PROFILE_COUNT)
        app.profile_selection = 0
        app._adjust_game_profile(1)
        self.assertTrue(graphics.enabled(self.catalog.record(self.game)["profile"]))
        app.profile_selection = [k for k,_ in fields].index("nova_graphics_sharpen")
        app._adjust_game_profile(1)
        self.assertFalse(self.catalog.record(self.game)["profile"]["nova_graphics_sharpen"])
        self.assertEqual(self.catalog.record(self.other_game)["profile"], {})
        self.assertEqual(app.config, {"emulator": {}})

    def test_report_and_compatibility_not_confused_by_core_nominal_fps(self):
        log = self.root/"sample.log"
        log.write_text('[INFO] [Core] Geometry: 512x478, Aspect: 1.3333, FPS: 59.8173\n'
                       '[INFO] [Vulkan] Found GPU #1: "llvmpipe".\n'
                       '[INFO] [Vulkan] Using GPU #0: "V3D 7.1.10.2".\n'
                       '[INFO] [Vulkan] Using resolution 1920x1080.\n'
                       '[INFO] [Slang] Compiled "/path/nova-sharp.slang" with rslc.\n')
        diag = graphics.log_diagnostics(log)
        self.assertTrue(diag["nova_graphics_v3d"])
        self.assertTrue(diag["nova_graphics_shader_compiled"])
        self.assertEqual(diag["nova_graphics_output_reported"], "1920x1080")
        self.assertIsNone(parse_performance_log(log)["fps"])
        spec = detect_emulator(self.settings, home=self.home)
        self.assertNotEqual(session_settings(spec, self.settings),
                            session_settings(spec, dict(self.settings, nova_graphics_sharpen=False)))

if __name__ == "__main__":
    unittest.main()
