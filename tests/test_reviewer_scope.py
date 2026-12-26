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

# The Claude files that name the review scope.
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

    def test_reviewer_writes_only_into_its_own_folder(self):
        # It shares the sender's scratchpad, and replaced a script of the session (#870).
        body = text(".claude/agents/reviewer.md")
        self.assertIn("mktemp -d <scratchpad>/reviewer-XXXXXX", body)
        self.assertIn("Write every file inside that folder", body)
        self.assertIn("After the file, add the sentence `Write every file inside <your folder>, and tell each subagent the same.`", body)
        self.assertIn("git diff <base> > <your folder>/", body)

    def test_reviewer_reports_a_review_tool_fault(self):
        # The skill once reviewed the base commit, and the hand review hid it (#553).
        body = text(".claude/agents/reviewer.md")
        self.assertIn("reviewed another target", body)
        self.assertIn("`Review tool fault` heading right after the `Model:` line", body)
        self.assertIn("target that was passed", body)
        self.assertIn("review the change yourself under that heading", body)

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
        self.assertIn("nor is a changed file with no finding or a short list of used tools", body)

    def test_do_item_files_an_older_bug_in_a_changed_file(self):
        body = text(".claude/skills/do-item/SKILL.md")
        self.assertIn("`pre_existing` finding is outside this item, also in a changed file", body)

    def test_do_item_files_an_issue_for_a_review_tool_fault(self):
        body = text(".claude/skills/do-item/SKILL.md")
        self.assertIn("`Review tool fault`", body)
        self.assertIn("is not a full review", body)
        self.assertIn("about the reviewer", body)
        self.assertIn("review was by hand", body)

    def test_a_review_tool_fault_closes_only_after_a_second_review(self):
        # The fix of #487 left 30 pull requests with no second review (#554).
        heading = "## An issue about the review tool"
        body = text(".claude/skills/to-issues/ISSUE-FORMAT.md")
        self.assertIn(heading, body)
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
            self.assertIn(phrase, rule, f"the rule lacks: {phrase}")


if __name__ == "__main__":
    unittest.main()
