"""The gate of .github/workflows/pr-conflicts.yml: comment on a pull request that fell into conflict (#488).

GitHub sends no event when a pull request becomes unmergeable, so a session
that watches the pull request never wakes. The comment is that event. These
tests run the script against a fake of the GitHub REST calls.
"""

import importlib.util
from pathlib import Path
import sys
import unittest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "conflicting_pull_requests.py"


def load():
    spec = importlib.util.spec_from_file_location("conflicting_pull_requests", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # the dataclass in the script looks itself up there
    spec.loader.exec_module(module)
    return module


class FakeGitHub:
    """Open pull requests and their comments. `mergeable` is a list: one answer per read."""

    def __init__(self):
        self.pulls = {}  # number -> {"sha": str, "mergeable": [..]}
        self.comments = {}  # number -> [body]
        self.locked = set()  # numbers whose comment call fails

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
            assert "base=main" in path, path  # a pull request into another branch has no conflict with main
            return [{"number": number} for number in self.pulls]
        number = int(path.split("/")[4])
        return [{"body": body} for body in self.comments[number]]

    def post(self, path, body):
        if int(path.split("/")[4]) in self.locked:
            raise RuntimeError("gh api: HTTP 403")
        self.comments[int(path.split("/")[4])].append(body)


def outcome(github):
    return load().comment_on_conflicts(github, repo="o/r", sleep=lambda seconds: None)


def run(github):
    return outcome(github).commented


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

    def test_an_unknown_pull_request_is_read_again_after_the_others(self):
        github = FakeGitHub()
        github.add(1, "aaa", *[None] * load().READS, False)  # unknown for the whole first pass
        github.add(2, "bbb", True)
        self.assertEqual(run(github), [1])

    def test_a_pull_request_that_stays_unknown_gets_no_comment_and_is_reported(self):
        github = FakeGitHub()
        github.add(1, "aaa", None)
        result = outcome(github)
        self.assertEqual(result.commented, [])
        self.assertEqual(result.unknown, [1])
        self.assertEqual(github.comments[1], [])

    def test_a_failed_call_does_not_stop_the_others(self):
        github = FakeGitHub()
        github.add(3, "aaa", False)
        github.add(5, "bbb", False)
        github.locked.add(3)
        result = outcome(github)
        self.assertEqual(result.commented, [5])
        self.assertEqual(result.failed, [3])


class SkillRuleTests(unittest.TestCase):
    def test_both_do_item_copies_say_how_to_answer_the_comment(self):
        root = SCRIPT.parent.parent
        for path in (".claude/skills/do-item/SKILL.md", ".agents/skills/do-item/references/workflow.md"):
            body = " ".join((root / path).read_text(encoding="utf-8").split())
            for phrase in ("conflicts with `main`", "Merge `origin/main` into the branch", "no rebase, no force-push"):
                self.assertIn(phrase, body, f"{path} lacks {phrase!r}")


if __name__ == "__main__":
    unittest.main()
