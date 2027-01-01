import argparse
import json
import os
import platform
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import nova_graphics as lab


def fake_elf(p, machine=None):
    if machine is None:
        machine = {"x86_64": 62, "aarch64": 183, "arm64": 183, "armv7l": 40}.get(platform.machine(), 62)
    header = bytearray(64)
    header[:4] = b"\x7fELF"
    header[4] = 2 if struct.calcsize("P") == 8 else 1
    header[5] = 1
    header[6] = 1
    struct.pack_into("<HH", header, 16, 3, machine)
    p.write_bytes(header)


class Profiles(unittest.TestCase):
    def test_scales_are_distinct(self):
        for i, p in enumerate(lab.SCALE_ORDER, 1):
            o = lab.options(p, "vulkan")
            self.assertEqual(o["swanstation_GPU_ResolutionScale"], str(i))
            self.assertEqual(o["swanstation_GPU_Renderer"], "Vulkan")
            self.assertEqual(o["swanstation_GPU_PGXPEnable"], "false")
    def test_progressive_graphics(self):
        for p in lab.QUALITY_ORDER:
            o = lab.options(p, "vulkan")
            self.assertEqual(o["swanstation_GPU_ResolutionScale"], "3")
            self.assertEqual(o["swanstation_GPU_PGXPEnable"], "true")
        self.assertEqual(lab.options("smooth", "vulkan")["swanstation_GPU_MSAA"], "2")
    def test_soft_limits(self):
        with self.assertRaises(lab.LabError):
            lab.options("hd", "software")
        self.assertEqual(lab.options("reference", "software")["swanstation_GPU_Renderer"], "Software")
    def test_wide_and_overrides(self):
        o = lab.options("reference", "gl", scale=8, pgxp=True, widescreen=True)
        self.assertEqual(o["swanstation_GPU_ResolutionScale"], "8")
        self.assertEqual(o["swanstation_Display_AspectRatio"], "16:9")
        self.assertEqual(o["swanstation_GPU_ForceNTSCTimings"], "false")
    def test_no_injection(self):
        for s in ('bad"line', "a\nb", "a\rb", "a\0b", "a\\b"):
            with self.assertRaises(lab.LabError):
                lab.quote(s)


