"""The step after Claude in .github/workflows/plan-issues.yml: scripts/plan_header.py.

The script changes one line of a plan on main, with a key that can push
anything there. So it must refuse everything that is not clearly finished, and
the job that runs Claude must not get the key.
"""

import importlib.util
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "plan-issues.yml"
TO_ISSUES = ROOT / ".claude" / "skills" / "to-issues" / "SKILL.md"
PLAN = "# Plan: x\n\n- **Written:** 2026-12-01\n- **Issues:** none yet\n\n## Text\n\n- **Issues:** none yet\n"


def load():
    # The script imports its neighbours in scripts/.
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        spec = importlib.util.spec_from_file_location("plan_header", ROOT / "scripts" / "plan_header.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.pop(0)


def issue(number, title, labels=("plan",), **more):
    return {"number": number, "title": title, "labels": [{"name": name} for name in labels], **more}


class FakeApi:
    """GitHub with one finished plan: parent #10, tasks #11 and #12, closing task #13."""

    def __init__(self):
        self.issues = [issue(10, "Plan: alpha"), issue(20, "Plan: alphabet")]
        self.tasks = [issue(11, "AL-1. One", ()), issue(12, "AL-2. Two", ()), issue(13, "AL-3. Close the plan", ())]
        self.blockers = [11, 12]

    def get_all(self, path):
        path = path.split("?")[0]
        if path == "repos/o/r/issues":
            return self.issues
        if path == "repos/o/r/issues/10/sub_issues":
            return self.tasks
        if path == "repos/o/r/issues/13/dependencies/blocked_by":
            return [{"number": number} for number in self.blockers]
        raise AssertionError(path)


class PlanHeaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.plans = Path(tmp.name)
        self.api = FakeApi()
        self.write("alpha", PLAN)
        self.write("beta", PLAN)

    def write(self, name, text):
        (self.plans / f"{name}.md").write_bytes(text.encode())

    def read(self, name):
        return (self.plans / f"{name}.md").read_bytes().decode()

    def run_script(self, name="alpha"):
        return load().set_header(self.api, "o/r", name, self.plans)

    def assert_refused(self, message, name="alpha"):
        before = {path: path.read_bytes() for path in self.plans.iterdir()}
        with self.assertRaisesRegex(ValueError, message):
            self.run_script(name)
        self.assertEqual({path: path.read_bytes() for path in self.plans.iterdir()}, before)

    def test_changes_only_the_header_line_of_the_named_plan(self):
        self.assertEqual(self.run_script(), 10)
        self.assertEqual(self.read("alpha"), PLAN.replace("none yet", "#10", 1))
        self.assertEqual(self.read("beta"), PLAN)

    def test_crlf_line_endings_stay(self):
        self.write("alpha", PLAN.replace("\n", "\r\n"))
        self.run_script()
        self.assertEqual(self.read("alpha"), PLAN.replace("none yet", "#10", 1).replace("\n", "\r\n"))

    def test_an_issue_without_the_plan_label_is_no_parent(self):
        # Anyone can open an issue with this title; only a collaborator can label it.
        self.api.issues.insert(0, issue(9, "Plan: alpha", ()))
        self.assertEqual(self.run_script(), 10)
        self.write("alpha", PLAN)
        del self.api.issues[1]
        self.assert_refused("no open issue")

    def test_a_pull_request_is_no_parent(self):
        self.api.issues[0]["pull_request"] = {}
        self.assert_refused("no open issue")

    def test_two_parents_are_refused(self):
        self.api.issues.append(issue(30, "Plan: alpha"))
        self.assert_refused("#10, #30")

    def test_a_plan_without_the_header_line_is_refused(self):
        self.write("alpha", PLAN.replace("none yet", "#7", 1))
        self.assert_refused("none yet")

    def test_an_unknown_or_unsafe_name_is_refused(self):
        self.assert_refused("none yet", name="gamma")
        self.assert_refused("none yet", name="../plans/alpha")

    def test_issues_that_claude_did_not_finish_are_refused(self):
        self.api.blockers = [11]
        self.assert_refused("#12")
        # A task that was made but not linked to the parent.
        self.api.blockers = [11, 12]
        unlinked = self.api.tasks.pop(1)
        self.assert_refused("#12")
        self.api.tasks.insert(1, unlinked)
        self.api.tasks.pop()
        self.assert_refused("Close the plan")
        self.api.tasks.clear()
        self.assert_refused("Close the plan")

    def test_a_closing_task_alone_is_refused(self):
        del self.api.tasks[:2]
        self.api.blockers = []
        self.assert_refused("no other task")


class WorkflowTests(unittest.TestCase):
    def test_the_job_that_runs_claude_cannot_push(self):
        head, jobs = WORKFLOW.read_text(encoding="utf-8").split("\njobs:\n")
        self.assertIn("contents: read", head)
        parts = re.split(r"(?m)^  ([\w-]+):$", jobs)
        jobs = dict(zip(parts[1::2], parts[2::2]))
        claude = [name for name, text in jobs.items() if "claude-code-action@" in text]
        with_key = [name for name, text in jobs.items() if "secrets.PLAN_HEADER_KEY" in text]
        self.assertEqual((claude, with_key), (["issues"], ["header"]))
        self.assertNotRegex(head + "".join(jobs.values()), r"contents: write|write-all")
        # The environment gives its secrets to main only.
        self.assertIn("environment: plan-header", jobs["header"])
        self.assertNotIn("environment:", jobs["issues"])

    def test_claude_needs_no_variable_in_front_of_a_command(self):
        # `Bash(T=:*)` matches nothing: `T='...' gh api` is refused with it (#719).
        workflow = WORKFLOW.read_text(encoding="utf-8")
        allowed = re.search(r'--allowed-tools "([^"]*)"', workflow).group(1)
        self.assertEqual(allowed, "Bash(gh api:*),Bash(git remote:*),Bash(mkdir:*),Read,Write,Edit,Glob,Grep,Skill")
        # Only in this mode is the allow list the whole list.
        self.assertIn("--permission-mode default", workflow)
        for text in (workflow, TO_ISSUES.read_text(encoding="utf-8")):
            self.assertNotRegex(text, r"\b\w+='[^'\n]*' gh api|\benv\.\w+")


if __name__ == "__main__":
    unittest.main()
