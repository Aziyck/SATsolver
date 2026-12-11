"""The gate of .github/workflows/pr-conflicts.yml: comment on a pull request that fell into conflict (#488).

GitHub sends no event when a pull request becomes unmergeable, so a session
that watches the pull request never wakes. The comment is that event. These
tests run the script against a fake of the GitHub REST calls.
"""

import importlib.util
from pathlib import Path
import unittest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "conflicting_pull_requests.py"


def load():
    spec = importlib.util.spec_from_file_location("conflicting_pull_requests", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeGitHub:
    """Open pull requests and their comments. `mergeable` is a list: one answer per read."""

    def __init__(self):
        self.pulls = {}  # number -> {"sha": str, "mergeable": [..]}
        self.comments = {}  # number -> [body]

    def add(self, number, sha, *mergeable):
        self.pulls[number] = {"sha": sha, "mergeable": list(mergeable)}
        self.comments[number] = []

    def get(self, path):
        number = int(path.rsplit("/", 1)[1])
        pull = self.pulls[number]
        answers = pull["mergeable"]
        mergeable = answers.pop(0) if len(answers) > 1 else answers[0]
        return {"number": number, "mergeable": mergeable, "head": {"sha": pull["sha"]}}

    def get_all(self, path):
        if path.startswith("repos/o/r/pulls"):
            return [{"number": number} for number in self.pulls]
        number = int(path.split("/")[4])
        return [{"body": body} for body in self.comments[number]]

    def post(self, path, body):
        self.comments[int(path.split("/")[4])].append(body)


def run(github):
    return load().comment_on_conflicts(github, repo="o/r", sleep=lambda seconds: None)


class ConflictCommentTests(unittest.TestCase):
    def test_comments_on_a_conflicting_pull_request_and_not_on_a_clean_one(self):
        github = FakeGitHub()
        github.add(1, "aaa", False)
        github.add(2, "bbb", True)
        self.assertEqual(run(github), [1])
        self.assertEqual(len(github.comments[1]), 1)
        self.assertEqual(github.comments[2], [])

    def test_the_comment_tells_the_session_what_to_do(self):
        github = FakeGitHub()
        github.add(1, "aaa", False)
        run(github)
        body = " ".join(github.comments[1][0].split())
        self.assertIn("conflicts with `main`", body)
        self.assertIn("Merge `origin/main`", body)
        self.assertIn("no rebase, no force-push", body)

    def test_does_not_comment_twice_on_the_same_conflict(self):
        github = FakeGitHub()
        github.add(1, "aaa", False)
        run(github)
        self.assertEqual(run(github), [])  # the next push to main, same branch head
        self.assertEqual(len(github.comments[1]), 1)

    def test_comments_again_when_the_branch_moved_and_conflicts_again(self):
        github = FakeGitHub()
        github.add(1, "aaa", False)
        run(github)
        github.pulls[1]["sha"] = "ccc"  # the session merged main and pushed; main moved on
        self.assertEqual(run(github), [1])
        self.assertEqual(len(github.comments[1]), 2)

    def test_waits_while_github_has_not_computed_mergeable(self):
        github = FakeGitHub()
        github.add(1, "aaa", None, None, False)  # null, null, then the answer
        github.add(2, "bbb", None, True)
        self.assertEqual(run(github), [1])
        self.assertEqual(github.comments[2], [])

    def test_a_pull_request_that_stays_unknown_gets_no_comment(self):
        github = FakeGitHub()
        github.add(1, "aaa", None)
        self.assertEqual(run(github), [])
        self.assertEqual(github.comments[1], [])


class SkillRuleTests(unittest.TestCase):
    def test_both_do_item_copies_say_how_to_answer_the_comment(self):
        root = SCRIPT.parent.parent
        for path in (".claude/skills/do-item/SKILL.md", ".agents/skills/do-item/references/workflow.md"):
            body = " ".join((root / path).read_text(encoding="utf-8").split())
            for phrase in ("conflicts with `main`", "Merge `origin/main` into the branch", "no rebase, no force-push"):
                self.assertIn(phrase, body, f"{path} lacks {phrase!r}")


if __name__ == "__main__":
    unittest.main()
