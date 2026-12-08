"""The reviewer reads the whole branch, not only uncommitted changes (#370).

The cloud Stop hook asks a session to commit during the review. A review of
"the working tree's diff" would then lose the committed part.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "$(git merge-base origin/main HEAD)"

# The Claude files that name the review scope. do-item-hard only points at
# do-item, so it follows by reference.
FILES = (
    ".claude/agents/reviewer.md",
    ".claude/skills/do-item/SKILL.md",
)


class ReviewerScopeTests(unittest.TestCase):
    def test_files_name_the_merge_base_diff(self):
        for path in FILES:
            body = (ROOT / path).read_text(encoding="utf-8")
            self.assertIn(BASE, body, f"{path} lacks the merge-base diff")

    def test_reviewer_no_longer_limits_itself_to_the_working_tree(self):
        body = (ROOT / ".claude/agents/reviewer.md").read_text(encoding="utf-8")
        self.assertNotIn("working tree's diff", body)
        self.assertNotIn("current diff of the working tree", body)

    def test_do_item_hard_still_defers_to_do_item(self):
        body = (ROOT / ".claude/skills/do-item-hard/SKILL.md").read_text(encoding="utf-8")
        self.assertIn(".claude/skills/do-item/SKILL.md", body)


if __name__ == "__main__":
    unittest.main()
