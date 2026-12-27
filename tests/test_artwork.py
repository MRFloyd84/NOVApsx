# SPDX-License-Identifier: GPL-3.0-only
import unittest
from pathlib import Path

from novapsx.artwork import cover_title_candidates
from novapsx.games import Game


class ArtworkTests(unittest.TestCase):
    def test_cover_candidates_add_common_regions(self):
        game = Game("Tekken 3", Path("/games/Tekken 3.chd"), ".chd", "SSD")
        self.assertEqual(
            cover_title_candidates(game),
            ("Tekken 3", "Tekken 3 (Europe)", "Tekken 3 (USA)"),
        )

    def test_existing_region_is_not_duplicated(self):
        game = Game(
            "Resident Evil 2",
            Path("/games/Resident Evil 2 (Europe).chd"),
            ".chd",
            "SSD",
        )
        self.assertEqual(
            cover_title_candidates(game),
            ("Resident Evil 2 (Europe)", "Resident Evil 2"),
        )


if __name__ == "__main__":
    unittest.main()
