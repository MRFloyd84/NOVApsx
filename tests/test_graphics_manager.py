# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import json
import platform
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from novapsx import graphics, graphics_manager as gm
from novapsx.graphics_build_sources import CORE_SCRIPT, FRONTEND_SCRIPT
from novapsx.graphics_manager_ui import GraphicsManagerMixin
from novapsx.ui import NovaPSXApp


def fixture_core(root):
    folder = root / "cores"
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "swanstation_libretro.so"
    header = bytearray(64)
    header[:4] = b"\x7fELF"
    header[4] = 2 if struct.calcsize("P") == 8 else 1
    header[5] = 1
    machine = {"x86_64": 62, "amd64": 62, "aarch64": 183, "arm64": 183,
               "armv7l": 40, "i686": 3}.get(platform.machine().lower(), 62)
    struct.pack_into("<HH", header, 16, 3, machine)
    file.write_bytes(header)
    (folder / "upstream-commit.txt").write_text(graphics.CORE_COMMIT)
    (folder / "sha256.txt").write_text(graphics.digest(file))
    return file


def fixture_frontend(root):
    folder = root / "frontends/retroarch-vulkan-fixed"
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "retroarch"
    file.write_text("#!/bin/sh\nexit 0\n")
    file.chmod(0o755)
    (folder / "build.json").write_text(json.dumps({
        "schema": 1, "upstream_commit": graphics.FRONTEND_COMMIT,
        "configure_features": list(graphics.REQUIRED_FEATURES),
        "binary_sha256": graphics.digest(file),
    }))
    return file


def available(core="missing", frontend="missing"):
    return gm.Snapshot(core, frontend, True, True, True, 20.0, (), ())


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.root = graphics.lab_root(self.home)
        self.data = self.home / "console"
        self.data.mkdir()
        self.save = self.data / "example.srm"
        self.save.write_bytes(b"untouched")
        self.cancel = threading.Event()

    def test_existing_components_are_accepted_by_shared_verifier(self):
        core = fixture_core(self.root)
        front = fixture_frontend(self.root)
        self.assertEqual(graphics.resolve_runtime(self.home), (front, core))
        self.assertEqual(gm._component(self.home, core.parent, graphics.verify_core)[0], "verified")
        core.write_bytes(b"bad")
        self.assertEqual(gm._component(self.home, core.parent, graphics.verify_core)[0], "invalid")

    def test_no_write_on_read_only_probe(self):
        gm.snapshot(self.home)
        self.assertFalse(self.root.exists())
        self.assertEqual(self.save.read_bytes(), b"untouched")

    def test_build_pinned_recipes_are_exact(self):
        base = Path(__file__).resolve().parents[1] / "graphics-lab/scripts"
        self.assertEqual(CORE_SCRIPT, (base / "build-core.sh").read_text())
        self.assertEqual(FRONTEND_SCRIPT, (base / "build-frontend.sh").read_text())
        self.assertIn(graphics.CORE_COMMIT, CORE_SCRIPT)
        self.assertIn(graphics.FRONTEND_COMMIT, FRONTEND_SCRIPT)

    def fake_run(self, script, env, log, cancel):
        self.assertEqual(env["NOVA_BUILD_JOBS"], "2")
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        target = Path(env["NOVA_GRAPHICS_ROOT"])
        if script.name == "build-core.sh":
            fixture_core(target)
        else:
            fixture_frontend(target)

    def test_fresh_build_publishes_both_and_preserves_saves(self):
        with patch("novapsx.graphics_manager.os.geteuid", return_value=1000), \
             patch.object(gm, "snapshot", side_effect=[available(), available(), available("verified", "verified")]), \
             patch.object(gm, "_run", side_effect=self.fake_run) as runner:
            result = gm.build(self.home, self.data, self.cancel)
        self.assertTrue(result.ready)
        self.assertEqual(runner.call_count, 2)
        graphics.resolve_runtime(self.home)
        self.assertEqual(self.save.read_bytes(), b"untouched")
        self.assertFalse(list(self.root.glob(".manager-stage-*")))
        self.assertTrue(list((self.root / "manager-logs").glob("*.log")))

    def test_existing_verified_core_is_not_rebuilt(self):
        core = fixture_core(self.root)
        before = core.read_bytes()
        with patch("novapsx.graphics_manager.os.geteuid", return_value=1000), \
             patch.object(gm, "snapshot", side_effect=[available("verified"), available("verified"), available("verified","verified")]), \
             patch.object(gm, "_run", side_effect=self.fake_run) as runner:
            gm.build(self.home, self.data, self.cancel)
        self.assertEqual(runner.call_count, 1)
        self.assertEqual(runner.call_args.args[0].name, "build-frontend.sh")
        self.assertEqual(core.read_bytes(), before)

    def test_already_verified_does_not_create_directories_or_run(self):
        with patch("novapsx.graphics_manager.os.geteuid", return_value=1000), \
             patch.object(gm, "snapshot", return_value=available("verified","verified")), \
             patch.object(gm, "_run") as runner:
            self.assertTrue(gm.build(self.home, self.data, self.cancel).ready)
        runner.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_failed_second_build_publishes_neither(self):
        def fail(script, env, log, cancel):
            if script.name == "build-frontend.sh":
                raise gm.ManagerError("failure")
            self.fake_run(script, env, log, cancel)
        with patch("novapsx.graphics_manager.os.geteuid", return_value=1000), \
             patch.object(gm, "snapshot", return_value=available()), \
             patch.object(gm, "_run", side_effect=fail):
            with self.assertRaises(gm.ManagerError):
                gm.build(self.home, self.data, self.cancel)
        self.assertFalse((self.root / "cores").exists())
        self.assertFalse((self.root / "frontends").exists())
        self.assertEqual(self.save.read_bytes(), b"untouched")

    def test_cancel_before_publication_does_not_publish(self):
        def cancel(script, env, log, event):
            self.fake_run(script, env, log, event)
            event.set()
        with patch("novapsx.graphics_manager.os.geteuid", return_value=1000), \
             patch.object(gm, "snapshot", return_value=available()), \
             patch.object(gm, "_run", side_effect=cancel):
            with self.assertRaises(gm.ManagerError):
                gm.build(self.home, self.data, self.cancel)
        self.assertFalse((self.root / "cores").exists())

    def test_invalid_component_requires_manual_review(self):
        with patch("novapsx.graphics_manager.os.geteuid", return_value=1000), \
             patch.object(gm, "snapshot", return_value=available("invalid")), \
             patch.object(gm, "_run") as runner:
            with self.assertRaises(gm.ManagerError):
                gm.build(self.home, self.data, self.cancel)
        runner.assert_not_called()

    def test_root_build_refused(self):
        with patch("novapsx.graphics_manager.os.geteuid", return_value=0):
            with self.assertRaises(gm.ManagerError):
                gm.build(self.home, self.data, self.cancel)

    def test_symlink_component_does_not_count_as_missing(self):
        self.root.mkdir(parents=True)
        (self.root / "cores").symlink_to(self.home / "missing", target_is_directory=True)
        self.assertEqual(gm._component(self.home, self.root / "cores", graphics.verify_core)[0], "invalid")

    def test_filter_history_only_completed_graphics_sessions(self):
        entries = [
            {"status": "finished", "title": "ordinary", "performance": {"launch_settings": {}}},
            {"status": "running", "title": "running", "performance": {"launch_settings": {"nova_graphics_enabled": True}}},
            {"status": "finished", "title": "Graphics", "performance": {"launch_settings": {"nova_graphics_enabled": True}}},
        ]
        self.assertEqual([x["title"] for x in gm.recent_graphics_sessions(entries)], ["Graphics"])

    def test_build_is_blocked_by_active_emulator_lock(self):
        from novapsx.launcher import _launch_lock, LaunchError
        with _launch_lock(self.data), patch("novapsx.graphics_manager.os.geteuid", return_value=1000), \
             patch.object(gm, "snapshot", return_value=available()), patch.object(gm, "_run") as runner:
            with self.assertRaises(LaunchError):
                gm.build(self.home, self.data, self.cancel)
        runner.assert_not_called()


