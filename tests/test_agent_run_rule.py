"""A change to an agent or a skill is checked by one run of it, not by its wording (#555).

#370 changed the `reviewer` agent's target and only a wording test checked it.
30 pull requests then passed a broken review (#487, #543). The rule is prose, so
this pins the key phrases: a copy that lacks one has lost the rule.
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The one phrase every copy uses for the run.
RUN = "one run of that agent or skill"

RULE = "docs/plans/README.md"
# The steps that do the run and the step that shows its output.
STEPS = (
    ".claude/skills/do-item/SKILL.md",
    ".agents/skills/do-item/references/workflow.md",
    ".claude/skills/write-pr/SKILL.md",
    ".agents/skills/write-pr/SKILL.md",
)


def text(path: str) -> str:
    # Join the lines: a phrase may wrap in the file.
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


def need(phrase: str, body: str, message: str) -> None:
    # assertIn would print the whole file on a failure.
    if phrase not in body:
        raise AssertionError(f"{message}: {phrase!r}")


class AgentRunRuleTests(unittest.TestCase):
    def test_the_queue_rules_require_a_run_in_done_when(self):
        body = text(RULE)
        need(RUN, body, f"{RULE} lacks the run")
        need("`.claude/agents/`", body, f"{RULE} does not name the agents folder")
        need("test branch or fixture", body, f"{RULE} does not say where to run")
        need("shows the run's output", body, f"{RULE} does not ask for the output")
        need("does not replace the run", body, f"{RULE} lets a wording test stand in")

    def test_the_item_and_pull_request_steps_name_the_run(self):
        for path in STEPS:
            need(RUN, text(path), f"{path} lacks the run")


if __name__ == "__main__":
    unittest.main()
