"""Every plan ends with a closing task; an ordinary task never closes a plan (#489).

The Codex copies in .agents/skills/ may lag behind, so only the Claude copies
are pinned here.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def text(path: str) -> str:
    # The wrap differs between files, so compare the words.
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


class ClosingTaskTests(unittest.TestCase):
    def test_the_queue_rules_define_the_closing_task(self):
        body = text("docs/plans/README.md")
        for needle in (
            "## Closing a plan",
            "blocked by every other task of the plan",
            "level `high`",
            "Move the plan to [`done/`](done/)",
            "**Plan closing:**",
            "a `Not hard:` line does not apply to it",
            "--grep '^<PREFIX>-[0-9]* (#'",
            "`git merge-base origin/main HEAD`, then `git diff --name-only <that ID>`",
        ):
            self.assertIn(needle, body)
        # #658: the tip of main also holds what other pull requests merged meanwhile.
        self.assertNotIn("git diff --name-only origin/main", body)

    def test_the_closing_task_fetches_the_history_before_it_lists_the_commits(self):
        # #699: a shallow clone leaves out older plan commits without a warning.
        body = text("docs/plans/README.md")
        step = body[body.index("**Review the whole plan.**"):body.index("**Test the tests.**")]
        listing = step.index("`git log --format=%h --grep")
        for needle in ("`git rev-parse --is-shallow-repository`", "`git fetch --unshallow origin`"):
            self.assertIn(needle, step[:listing])

    def test_the_closing_task_tests_the_tests(self):
        body = text("docs/plans/README.md")
        review, file = body.index("**Review the whole plan.**"), body.index("**File what it finds.**")
        step = body[review:file]
        for needle in (
            "**Test the tests.**",
            "`python scripts/mutation_sample.py --since <base commit> <those files>`",
            "at most 40 mutants in one run",
            "`--per-module 0`",
            "`--per-module 40`",
            "Give each run the 2-hour limit",
            "the number of killed and surviving mutants",
            "A plan that changed only the frontend skips this step.",
        ):
            self.assertIn(needle, step)
        self.assertIn('Follow "Closing a plan"', text(".claude/skills/to-issues/SKILL.md"))

    def test_write_plan_and_the_design_doc_format_name_it(self):
        for path in (
            ".claude/skills/write-plan/SKILL.md",
            ".claude/skills/write-plan/DESIGN-DOC-FORMAT.md",
        ):
            self.assertIn("closing task", text(path), path)

    def test_to_issues_makes_it_hard_and_blocked_by_every_other_task(self):
        # The Codex copy too: its do-item copy already relies on the task.
        for path in (".claude/skills/to-issues/SKILL.md", ".agents/skills/to-issues/SKILL.md"):
            body = text(path)
            for needle in (
                "closing task",
                "`blocked_by` lists every other task of the plan",
                "`difficulty: hard`",
            ):
                self.assertIn(needle, body, path)

    def test_an_ordinary_task_does_not_close_the_plan(self):
        for path in (
            ".claude/skills/do-item/SKILL.md",
            ".claude/skills/write-pr/SKILL.md",
            ".claude/skills/write-plan/DESIGN-DOC-FORMAT.md",
        ):
            body = text(path)
            self.assertNotIn("last open sub-issue", body, path)
            self.assertNotIn("last sub-issue", body, path)
        self.assertIn("An ordinary task never", text(".claude/skills/do-item/SKILL.md"))

    def test_the_reviewer_accepts_the_base_of_a_plan(self):
        body = text(".claude/agents/reviewer.md")
        self.assertIn("When the sender names a base commit", body)


if __name__ == "__main__":
    unittest.main()
