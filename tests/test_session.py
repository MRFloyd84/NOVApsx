# SPDX-License-Identifier: GPL-3.0-only
import threading
import time
import unittest

from novapsx.session import GameplayWorkGate


class GameplayWorkGateTests(unittest.TestCase):
    def test_pause_waits_for_registered_menu_work_and_blocks_new_work(self):
        gate = GameplayWorkGate()
        release = threading.Event()
        self.assertTrue(gate.begin("cover"))

        def finish_cover():
            release.wait(1)
            gate.finish("cover")

        thread = threading.Thread(target=finish_cover)
        thread.start()
        timer = threading.Timer(0.02, release.set)
        timer.start()
        result = gate.pause(1)
        thread.join()
        timer.cancel()

        self.assertTrue(result.ready)
        self.assertFalse(gate.begin("library"))
        gate.resume()
        self.assertTrue(gate.begin("library"))
        gate.finish("library")

    def test_pause_reports_a_worker_that_does_not_finish_in_time(self):
        gate = GameplayWorkGate()
        self.assertTrue(gate.begin("smart"))

        started = time.monotonic()
        result = gate.pause(0.01)

        self.assertFalse(result.ready)
        self.assertEqual(result.remaining_tasks, ("smart",))
        self.assertGreaterEqual(time.monotonic() - started, 0.005)
        gate.finish("smart")
        gate.resume()


if __name__ == "__main__":
    unittest.main()
