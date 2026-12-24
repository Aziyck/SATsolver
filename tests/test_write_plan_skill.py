"""The planning session waits for the issues of its plan and checks them (#785).

A guard on the wording only; a run of the skill on a fixture shows that it works.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def text(path: str) -> str:
    # The wrap differs between files, so compare the words.
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


class IssueCheckTests(unittest.TestCase):
    def setUp(self):
        self.skill = text(".claude/skills/write-plan/SKILL.md")

    def section(self, start: str, end: str) -> str:
        return self.skill[self.skill.index(start):self.skill.index(end)]

    def test_it_waits_for_the_run_that_makes_the_issues(self):
        step = self.section("## 5. Wait for the issues", "## 6. Check the issues")
        for needle in (
            "`event=workflow_dispatch`",  # the run that the merge push starts only finds the plan
            "`issues (<name>)`",
            "`header (<name>)`",
            "do not say that the issues are ready",
        ):
            self.assertIn(needle, step)

    def test_it_checks_each_issue_against_the_plan_and_the_code(self):
        step = self.section("## 6. Check the issues", "## 7. ")
        for needle in (
            "every MUST, SHOULD, failure path and quality target",
            "hard triggers",
            "`blocked_by`",
            "files, functions and behaviour",
            "asks the owner",
            "creates no issue",
        ):
            self.assertIn(needle, step)

    def test_the_issues_mode_checks_issues_that_exist(self):
        mode = self.skill[self.skill.index("## 7. "):]
        self.assertIn("**`Issues: #N`:** do step 6 and nothing else.", mode)

    def test_the_review_mode_takes_a_plan_from_any_branch(self):
        review = text(".claude/skills/write-plan/REVIEW.md")
        self.assertIn("its title is `Plan: <name>`", review)
        self.assertNotIn("starts with `plan/`", review)


if __name__ == "__main__":
    unittest.main()
