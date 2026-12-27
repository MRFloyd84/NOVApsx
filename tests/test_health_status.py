# SPDX-License-Identifier: GPL-3.0-only
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from novapsx.health import _throttled, read_system_health


class HealthStatusTests(unittest.TestCase):
    @patch('novapsx.health.subprocess.run')
    def test_historical_undervoltage_is_not_current_throttling(self, run):
        run.return_value = SimpleNamespace(stdout='throttled=0x50000\n')
        self.assertFalse(_throttled())
        health = read_system_health()
        self.assertEqual(health.throttled_raw, 0x50000)
        self.assertNotIn('PI DROSSELT / UNTERSPANNUNG', health.warnings)

    @patch('novapsx.health.subprocess.run')
    def test_current_undervoltage_still_warns(self, run):
        run.return_value = SimpleNamespace(stdout='throttled=0x50005\n')
        health = read_system_health()
        self.assertTrue(health.throttled)
        self.assertIn('PI DROSSELT / UNTERSPANNUNG', health.warnings)

    @patch('novapsx.health.subprocess.run', side_effect=FileNotFoundError)
    def test_no_pi_command_means_unknown(self, run):
        self.assertIsNone(_throttled())
