"""The Claude and Codex copies of the item skills give the same screenshot steps (#337).

The Codex copies in .agents/skills/ may lag behind in other ways; this pins
only the steps that have a script (scripts/screenshots.py): `pair` in
write-pr, `shoot main` with its options in do-item.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

WRITE_PR = (
    ".claude/skills/write-pr/SKILL.md",
    ".agents/skills/write-pr/SKILL.md",
)
DO_ITEM = (
    ".claude/skills/do-item/SKILL.md",
    ".agents/skills/do-item/references/workflow.md",
)


def text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


class ScreenshotSkillTests(unittest.TestCase):
    def test_write_pr_names_the_commands_the_section_and_the_wording_heading(self):
        for path in WRITE_PR:
            body = text(path)
            for needle in (
                "scripts/screenshots.py pair",
                "--setup",
                "--script",
                "## Screenshots",
                "## Wording, before and after",
                "<N>-<what>-before.png",
            ):
                self.assertIn(needle, body, f"{path} lacks {needle!r}")

    def test_write_pr_puts_screenshots_before_shape_for_every_difficulty(self):
        for path in WRITE_PR:
            body = text(path)
            self.assertLess(body.index("`## Screenshots`"), body.index("`## Shape`"), path)
            easy = body[body.index("An **easy** item"):body.index("1. **Opening line**")]
            self.assertIn("## Screenshots", easy, f"{path}: an easy item that a user sees also needs the section")

    def test_write_pr_asks_for_a_changed_line_under_each_pair(self):
        # #562: a subtle change is easy to miss between two images.
        for path in WRITE_PR:
            body = " ".join(text(path).split())
            self.assertIn("`Changed: <what the owner should look at>`", body, path)

    def test_do_item_takes_the_before_shots_with_the_script(self):
        for path in DO_ITEM:
            for needle in ("scripts/screenshots.py shoot main", "--setup", "--script"):
                self.assertIn(needle, text(path), path)

    def test_do_item_points_to_the_visible_change_rule(self):
        # #656: only scripts/check_pull_request.py writes out the paths.
        for path in DO_ITEM:
            body = " ".join(text(path).split())
            for needle in (
                "visible change",
                "the rule at the top of `scripts/check_pull_request.py`",
            ):
                self.assertIn(needle, body, f"{path} lacks {needle!r}")
            self.assertNotIn("`.tsx`", body, f"{path} copies the paths of the rule")


if __name__ == "__main__":
    unittest.main()
