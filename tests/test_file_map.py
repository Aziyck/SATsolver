"""The file map in docs/guide/architecture.md lists the Python modules that exist.

Three modules were missing from it before anything checked it.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class FileMapTests(unittest.TestCase):
    def test_the_map_lists_every_module(self):
        guide = (ROOT / "docs/guide/architecture.md").read_text(encoding="utf-8")
        section = guide.split("## File map")[1].split("\n## ")[0]
        listed = set(re.findall(r"\b\w+\.py\b", section))
        modules = {path.name for package in ("solvers", "sat_core", "sat_web") for path in (ROOT / package).glob("*.py")} - {"__init__.py"}
        # problems/ has one line for all its modules, so a problem module may be missing here, but not a listed one there.
        problems = {path.name for path in (ROOT / "problems").glob("*.py")}
        self.assertEqual(modules - listed, set(), "missing from the file map")
        self.assertEqual(listed - modules - problems, set(), "in the file map, but not in the source")


if __name__ == "__main__":
    unittest.main()
