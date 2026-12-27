# SPDX-License-Identifier: GPL-3.0-only
import unittest

from novapsx.smart import parse_smartctl


class SmartTests(unittest.TestCase):
    def test_nvme_health_values_are_parsed(self):
        report = parse_smartctl(
            {
                "device": {"name": "/dev/nvme0n1"},
                "model_name": "Nova SSD",
                "smart_status": {"passed": True},
                "temperature": {"current": 42},
                "power_on_time": {"hours": 1234},
                "nvme_smart_health_information_log": {"percentage_used": 7, "media_errors": 0},
            }
        )
        self.assertTrue(report.passed)
        self.assertEqual(report.temperature_c, 42)
        self.assertEqual(report.percentage_used, 7)
        self.assertIn("OK", report.summary)

    def test_ata_sector_warning_is_exposed(self):
        report = parse_smartctl(
            {
                "smart_status": {"passed": True},
                "ata_smart_attributes": {
                    "table": [{"name": "Current_Pending_Sector", "raw": {"value": 2}}]
                },
            },
            "/dev/sda",
        )
        self.assertEqual(report.pending, 2)
        self.assertIn("MEDIENFEHLER", report.summary)


if __name__ == "__main__":
    unittest.main()
