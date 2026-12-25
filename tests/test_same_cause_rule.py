"""A fix covers every place of its cause (#782), and a related follow-up may
join the pull request after the owner's yes (#783).

The rules are prose, so this pins only the key phrases: a copy that lacks one
has lost the rule. The runs of the skill are the do-item evals.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

RULES = "docs/plans/README.md"
SKILLS = (
    ".claude/skills/do-item/SKILL.md",
    ".agents/skills/do-item/references/workflow.md",
)
# The places that point to the follow-up rule and do not write it out again.
POINTERS = SKILLS + (
    "AGENTS.md",
    ".claude/skills/write-pr/SKILL.md",
    ".agents/skills/write-pr/SKILL.md",
)


def text(path: str) -> str:
    # Join the lines: a phrase may wrap in the file.
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


class SameCauseRuleTests(unittest.TestCase):
    def test_skills_check_the_claim_and_search_for_the_cause(self):
        # Claude has one skill with a model gate (ADR 0028); Codex has two skills.
        for path, hand_over in zip(SKILLS, ("pass the model gate", "stops and names")):
            body = text(path)
            for phrase in (
                "confirm its claim",
                "every place with that cause",
                "one issue that lists",
                "not once for each place",
                "another cause",
                "belongs to the item",
                hand_over,
            ):
                self.assertTrue(phrase in body, f"{path} lacks {phrase!r}")

    def test_the_follow_up_rule_is_written_once(self):
        rule = "add it to this pull request, or leave it for later?"
        self.assertTrue(rule in text(RULES), f"{RULES} lacks the question")
        for path in POINTERS:
            body = text(path)
            self.assertTrue("related follow-up" in body, f"{path} lacks the pointer")
            self.assertFalse(rule in body, f"{path} writes the rule out again")

    def test_the_eval_fixture_holds_the_real_rule(self):
        # The evals run the skill against the fixture's copy of the queue rules.
        def rule(path: str) -> str:
            body = text(path)
            start = body.index("- A **related follow-up**")
            return body[start:body.index("the item covers it.", start)]

        self.assertEqual(rule(".claude/skills/do-item/evals/_fixture/world.sh"), rule(RULES))


if __name__ == "__main__":
    unittest.main()