class Workspace(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.rom = self.root / "Test image.chd"
        self.rom.write_bytes(b"synthetic test; never a game")
        self.core = self.root / lab.CORE_FILE
        fake_elf(self.core)
        self.ra = self.root / "fake-ra"
        self.ra.write_text("#!/bin/sh\necho 'test renderer message: Vulkan'\nexit 0\n")
        self.ra.chmod(0o755)
        self.base = self.root / "base.cfg"
        self.base.write_text('audio_device = "plughw:0,0"\ninput_player1_a_btn = "1"\n'
                             'savefile_directory = "/DO_NOT_WRITE"\nvideo_driver = "software"\n'
                             'core_options_path = "/DO_NOT_WRITE"\n')
        self.bios = self.root / "bios"
        self.bios.mkdir()
        self.args = lab.parse_args(["--root", str(self.root / "lab"), "run", str(self.rom),
                                    "--core", str(self.core), "--retroarch", str(self.ra),
                                    "--base-config", str(self.base), "--bios-dir", str(self.bios)])
    def tearDown(self):
        self.temp.cleanup()
    def test_core_wrong_arch(self):
        fake_elf(self.core, machine=255)
        with self.assertRaises(lab.LabError):
            lab.validate_core(self.core)
    def test_core_reject_wrong_name(self):
        p = self.root / "wrong.so"
        fake_elf(p)
        with self.assertRaises(lab.LabError):
            lab.validate_core(p)
    def test_core_reject_non_elf(self):
        self.core.write_bytes(b"not elf")
        with self.assertRaises(lab.LabError):
            lab.validate_core(self.core)
    def test_cue_safeguard(self):
        p = self.root / "test.bin"
        p.touch(); p.with_suffix(".cue").touch()
        with self.assertRaises(lab.LabError):
            lab.validate_game(p)
    def test_missing_game(self):
        with self.assertRaises(lab.LabError):
            lab.validate_game(self.root / "missing.chd")
    def test_config_uses_own_core_options_and_saves(self):
        sess, command, result = lab.configure_run(self.args, self.rom, self.core, str(self.ra), "hd", "vulkan")
        cfg = (sess / "retroarch.cfg").read_text()
        opts = (sess / "core-options.cfg").read_text()
        self.assertIn('video_driver = "vulkan"', cfg)
        self.assertIn('swanstation_GPU_ResolutionScale = "3"', opts)
        self.assertIn('audio_device = "plughw:0,0"', cfg)
        self.assertIn('input_player1_a_btn = "1"', cfg)
        self.assertNotIn("DO_NOT_WRITE", cfg)
        self.assertIn('auto_overrides_enable = "false"', cfg)
        self.assertIn('game_specific_options = "false"', cfg)
        self.assertIn(str(self.args.root / "games"), cfg)
        self.assertEqual(command[-1], str(self.rom))
        self.assertIsNone(result["hardware_renderer_confirmed"])
        self.assertIsNone(result["fps_measured"])

    def _patched_fixture(self):
        folder = self.args.root / "frontends" / lab.FRONTEND_FIX_DIR
        folder.mkdir(parents=True)
        executable = folder / "retroarch"
        executable.write_text("#!/bin/sh\necho fixture\n")
        executable.chmod(0o755)
        manifest = {"upstream_commit": lab.FRONTEND_FIX_COMMIT,
                    "binary_sha256": lab.file_hash(executable),
                    "configure_features": ["KMS","EGL","VULKAN","VULKAN_DISPLAY","ALSA","UDEV"]}
        (folder / "build.json").write_text(json.dumps(manifest))
        return executable, folder / "build.json"
    def test_patched_frontend_verified(self):
        exe, _ = self._patched_fixture()
        p, metadata = lab.patched_frontend(self.args.root)
        self.assertEqual(p, str(exe))
        self.assertEqual(metadata["upstream_commit"], lab.FRONTEND_FIX_COMMIT)
    def test_frontend_rejects_modified_binary(self):
        exe, _ = self._patched_fixture()
        exe.write_text("changed")
        with self.assertRaises(lab.LabError):
            lab.patched_frontend(self.args.root)
    def test_frontend_rejects_wrong_commit(self):
        _, manifest = self._patched_fixture()
        m = json.loads(manifest.read_text())
        m["upstream_commit"] = "not-correct"
        manifest.write_text(json.dumps(m))
        with self.assertRaises(lab.LabError):
            lab.patched_frontend(self.args.root)
    def test_frontend_rejects_missing_vulkan_features(self):
        _, manifest = self._patched_fixture()
        m = json.loads(manifest.read_text())
        m["configure_features"].remove("VULKAN_DISPLAY")
        manifest.write_text(json.dumps(m))
        with self.assertRaises(lab.LabError):
            lab.patched_frontend(self.args.root)
    def test_vulkan_defaults_to_fixed_frontend(self):
        exe, _ = self._patched_fixture()
        self.args.retroarch = None
        p, meta = lab.select_frontend(self.args, "vulkan")
        self.assertEqual(p, str(exe))
        self.assertEqual(meta["selection"], "patched")
    def test_vulkan_missing_frontend_does_not_silently_run_stock(self):
        self.args.retroarch = None
        with self.assertRaises(lab.LabError):
            lab.select_frontend(self.args, "vulkan")
    def test_gl_and_fallback_stay_system(self):
        self._patched_fixture()
        self.args.retroarch = None
        with patch("nova_graphics.retroarch_path", return_value=str(self.ra)):
            _, info = lab.select_frontend(self.args, "gl")
            self.assertEqual(info["selection"], "system")
            self.args.frontend = "patched"
            _, info = lab.select_frontend(self.args, "gl", fallback=True)
            self.assertEqual(info["selection"], "system")
    def test_vulkan_diagnostics_successful_retry(self):
        l = self.root / "vulkan.log"
        l.write_text('[INFO] [Vulkan]: Using GPU: "V3D 7.1.10.2".\n'
                     '[WARN] [Vulkan] Swapchain creation failed; retrying without sampled images.\n'
                     '[INFO] [Vulkan] Got 3 swapchain images.\n'
                     '[INFO] [Core]: Geometry: 768x717, Aspect: 1.333, FPS: 59.82, Sample rate: 44100.00 Hz.\n')
        d = lab.video_diagnostics(l)
        self.assertTrue(d["hardware_renderer_confirmed"])
        self.assertTrue(d["vulkan_retry_without_sampling"])
        self.assertTrue(d["swapchain_created"])
        self.assertEqual(d["nominal_fps_from_core"], 59.82)
        self.assertEqual(d["core_geometries"], ["768x717"])
    def test_vulkan_gpu_selected_but_failed_is_not_confirmed(self):
        l = self.root / "vulkan.log"
        l.write_text('[INFO] [Vulkan]: Using GPU: "V3D 7.1.10.2".\n'
                     '[ERROR] [Vulkan]: Failed to create swapchain.\n')
        d = lab.video_diagnostics(l)
        self.assertIsNone(d["hardware_renderer_confirmed"])
        self.assertFalse(d["swapchain_created"])
        self.assertTrue(d["swapchain_errors"])
    def test_gl_hardware_and_software_distinguished(self):
        l = self.root / "gl.log"
        l.write_text("[INFO] [GL]: Vendor: Broadcom, Renderer: V3D 7.1.10.2.\n")
        self.assertTrue(lab.video_diagnostics(l)["hardware_renderer_confirmed"])
        l.write_text("[INFO] [GL]: Vendor: Mesa, Renderer: llvmpipe (LLVM 19.1.7).\n")
        self.assertFalse(lab.video_diagnostics(l)["hardware_renderer_confirmed"])
    def test_run_report_records_frontend(self):
        s, command, report = lab.configure_run(self.args, self.rom, self.core, str(self.ra),
                                                "reference", "vulkan",
                                                frontend_info={"selection":"patched", "upstream_commit":lab.FRONTEND_FIX_COMMIT})
        self.assertEqual(report["frontend"]["upstream_commit"], lab.FRONTEND_FIX_COMMIT)
    def test_shader_and_output_requests(self):
        self.args.sharpen = True
        self.args.output = "1080p"
        sess, _, result = lab.configure_run(self.args, self.rom, self.core, str(self.ra), "hd", "vulkan")
        cfg = (sess / "retroarch.cfg").read_text()
        self.assertIn('video_fullscreen_x = "1920"', cfg)
        self.assertIn('video_shader_enable = "true"', cfg)
        self.assertIn("nova-sharp.slangp", cfg)
        self.assertEqual(result["output_mode_requested"], "1080p")
    def test_report_skips_preflight(self):
        with patch("builtins.print") as printer:
            code, result = lab.run_once(self.args, self.rom, self.core, str(self.ra), "hd", "vulkan")
            lab.configure_run(self.args, self.rom, self.core, str(self.ra), "reference", "vulkan")
            self.assertEqual(lab.latest_report(self.args.root), 0)
            report = json.loads(printer.call_args[0][0])
            self.assertEqual(report["profile"], "hd")
    def test_isolated_launch_fake_process(self):
        code, result = lab.run_once(self.args, self.rom, self.core, str(self.ra), "hd", "vulkan")
        self.assertEqual(code, 0)
        self.assertEqual(result["status"], "finished")
        self.assertTrue(result["renderer_log_evidence"])
        self.assertIsNone(result["fps_measured"])
        self.assertIsNone(result["hardware_renderer_confirmed"])
        self.assertEqual(self.rom.read_bytes(), b"synthetic test; never a game")
        self.assertIn("DO_NOT_WRITE", self.base.read_text())
    def test_failed_process(self):
        self.ra.write_text("#!/bin/sh\nexit 7\n")
        code, result = lab.run_once(self.args, self.rom, self.core, str(self.ra), "reference", "vulkan")
        self.assertEqual(code, 1)
        self.assertEqual(result["exit_code"], 7)
        self.assertEqual(result["status"], "failed")
    def test_session_unique_and_saved_game_data_shared_only_inside_lab(self):
        s1, _, r1 = lab.configure_run(self.args, self.rom, self.core, str(self.ra), "hd", "vulkan")
        s2, _, r2 = lab.configure_run(self.args, self.rom, self.core, str(self.ra), "enhanced", "gl")
        self.assertNotEqual(s1, s2)
        self.assertEqual(r1["game_id"], r2["game_id"])
    def test_review(self):
        self.assertIn("hd-plus", lab.recommendation({"profile": "hd", "status": "finished", "runtime_seconds": 70}, "good"))
        self.assertNotIn("hd-plus", lab.recommendation({"profile": "hd", "status": "finished", "runtime_seconds": 5}, "good"))
        self.assertIn("reduzieren", lab.recommendation({}, "slow"))
    def test_remastered_defaults_and_overrides(self):
        args = lab.parse_args(["run", str(self.rom), "--profile", "remastered"])
        self.assertEqual(lab.resolve_output(args, "remastered"), "720p")
        self.assertEqual(args.renderer, "vulkan")
        self.assertFalse(args.sharpen)
        o = lab.options("remastered", "vulkan")
        for key, value in {"ResolutionScale":"2", "MSAA":"1", "PGXPEnable":"true",
                           "PGXPTextureCorrection":"true", "TrueColor":"true",
                           "TextureFilter":"BilinearBinAlpha"}.items():
            self.assertEqual(o["swanstation_GPU_" + key], value)
        args.output = "1080p"
        self.assertEqual(lab.resolve_output(args, "remastered"), "1080p")

    def test_remastered_config_and_shader_cli(self):
        self.args.profile = "remastered"
        self.args.sharpen = True
        self.args.audio_latency = 80
        self.args.threaded_video = True
        self.args.swapchain_images = 2
        sess, command, report = lab.configure_run(self.args, self.rom, self.core, str(self.ra),
                                                   "remastered", "vulkan")
        self.assertEqual(report["output_mode_requested"], "720p")
        self.assertIn("--set-shader=" + report["shader_requested"], command)
        cfg = (sess / "retroarch.cfg").read_text()
        self.assertIn('video_fullscreen_x = "1280"', cfg)
        self.assertIn('video_max_swapchain_images = "2"', cfg)
        self.assertIn('video_threaded = "true"', cfg)
        self.assertIn('audio_latency = "80"', cfg)

    def test_bios_copy_preserves_source_cache(self):
        original = self.bios / "scph5501.bin"
        original.write_bytes(b"x" * (512 * 1024))
        (self.bios / "swanstation").mkdir()
        old_cache = self.bios / "swanstation" / "old-cache"
        old_cache.write_text("unchanged")
        (self.bios / "other.bin").write_bytes(b"not BIOS")
        isolated, meta = lab.isolated_bios(self.args.root, self.bios)
        self.assertNotEqual(isolated, self.bios)
        self.assertEqual(meta["copied_or_reused"], ["scph5501.bin"])
        self.assertEqual(original.read_bytes(), (isolated / original.name).read_bytes())
        self.assertFalse((isolated / "swanstation").exists())
        self.assertFalse((isolated / "other.bin").exists())
        self.assertEqual(old_cache.read_text(), "unchanged")
        self.assertEqual(lab.isolated_bios(self.args.root, self.bios)[0], isolated)
        original.write_bytes(b"z" * (512 * 1024))
        with self.assertRaises(lab.LabError):
            lab.isolated_bios(self.args.root, self.bios)

    def test_current_pi_log_diagnostics(self):
        l = self.root / "current.log"
        l.write_text('[INFO] [Vulkan] Found GPU #0: "V3D 7.1.10.2".\n'
                     '[INFO] [Vulkan] Found GPU #1: "llvmpipe (LLVM 19.1.7, 128 bits)".\n'
                     '[INFO] [Vulkan] Using GPU #0: "V3D 7.1.10.2".\n'
                     '[WARN] [Vulkan] Swapchain creation failed (err = -1); retrying without sampled images.\n'
                     '[INFO] [Vulkan] Got 3 swapchain images.\n'
                     '[INFO] [Vulkan] Using resolution 1280x720.\n'
                     '[INFO] [Vulkan] Loading stock shader.\n'
                     '[INFO] [Environ] SET_MESSAGE: 2x MSAA is not supported, using 1x instead.\n'
                     '[INFO] [Core] Geometry: 512x478, Aspect: 1.3333, FPS: 59.8173, Sample rate: 44100 Hz.\n')
        d = lab.video_diagnostics(l, "/lab/nova-sharp.slangp")
        self.assertTrue(d["hardware_renderer_confirmed"])
        self.assertEqual(d["swapchain_image_count"], 3)
        self.assertEqual(d["output_resolution_reported"], "1280x720")
        self.assertEqual(d["msaa_fallback"], {"requested": 2, "actual": 1})
        self.assertEqual(d["shader_status"], "unconfirmed")
        self.assertEqual(d["nominal_fps_from_core"], 59.8173)
        self.assertEqual(len(d["gpu_log_lines"]), 1)

    def test_shader_evidence_not_inferred(self):
        log = self.root / "shader.log"
        log.write_text("[INFO] Using shader preset: /lab/nova-sharp.slangp\n")
        self.assertEqual(lab.video_diagnostics(log, "/lab/nova-sharp.slangp")["shader_status"],
                         "preset_seen_unconfirmed")
        log.write_text("[INFO] Successfully loaded shader /lab/nova-sharp.slangp\n")
        self.assertEqual(lab.video_diagnostics(log, "/lab/nova-sharp.slangp")["shader_status"], "confirmed")
        log.write_text("[ERROR] Failed to load shader preset nova-sharp.slangp\n")
        self.assertEqual(lab.video_diagnostics(log, "/lab/nova-sharp.slangp")["shader_status"], "failed")

    def test_alias_roundtrip_no_overwrite(self):
        root = str(self.args.root)
        with patch("builtins.print") as printer:
            self.assertEqual(lab.main(["--root", root, "register", "test1", str(self.rom)]), 0)
            self.assertEqual(lab.main(["--root", root, "resolve", "TEST1"]), 0)
            self.assertEqual(printer.call_args[0][0], str(self.rom))
            other = self.root / "another.chd"
            other.touch()
            self.assertEqual(lab.main(["--root", root, "register", "test1", str(other)]), 2)
        with self.assertRaises(lab.LabError):
            lab.alias_file(self.args.root, "../escape")

    def test_compare_skips_preflight(self):
        with patch("nova_graphics.performance_snapshot", return_value={}):
            _, result = lab.run_once(self.args, self.rom, self.core, str(self.ra), "remastered", "vulkan")
        lab.configure_run(self.args, self.rom, self.core, str(self.ra), "hd", "vulkan")
        rows = lab.compare_runs(self.args.root, 10)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["profile"], "remastered")
        self.assertIsNone(rows[0]["fps_reported_by_user"])

    def test_performance_summary_optional(self):
        samples = [{"temperature_c": 48, "rss_mib": 100, "cpu_seconds": 1, "elapsed_unix": 1,
                    "cpu_frequency_khz": {"policy0": 2000000}, "gpu_busy_percent_by_source": {"test": 30}},
                   {"temperature_c": 50, "rss_mib": 110, "cpu_seconds": 3, "elapsed_unix": 3,
                    "cpu_frequency_khz": {"policy0": 2400000}, "gpu_busy_percent_by_source": {"test": 50}}]
        r = lab.summarize_samples(samples)
        self.assertEqual(r["gpu_busy_percent_by_source"]["test"]["mean"], 40)
        self.assertEqual(r["cpu_frequency_khz_observed_range"], [2000000, 2400000])
        self.assertEqual(r["average_process_cpu_percent"], 100)
        self.assertEqual(lab.summarize_samples([])["gpu_busy_percent_by_source"], {})

    def test_sample_unavailable_remains_null(self):
        r = lab.summarize_samples([])
        self.assertIsNone(r["peak_temperature_c"])
        self.assertIsNone(r["average_process_cpu_percent"])
        self.assertEqual(r["sample_count"], 0)

if __name__ == "__main__":
    unittest.main()
