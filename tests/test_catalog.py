# SPDX-License-Identifier: GPL-3.0-only
import tempfile
import unittest
from pathlib import Path

from novapsx.catalog import NovaCatalog, parse_performance_log
from novapsx.games import Game


class CatalogTests(unittest.TestCase):
    def game(self, root: str) -> Game:
        return Game("Tekken 2", Path(root) / "Tekken 2 (Europe).chd", ".chd", "PS1")

    def test_performance_log_ignores_old_prefix(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "game.log"
            path.write_bytes(b"fps: 999\n" + b"x" * 2_000_000 + b"\nframe time: 20 ms\n")
            result = parse_performance_log(path)
        self.assertIsNone(result["fps"])
        self.assertEqual(result["frame_ms"], 20.0)

    def test_sessions_survive_reload_and_unlock_achievement(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "catalog.json"
            game = self.game(raw)
            catalog = NovaCatalog(path)
            catalog.sync([game])
            session = {"game_key": "x", "title": game.title, "started": 100}
            with unittest.mock.patch("novapsx.catalog.time.time", return_value=3700):
                catalog.finish_session(game, session, 0, {"fps": 60.0})
            loaded = NovaCatalog(path)

        self.assertEqual(loaded.summary().launches, 1)
        self.assertEqual(loaded.summary().seconds, 3600)
        self.assertEqual(loaded.data["sessions"][0]["performance"]["fps"], 60.0)

    def test_start_is_saved_immediately_and_appears_in_recent(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "catalog.json"
            game = self.game(raw)
            catalog = NovaCatalog(path)
            with unittest.mock.patch("novapsx.catalog.time.time", return_value=1200):
                session = catalog.start_session(game)
            loaded = NovaCatalog(path)

        self.assertEqual(loaded.summary().launches, 1)
        self.assertEqual(loaded.record(game)["last_played"], 1200)
        self.assertEqual(loaded.recent([game]), [game])
        self.assertEqual(loaded.data["sessions"][0]["status"], "interrupted")
        self.assertTrue(session["recorded_at_start"])

    def test_finish_completes_pending_session_without_double_counting(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "catalog.json"
            game = self.game(raw)
            catalog = NovaCatalog(path)
            with unittest.mock.patch("novapsx.catalog.time.time", return_value=100):
                session = catalog.start_session(game)
            with unittest.mock.patch("novapsx.catalog.time.time", return_value=3700):
                catalog.finish_session(game, session, 0, {"fps": 59.9})
            loaded = NovaCatalog(path)

        self.assertEqual(loaded.summary().launches, 1)
        self.assertEqual(loaded.summary().seconds, 3600)
        self.assertEqual(len(loaded.data["sessions"]), 1)
        self.assertEqual(loaded.data["sessions"][0]["status"], "finished")
        self.assertEqual(loaded.data["sessions"][0]["performance"]["fps"], 59.9)

    def test_return_to_menu_can_be_recorded_after_session_finish(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "catalog.json"
            game = self.game(raw)
            catalog = NovaCatalog(path)
            session = catalog.start_session(game)
            catalog.finish_session(game, session, 0, {"fps": 50.0})
            catalog.update_session_performance(game, session, {"returned_to_menu": True})
            loaded = NovaCatalog(path)

        self.assertTrue(loaded.record(game)["performance"]["returned_to_menu"])
        self.assertTrue(loaded.data["sessions"][0]["performance"]["returned_to_menu"])

    def test_restart_closes_stale_running_session_without_inventing_playtime(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "catalog.json"
            game = self.game(raw)
            catalog = NovaCatalog(path)
            with unittest.mock.patch("novapsx.catalog.time.time", return_value=100):
                catalog.start_session(game)
            with unittest.mock.patch("novapsx.catalog.time.time", return_value=500):
                loaded = NovaCatalog(path)

        session = loaded.data["sessions"][0]
        self.assertEqual(session["status"], "interrupted")
        self.assertEqual(session["exit_code"], 125)
        self.assertEqual(session["seconds"], 0)
        self.assertTrue(session["recovered_after_restart"])
        self.assertEqual(loaded.record(game)["crash_streak"], 0)

    def test_three_failed_launches_enable_safe_mode(self):
        with tempfile.TemporaryDirectory() as raw:
            catalog = NovaCatalog(Path(raw) / "catalog.json")
            game = self.game(raw)
            for code in (1, 2, 1):
                session = catalog.start_session(game)
                catalog.finish_session(game, session, code)
            settings = catalog.effective_settings(game, {"low_latency": True, "frameskip": 3})

        self.assertTrue(catalog.record(game)["safe_mode"])
        self.assertFalse(settings["low_latency"])
        self.assertEqual(settings["frameskip"], 0)

    def test_legacy_per_game_analog_profile_migrates_to_dualshock(self):
        with tempfile.TemporaryDirectory() as raw:
            catalog = NovaCatalog(Path(raw) / "catalog.json")
            game = self.game(raw)
            catalog.update_profile(game, "controller_type", "analog")
            settings = catalog.effective_settings(
                game,
                {"controller_type_p1": "digital", "video_vsync": True},
            )

        self.assertEqual(settings["controller_type_p1"], "dualshock")
        self.assertTrue(settings["video_vsync"])

    def test_performance_parser_leaves_unreported_values_empty(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "retroarch.log"
            path.write_text("Average FPS: 59.94\nDropped frames = 3\n", encoding="utf-8")
            result = parse_performance_log(path)
        self.assertEqual(result["fps"], 59.94)
        self.assertEqual(result["dropped_frames"], 3)
        self.assertIsNone(result["frame_ms"])
        self.assertEqual(result["audio_error_count"], 0)

    def test_performance_parser_counts_only_reported_audio_failures(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "retroarch.log"
            path.write_text(
                "Audio buffer underrun\nALSA audio xrun\nFailed to write audio\n",
                encoding="utf-8",
            )
            result = parse_performance_log(path)

        self.assertEqual(result["audio_error_count"], 3)


if __name__ == "__main__":
    unittest.main()
