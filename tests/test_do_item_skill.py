"""Rules of the do-item skill that the owner asked for in the retro of 2026-12-18."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def words(path: str) -> str:
    # Compare words, so a new line wrap does not fail the test.
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


class DoItemSkillTests(unittest.TestCase):
    def test_an_old_id_is_found_in_any_case(self):
        # #560: `/do-item opt-7` did not find "OPT-7. ..." (startswith is case-sensitive).
        body = words(".claude/skills/do-item/SKILL.md")
        self.assertIn("select(.title | ascii_upcase | startswith(env.T | ascii_upcase))", body)
        self.assertNotIn("select(.title | startswith(env.T))", body)


if __name__ == "__main__":
    unittest.main()
