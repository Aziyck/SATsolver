"""The closing task first checks the reviewer on a change with known defects (#786).

A new version of Claude Code twice made the review weaker without a sign
(#487, #643). The wording tests of the reviewer stay green when the tool
changes, so a closing task runs the reviewer on this change first.
"""

import codecs
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = "scripts/review_check.py"
FIXTURE = "tests/fixtures/review_check"


def text(path: str) -> str:
    return " ".join((ROOT / path).read_text(encoding="utf-8").split())


def plain(name: str) -> str:
    return codecs.decode((ROOT / FIXTURE / f"{name}.rot13").read_text(encoding="utf-8"), "rot13")


def git(folder: Path, *args: str) -> str:
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
    return subprocess.run(["git", "-C", str(folder), *identity, *args], check=True, capture_output=True, text=True).stdout


class ReviewCheckScriptTests(unittest.TestCase):
    def test_the_script_makes_a_repository_with_the_change_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp).resolve() / "branch"
            run = [sys.executable, str(ROOT / SCRIPT), str(checkout)]
            out = subprocess.run(run, check=True, capture_output=True, text=True).stdout

            # The reviewer finds the base as usual.
            base = git(checkout, "merge-base", "origin/main", "HEAD").strip()
            changed = git(checkout, "diff", "--name-only", base).split()
            self.assertEqual(len(changed), 1, changed)
            self.assertEqual(git(checkout, "show", f"{base}:{changed[0]}"), plain("before"))
            self.assertEqual((checkout / changed[0]).read_text(encoding="utf-8"), plain("after"))
            # No file and no history of this project, which would say that it is a test.
            self.assertEqual(git(checkout, "log", "--all", "--name-only", "--format=").split(), changed * 2)
            for needle in (str(checkout), "level high", plain("defects")):
                self.assertIn(needle, out)
            # A second run into the same folder says what to do.
            again = subprocess.run(run, capture_output=True, text=True)
            self.assertIn("already exists", again.stderr)

            # The reviewer must not find the list of defects by a search of the
            # session's own checkout. git grep exits with 1 when nothing matches.
            # --no-index: scripts/mutation_sample.py runs the tests in a copy that is not a git repository.
            names = [Path(changed[0]).stem, *re.findall(r"^def (\w+)", plain("after"), re.MULTILINE)]
            found = subprocess.run(
                ["git", "-C", str(ROOT), "grep", "--no-index", "--exclude-standard", "-l", "-w", "-E", "|".join(names)], capture_output=True, text=True
            )
            self.assertEqual((found.returncode, found.stdout), (1, ""))

    def test_the_change_has_its_three_defects(self):
        # A tidied fixture would make a closing task report a fault that is not there.
        older, changed = ({}, {})
        exec(plain("before"), older)
        exec(plain("after"), changed)
        median, share, line = (changed[name] for name in re.findall(r"^def (\w+)", plain("after"), re.MULTILINE))
        self.assertEqual(share(["UNKNOWN"]), 1.0)
        self.assertEqual(median([1.0, 3.0]), 3.0)
        self.assertIn("where", line(1, 2))
        # The median bug is older than the change.
        self.assertIn(median.__name__, older)


class ReviewCheckRuleTests(unittest.TestCase):
    def test_the_reviewer_gives_the_claude_code_version(self):
        body = text(".claude/agents/reviewer.md")
        self.assertIn("`claude --version`", body)
        self.assertIn("`Model: <the exact model ID from your system prompt>, Claude Code <version>`", body)
        self.assertIn("When the sender names a checkout folder", body)
        self.assertIn("Claude Code version", text(".claude/skills/write-pr/SKILL.md"))

    def test_closing_a_plan_checks_the_reviewer_first(self):
        body = text("docs/plans/CLOSING.md")
        step = body[body.index("The closing task, in this order:"):body.index("**Review the whole plan.**")]
        for needle in (
            "1. **Check the reviewer.**",
            f"`python {SCRIPT} <scratchpad>/branch`",
            "the list of defects",
            "stop, tell the owner",
            "fault of the review tool",
        ):
            self.assertIn(needle, step)


if __name__ == "__main__":
    unittest.main()
