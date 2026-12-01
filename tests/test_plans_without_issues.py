"""The gate of .github/workflows/plan-issues.yml: which plans still need their issues.

The workflow starts Claude only when this script names a plan, so a push to
docs/plans/ that leaves no accepted plan without issues costs no tokens.
"""

import importlib.util
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "plans_without_issues.py"


def load():
    spec = importlib.util.spec_from_file_location("plans_without_issues", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def plan(issues_line: str) -> str:
    return f"# Plan: x\n\n- **Written:** 2026-12-01\n{issues_line}\n\n## Problem statement\n\nText.\n"


class PlansWithoutIssuesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.plans = Path(self.tmp.name)
        (self.plans / "done").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name: str, text: str) -> None:
        (self.plans / name).write_text(text, encoding="utf-8")

    def test_names_only_accepted_plans_without_issues(self):
        self.write("alpha.md", plan("- **Issues:** none yet"))
        self.write("beta.md", plan("- **Issues:** #100"))
        self.write("gamma.md", plan("- **Issues:** none yet"))
        self.write("older.md", "# Plan: older\n\n- **Status:** proposed\n")
        self.write("README.md", "An accepted plan whose header says `Issues: none yet` has no issues yet.\n")
        (self.plans / "done" / "old.md").write_text(plan("- **Issues:** none yet"), encoding="utf-8")
        self.assertEqual(load().plans_without_issues(self.plans), ["alpha", "gamma"])

    def test_the_header_line_counts_not_a_mention_in_the_text(self):
        self.write("delta.md", plan("- **Issues:** #7") + "\nA plan says `- **Issues:** none yet` until then.\n")
        self.assertEqual(load().plans_without_issues(self.plans), [])

    def test_crlf_files_are_read_like_lf(self):
        (self.plans / "eps.md").write_bytes(plan("- **Issues:** none yet").replace("\n", "\r\n").encode())
        self.assertEqual(load().plans_without_issues(self.plans), ["eps"])

    def test_a_name_outside_lowercase_digits_and_dashes_is_refused(self):
        # The names reach a shell and a prompt in the workflow.
        self.write("ok-name-2.md", plan("- **Issues:** none yet"))
        self.write("x;curl evil.md", plan("- **Issues:** none yet"))
        with self.assertRaises(ValueError):
            load().plans_without_issues(self.plans)

    def test_nothing_to_do_is_an_empty_list(self):
        self.write("beta.md", plan("- **Issues:** #100"))
        self.assertEqual(load().plans_without_issues(self.plans), [])


if __name__ == "__main__":
    unittest.main()
