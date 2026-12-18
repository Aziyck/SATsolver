"""Rules of the write-pr skill that the owner asked for in the retro of 2026-12-18.

Both copies (Claude in .claude/skills/, Codex in .agents/skills/) state them.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

WRITE_PR = (
    ".claude/skills/write-pr/SKILL.md",
    ".agents/skills/write-pr/SKILL.md",
)


def words(path: str) -> str:
    # The wrap differs between the copies, so compare the words.
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


class WritePrSkillTests(unittest.TestCase):
    def test_a_cost_has_a_size_and_a_code_name_has_plain_words(self):
        # #558: "Stop is slower" gave the owner no size to judge.
        for path in WRITE_PR:
            body = words(path)
            for needle in (
                "the cost is a number with its unit (measured, or an estimate marked as one)",
                "or what the owner would see on a page or in a job's status",
                "A code name in a choice comes with a few plain words, or is left out.",
            ):
                self.assertIn(needle, body, f"{path} lacks {needle!r}")
            # The rule holds for the report's choices and for `## Rulings`.
            self.assertIn("**Cost of a choice.**", body[body.index("## 4. Hand over"):], path)
            self.assertIn("**Cost of a choice**", body[body.index("`## Rulings`"):body.index("`## Merge danger`")], path)


if __name__ == "__main__":
    unittest.main()
