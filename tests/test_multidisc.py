# SPDX-License-Identifier: GPL-3.0-only
import tempfile
import unittest
from pathlib import Path

from novapsx.games import Game
from novapsx.multidisc import disc_number, ensure_runtime_playlist, related_discs


class MultiDiscTests(unittest.TestCase):
    def test_related_discs_are_sorted_numerically(self):
        root = Path("/games/MGS")
        disc2 = Game("Metal Gear Solid Disc 2", root / "Metal Gear Solid (Disc 2).cue", ".cue", "SSD")
        disc1 = Game("Metal Gear Solid Disc 1", root / "Metal Gear Solid (Disc 1).cue", ".cue", "SSD")
        result = related_discs(disc2, [disc2, disc1])
        self.assertEqual([disc_number(game) for game in result], [1, 2])

    def test_runtime_playlist_contains_all_discs_in_numeric_order(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            games = []
            for number in (2, 1):
                path = root / f"Metal Gear Solid (Disc {number}).chd"
                path.touch()
                games.append(Game(path.stem, path, ".chd", "SSD"))
            playlist = ensure_runtime_playlist(games[0], games, root / "generated")
            self.assertEqual(
                playlist.read_text(encoding="utf-8").splitlines(),
                [str(games[1].path.resolve()), str(games[0].path.resolve())],
            )


if __name__ == "__main__":
    unittest.main()
