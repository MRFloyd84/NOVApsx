# SPDX-License-Identifier: GPL-3.0-only
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from novapsx.games import Game
from novapsx.manuals import find_manual, open_manual


class ManualTests(unittest.TestCase):
    def test_manual_is_found_in_manuals_folder(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            game_path = root / "Tekken 3 (Europe).chd"
            game_path.touch()
            manual = root / "manuals" / "Tekken 3 (Europe).pdf"
            manual.parent.mkdir()
            manual.touch()
            game = Game("Tekken 3", game_path, ".chd", "SSD")
            self.assertEqual(find_manual(game), manual)

    def test_pdf_page_count_comes_from_pdfinfo(self):
        with tempfile.TemporaryDirectory() as raw:
            manual = Path(raw) / "manual.pdf"
            manual.touch()
            completed = Mock(stdout="Title: Test\nPages:          18\n")
            with patch("novapsx.manuals.subprocess.run", return_value=completed):
                document = open_manual(manual)
            self.assertEqual(document.pages, 18)


if __name__ == "__main__":
    unittest.main()
