"""A session claims its item, and no other session picks or suggests it (#671).

The rule is prose, so this pins its key phrases in each copy. The do-item evals
run the skill on a claimed item.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RULE = "docs/plans/README.md"
# Each file that says when an item can start.
CAN_START = (
    RULE,
    ".claude/skills/do-item/SKILL.md",
    ".claude/skills/to-issues/ISSUE-FORMAT.md",
    ".agents/skills/do-item/references/workflow.md",
)
WRITE_PR = (".claude/skills/write-pr/SKILL.md", ".agents/skills/write-pr/SKILL.md")


def words(path: str) -> str:
    # The wrap differs between the copies, so compare the words.
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


class ClaimRuleTests(unittest.TestCase):
    def test_a_claimed_item_cannot_start(self):
        for path in CAN_START:
            self.assertIn("no `needs-decision` or `in progress` label", words(path), path)

    def test_the_rule_has_the_calls_for_claim_and_release(self):
        body = words(RULE)
        section = body[body.index("## Claims"):body.index("## Closing a plan")]
        self.assertIn('issues/N/labels -f "labels[]=in progress"', section)
        self.assertIn("**Claude:** Working on this: <session link>, branch `<branch>`.", section)
        self.assertIn("issues/N/labels/in%20progress", section)

    def test_the_skills_claim_the_item_they_pick(self):
        for path in (".claude/skills/do-item/SKILL.md", ".agents/skills/do-item/references/workflow.md"):
            self.assertIn("**Claim it**", words(path), path)

    def test_the_next_item_comes_from_a_fresh_list(self):
        for path in WRITE_PR:
            self.assertIn("Read the open issues again just before you name it", words(path), path)
        # A list without labels cannot show a claim.
        for path in (RULE, "docs/guide/github.md", ".claude/skills/do-item/SKILL.md"):
            self.assertIn('\\(.title) [\\([.labels[].name] | join(", "))]', words(path), path)

    def test_a_session_checks_its_claim_after_a_wait(self):
        # #673: the claim can expire while the session waits, and another session can take the item.
        for path in (".claude/skills/do-item/SKILL.md", ".agents/skills/do-item/references/workflow.md"):
            self.assertIn("When you continue after a wait, check that the claim is still yours", words(path), path)
        self.assertNotIn("A claim does not expire", words(RULE))


if __name__ == "__main__":
    unittest.main()
