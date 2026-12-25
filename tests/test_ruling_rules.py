"""The item skills and the reviewer, in both the Claude and Codex copies, hold the ruling rules (#369).

An agent settled a design choice by cost (#344, #346, #354, #364) and the owner
reversed it later. The rules are prose, so this pins only the key phrases: a
copy that lacks one has lost the rule.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The one phrase every copy uses for the things a ruling may not avoid changing.
SHARED_THINGS = "a shared catalogue, an API shape or a stored format"

SKILLS = (
    ".claude/skills/do-item/SKILL.md",
    ".agents/skills/do-item/references/workflow.md",
)
REVIEWERS = (
    ".claude/agents/reviewer.md",
    ".codex/agents/wizsat-reviewer.toml",
)


def text(path: str) -> str:
    # Join the lines: a phrase may wrap in the file.
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


def need(phrase: str, body: str, message: str) -> None:
    # assertIn would print the whole file on a failure.
    if phrase not in body:
        raise AssertionError(f"{message}: {phrase!r}")


class RulingRuleTests(unittest.TestCase):
    def test_skills_ask_before_a_ruling_avoids_a_shared_thing(self):
        for path in SKILLS:
            body = text(path)
            need(SHARED_THINGS, body, f"{path} lacks the shared-thing rule")
            need("one short question", body, f"{path} does not say to ask")
            need("recommendation", body, f"{path} lacks the recommendation")

    def test_skills_hand_a_hard_area_fix_to_the_hard_model(self):
        # Claude has one skill with a model gate (ADR 0028); Codex has two skills.
        for path, hand_over in zip(SKILLS, ("pass the model gate", "do-item-hard")):
            body = text(path)
            need("do not design around it", body, f"{path} lacks the rule")
            need(hand_over, body, f"{path} does not name the hand-over")

    def test_skills_pass_the_rulings_to_the_reviewer(self):
        for path in SKILLS:
            need("rulings", text(path).lower(), f"{path} hides the rulings")

    def test_reviewers_flag_a_ruling_that_names_a_difficulty_or_trigger(self):
        for path in REVIEWERS:
            body = text(path)
            need(SHARED_THINGS, body, f"{path} lacks the shared-thing check")
            need("difficulty level", body, f"{path} does not flag a level")
            need("hard trigger", body, f"{path} does not flag a trigger")


if __name__ == "__main__":
    unittest.main()