class ManagerUITests(unittest.TestCase):
    def test_explicit_confirmation_and_cancel(self):
        app = NovaPSXApp.__new__(NovaPSXApp)
        app._init_graphics_manager()
        app.state = "graphics_manager"
        app.graphics_manager_selection = 1
        app.graphics_manager_snapshot = available()
        with patch("novapsx.graphics_manager.os.geteuid", return_value=1000), \
             patch.object(app, "_graphics_manager_task") as task:
            app._graphics_manager_confirm()
            self.assertEqual(app.state, "graphics_manager_confirm")
            task.assert_not_called()
            self.assertEqual(app.graphics_manager_selection, 0)
            app._graphics_manager_confirm()
            task.assert_not_called()
            app.graphics_manager_selection = 1
            app._graphics_manager_confirm()
            app._graphics_manager_move(1, 0)
            app._graphics_manager_confirm()
            task.assert_called_once_with(True)
        app.graphics_manager_busy = "build"
        app._graphics_manager_back()
        self.assertTrue(app.graphics_manager_cancel.is_set())
        self.assertEqual(app.state, "graphics_manager")

    def test_manager_screen_renders_en_and_de(self):
        try:
            import pygame
        except ImportError:
            self.skipTest("pygame unavailable")
        pygame.font.init()
        app = NovaPSXApp.__new__(NovaPSXApp)
        app._init_graphics_manager()
        app.pg = pygame
        app.screen = pygame.Surface((960, 720))
        app._panel_cache = {}
        for attr, size in (("font_title", 44), ("font_large", 30), ("font", 23), ("font_small", 17)):
            setattr(app, attr, pygame.font.SysFont("DejaVu Sans", size))
        app.catalog = SimpleNamespace(data={"sessions": []})
        app.graphics_manager_snapshot = available("verified", "verified")
        for lang in ("de", "en"):
            app.config = {"language": lang}
            for state in ("graphics_manager", "graphics_manager_confirm", "graphics_manager_sessions"):
                app.state = state
                app._draw_graphics_manager()
