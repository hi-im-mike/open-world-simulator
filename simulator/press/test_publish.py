from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from publish import build


class PressTest(unittest.TestCase):
    def test_static_index_and_strict_inputs(self):
        site = {"id": 7, "author": "Sam <Smith>", "page": {
            "title": "Ferry times", "intro": "All aboard", "heading": "A voyage",
            "body": "Winding rivers", "signoff": "Bon voyage!", "theme": "forest"}}
        with TemporaryDirectory() as directory:
            output = Path(directory) / "site"
            for invalid in ({**site, "id": "../file"}, {**site, "draft": True},
                            {**site, "page": {**site["page"], "body": "<script>"}}):
                with self.assertRaises(ValueError):
                    build([invalid], output)
            build([site], output)
            self.assertIn('href="7.html"', (output / "index.html").read_text())
            self.assertIn("Sam &lt;Smith&gt;", (output / "7.html").read_text())
