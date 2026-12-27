# SPDX-License-Identifier: GPL-3.0-only
from pathlib import Path
from types import SimpleNamespace
import unittest
from novapsx.games import Game
from novapsx.catalog import game_key
from novapsx.maintenance import compatibility_assessment, compatibility_display
from novapsx.maintenance_ui import MaintenanceMixin


class AutoCompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.game = Game("Fixture", Path("/test/fixture.chd"), ".chd", "PS1")
        self.catalog = SimpleNamespace(data={"sessions": []})
        self.entries = self.catalog.data["sessions"]

    def add(self, seconds=480, code=0, status="finished", **perf):
        self.entries.append({"game_key": game_key(self.game), "status": status,
                             "seconds": seconds, "exit_code": code, "performance": perf})

    def rating(self):
        return compatibility_assessment(self.catalog, self.game)

    def test_no_sessions_and_interruption(self):
        self.add(seconds=900, code=125, status="interrupted")
        self.add(status="running")
        self.assertEqual(self.rating()["status"], "UNGETESTET")

    def test_legacy_and_pal_success(self):
        self.add(480, fps=50)
        self.assertEqual(self.rating()["status"], "IN ERPROBUNG")
        self.add(480, fps=50)
        self.assertEqual(self.rating()["status"], "FUNKTIONIERT")
        self.assertEqual(self.rating()["seconds"], 960)

    def test_stable_requires_time_and_count(self):
        for _ in range(5):
            self.add(600)
        self.assertEqual(self.rating()["status"], "FUNKTIONIERT")
        self.add(600)
        self.assertEqual(self.rating()["status"], "STABIL")

    def test_short_launches_not_qualified_and_runtime_preferred(self):
        self.add(1200, runtime_seconds=5)
        self.add(1200, runtime_seconds=15)
        self.assertEqual(self.rating()["successes"], 0)

    def test_one_failure_then_repeat_then_recovery(self):
        self.add(480, code=0)
        self.add(code=127)
        self.assertEqual(self.rating()["status"], "AUFFÄLLIG")
        self.add(code=-11)
        self.assertEqual(self.rating()["status"], "PROBLEMATISCH")
        for _ in range(3):
            self.add(480)
        self.assertEqual(self.rating()["status"], "FUNKTIONIERT")

    def test_menu_failure_not_success(self):
        self.add(2000, returned_to_menu=False)
        self.assertEqual(self.rating()["status"], "AUFFÄLLIG")
        self.assertEqual(self.rating()["successes"], 0)

    def test_missing_and_low_fps_not_warning(self):
        self.add(480, fps=25, audio_error_count=None)
        self.add(480, fps=50)
        self.assertEqual(self.rating()["status"], "FUNKTIONIERT")

    def test_repeated_recorded_warnings(self):
        self.add(audio_error_count=2)
        self.add(peak_temperature_c=81)
        self.assertEqual(self.rating()["status"], "AUFFÄLLIG")
        self.assertEqual(self.rating()["recent_warnings"], 2)

    def test_known_profile_change_keeps_evidence_separate(self):
        for _ in range(5):
            self.add(900, launch_settings={"backend":"retroarch","core":"old"})
        self.add(100, launch_settings={"backend":"retroarch","core":"new"})
        self.assertEqual(self.rating()["successes"], 1)
        self.assertEqual(self.rating()["status"], "IN ERPROBUNG")

    def test_filter_other_games(self):
        self.add(700)
        self.add(700)
        self.entries[-1]["game_key"]="other"
        self.assertEqual(self.rating()["successes"],1)

    def test_manual_warning_preserved_and_auto_warning_not_hidden(self):
        auto={"status":"STABIL"}
        manual={"compatibility":{"status":"FUNKTIONIERT","issue":"BILD"}}
        self.assertEqual(compatibility_display(manual,auto),("AUFFÄLLIG","MANUELL"))
        self.assertEqual(compatibility_display({"compatibility":{"status":"FUNKTIONIERT"}},{"status":"PROBLEMATISCH"}),("PROBLEMATISCH","AUTO"))
        self.assertEqual(compatibility_display({"compatibility":{"status":"NICHT SPIELBAR"}},auto),("NICHT SPIELBAR","MANUELL"))
        self.assertEqual(compatibility_display({},auto),("STABIL","AUTO"))

    def test_render_cache_refreshes_after_session_added(self):
        app=MaintenanceMixin(); app.catalog=self.catalog
        self.assertEqual(app._compat_rating(self.game)["status"],"UNGETESTET")
        self.add(900);self.add(900)
        self.assertEqual(app._compat_rating(self.game)["status"],"FUNKTIONIERT")
