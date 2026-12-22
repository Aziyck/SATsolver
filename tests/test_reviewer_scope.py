"""The reviewer reads the whole branch, not only uncommitted changes (#370).

The cloud Stop hook asks a session to commit during the review. A review of
"the working tree's diff" would then lose the committed part.

The `code-review` skill reads a commit ID as "review that one commit", so the
base ID is no target (#487). The reviewer hands the skill a patch file of
`git diff <base>`, and sorts findings about other files under their own heading.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = "git merge-base origin/main HEAD"

# The Claude files that name the review scope. do-item-hard only points at
# do-item, so it follows by reference.
FILES = (
    ".claude/agents/reviewer.md",
    ".claude/skills/do-item/SKILL.md",
)


def text(path: str) -> str:
    # Join the lines: a phrase may wrap in the file.
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


class ReviewerScopeTests(unittest.TestCase):
    def test_files_name_the_merge_base_diff(self):
        for path in FILES:
            body = (ROOT / path).read_text(encoding="utf-8")
            self.assertIn(BASE, body, f"{path} lacks the merge-base diff")

    def test_reviewer_no_longer_limits_itself_to_the_working_tree(self):
        body = (ROOT / ".claude/agents/reviewer.md").read_text(encoding="utf-8")
        self.assertNotIn("working tree's diff", body)
        self.assertNotIn("current diff of the working tree", body)

    def test_reviewer_does_not_pass_the_base_commit_as_target(self):
        # A commit ID as target reviews that one commit, already on main (#487).
        body = text(".claude/agents/reviewer.md")
        self.assertNotIn("base ID as its target", body)
        self.assertIn("patch file", body)
        self.assertIn("git diff <base> >", body)

    def test_reviewer_sorts_findings_outside_the_diff(self):
        body = text(".claude/agents/reviewer.md")
        self.assertIn("`Outside this change`", body)
        self.assertIn("not in the list of changed files", body)

    def test_do_item_files_outside_findings_as_new_findings(self):
        body = text(".claude/skills/do-item/SKILL.md")
        self.assertIn("`Outside this change`", body)
        self.assertIn("Found while #N", body)

    def test_reviewer_reports_a_review_tool_fault(self):
        # The skill once reviewed the base commit, and the hand review hid it (#553).
        body = text(".claude/agents/reviewer.md")
        self.assertIn("`Review tool fault`", body)
        self.assertIn("differ from `git diff --name-only <base>`", body)
        self.assertIn("the target that was passed", body)
        # Files without findings were still read: no fault from findings alone.
        self.assertIn("The files its findings name do not show this", body)
        self.assertIn("Add only step 3's hand findings, under `Review tool fault`", body)

    def test_reviewer_asks_for_the_findings_the_skill_hides(self):
        # Since Claude Code 2.1.348 the skill leaves these out unless asked (#643).
        options = "--include-nits --include-pre-existing"
        body = text(".claude/agents/reviewer.md")
        self.assertIn(f"`<level> {options} <file>`", body)
        # The owner runs the skill by hand when the reviewer cannot.
        self.assertIn(f"`/code-review <level> {options}`", text(".claude/skills/do-item/SKILL.md"))
        self.assertIn("A finding with no severity label is `important`", body)

    def test_an_empty_list_is_no_review_tool_fault(self):
        # #599: the reviewer took an empty list for a fault of the skill.
        body = text(".claude/agents/reviewer.md")
        self.assertIn("An empty list of findings is not a fault", body)
        self.assertIn("nor is a short list of used tools", body)
        self.assertIn("does not show what the skill read, say so", body)

    def test_do_item_files_an_older_bug_in_a_changed_file(self):
        body = text(".claude/skills/do-item/SKILL.md")
        self.assertIn("A `pre_existing` finding is outside this item, also in a changed file", body)

    def test_do_item_files_an_issue_for_a_review_tool_fault(self):
        body = text(".claude/skills/do-item/SKILL.md")
        self.assertIn("`Review tool fault`", body)
        self.assertIn("is not a full review", body)
        self.assertIn("about the reviewer", body)
        self.assertIn("review was by hand", body)

    def test_a_review_tool_fault_closes_only_after_a_second_review(self):
        # The fix of #487 left 30 pull requests with no second review (#554).
        heading = "## Statuses and closing an item"
        body = text("docs/plans/README.md")
        self.assertIn(heading, body)
        # The rule belongs to the closing rules, not to another section.
        rule = body.split(heading, 1)[1]
        for phrase in (
            "fault of the review tool",
            "the `reviewer` agent",
            "a check in \"Before you finish\"",
            "names the date the fault started",
            "lists the pull requests merged with a review since that date",
            "closes only when",
            "second review",
            "an audit issue that lists them exists",
        ):
            self.assertIn(phrase, rule, f"the closing rules lack: {phrase}")


if __name__ == "__main__":
    unittest.main()
