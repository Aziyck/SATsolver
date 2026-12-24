"""Each place that files a finding holds it against the filing bar first.

Without a bar, one audit finding (#708) grew into 16 more issues. The rule is
prose, so this pins only that each place still names it.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class FilingBarTests(unittest.TestCase):
    def test_each_place_that_files_a_finding_names_the_bar(self):
        for path, times in (
            ("docs/plans/README.md", 2),
            ("docs/plans/CLOSING.md", 3),
            ("AGENTS.md", 1),
            (".claude/skills/do-item/SKILL.md", 3),
            (".claude/skills/to-issues/SKILL.md", 3),
            (".claude/skills/to-issues/ISSUE-FORMAT.md", 2),
            (".claude/skills/write-pr/SKILL.md", 2),
            (".agents/skills/write-pr/SKILL.md", 2),
            (".agents/skills/to-issues/SKILL.md", 1),
            (".agents/skills/do-item/references/workflow.md", 2),
        ):
            body = " ".join((ROOT / path).read_text(encoding="utf-8").split())
            self.assertGreaterEqual(body.count("filing bar"), times, path)


if __name__ == "__main__":
    unittest.main()
