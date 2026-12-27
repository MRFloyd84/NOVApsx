# SPDX-License-Identifier: GPL-3.0-only
import sys
import unittest
from unittest.mock import patch

from novapsx.main import parse_args


class MainArgumentTests(unittest.TestCase):
    def test_performance_test_flag_is_available_for_console_diagnostics(self):
        with patch.object(sys, "argv", ["novapsx", "--performance-test"]):
            args = parse_args()

        self.assertTrue(args.performance_test)


if __name__ == "__main__":
    unittest.main()
