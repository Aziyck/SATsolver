"""The script of .github/workflows/expire-claims.yml: free the items of dead sessions (#673).

These tests run it against a fake of the GitHub REST calls.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import expire_claims  # noqa: E402  (the scripts folder is not a package)

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
LABEL = "in progress"


def ago(hours):
    return (NOW - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def claim(hours, branch="claude/x", author="OWNER"):
    body = f"**Claude:** Working on this: https://claude.ai/code/session_1, branch `{branch}`."
    return {"body": body, "created_at": ago(hours), "author_association": author}


class FakeGitHub:
    def __init__(self):
        self.issues, self.comments, self.labelled = {}, {}, {}
        self.branches = {"main": ago(1)}  # name -> date of its last commit
        self.pulls = []
        self.closed = {}  # number -> date of the last close
        self.gone = set()  # issues whose label is removed between the list and the delete
        self.before_branch_read = None  # runs while the script checks a claim
        self.broken = set()  # paths that fail with a server error

    def add(self, number, *comments, labelled, state="open", labels=(LABEL,), pull=False):
        self.issues[number] = {"number": number, "state": state, "labels": [{"name": n} for n in labels]}
        if pull:
            self.issues[number]["pull_request"] = {}
        self.comments[number] = list(comments)
        self.labelled[number] = labelled is not None and ago(labelled)

    def add_pull(self, branch, body="", author="OWNER"):
        self.pulls.append({"head": {"ref": branch}, "body": body, "author_association": author})

    def labels(self, number):
        return [label["name"] for label in self.issues[number]["labels"]]

    def get(self, path):
        if path in self.broken:
            raise RuntimeError(f"gh api {path}: HTTP 502")
        if path == "repos/o/r":
            return {"default_branch": "main"}
        if self.before_branch_read:
            self.before_branch_read()
        name = path.removeprefix("repos/o/r/branches/")
        if name not in self.branches:
            raise RuntimeError(f"gh api {path}: gh: Branch not found (HTTP 404)")
        return {"commit": {"commit": {"committer": {"date": self.branches[name]}}}}

    def get_all(self, path):
        if path.startswith("repos/o/r/issues?"):
            assert "state=all" in path, path
            return list(self.issues.values())
        if path.startswith("repos/o/r/pulls?"):
            assert "state=open" in path, path
            return self.pulls
        number = int(path.split("/")[4])
        if "/events" in path:
            other = {"event": "labeled", "label": {"name": "type: fix"}, "created_at": ago(0)}
            events = [other]
            if self.labelled[number]:
                events.append({"event": "labeled", "label": {"name": LABEL}, "created_at": self.labelled[number]})
            if number in self.closed:
                events.append({"event": "closed", "created_at": self.closed[number]})
            return events
        return self.comments[number]

    def post(self, path, body):
        self.comments[int(path.split("/")[4])].append(
            {"body": body, "created_at": ago(0), "author_association": "NONE"})

    def delete(self, path):
        if int(path.split("/")[4]) in self.gone:
            raise RuntimeError(f"gh api {path}: gh: Label does not exist (HTTP 404)")
        number, name = int(path.split("/")[4]), path.rsplit("/", 1)[1].replace("%20", " ")
        self.issues[number]["labels"] = [x for x in self.issues[number]["labels"] if x["name"] != name]


class ExpireClaimsTests(unittest.TestCase):
    def setUp(self):
        self.github = FakeGitHub()

    def run_script(self):
        return expire_claims.expire_claims(self.github, "o/r", NOW)

    def assert_kept(self, number=1):
        before = len(self.github.comments[number])
        self.run_script()
        self.assertIn(LABEL, self.github.labels(number))
        self.assertEqual(len(self.github.comments[number]), before)

    def test_a_dead_claim_loses_the_label_and_gets_one_comment(self):
        self.github.add(1, claim(49), labelled=49, labels=("type: fix", LABEL))
        self.github.branches["claude/x"] = ago(49)
        self.run_script()
        self.assertEqual(self.github.labels(1), ["type: fix"])
        self.assertIn("claude/x", self.github.comments[1][-1]["body"])
        self.run_script()
        self.assertEqual(len(self.github.comments[1]), 2)

    def test_a_branch_that_does_not_exist_is_no_activity(self):
        self.github.add(1, claim(49), labelled=49)
        self.run_script()
        self.assertEqual(self.github.labels(1), [])

    def test_a_claim_of_the_last_two_days_stays(self):
        self.github.add(1, claim(47), labelled=47)
        self.assert_kept()

    def test_the_newest_claim_counts(self):
        self.github.add(1, claim(90), claim(3, "claude/y"), labelled=90)
        self.assert_kept()

    def test_a_label_added_again_counts_before_its_comment_arrives(self):
        self.github.add(1, claim(90), labelled=0)
        self.assert_kept()

    def test_a_recent_commit_keeps_the_claim(self):
        self.github.add(1, claim(90), labelled=90)
        self.github.branches["claude/x"] = ago(47)
        self.assert_kept()

    def test_an_open_pull_request_keeps_the_claim(self):
        self.github.add(1, claim(90), labelled=90)
        self.github.branches["claude/x"] = ago(80)
        self.github.add_pull("claude/x", body=None)
        self.assert_kept()

    def test_commits_on_main_do_not_keep_a_claim_that_names_main(self):
        self.github.add(1, claim(49, "main"), labelled=49)
        self.run_script()
        self.assertEqual(self.github.labels(1), [])

    def test_a_label_without_a_comment_expires_by_its_own_age(self):
        self.github.add(1, labelled=49)
        self.github.add(2, labelled=47)
        self.run_script()
        self.assertEqual((self.github.labels(1), self.github.labels(2)), ([], [LABEL]))

    def test_a_comment_of_a_stranger_is_no_claim(self):
        # The repository is public: anyone can write a comment that looks like a claim.
        self.github.add(1, claim(49), claim(1, author="NONE"), labelled=49)
        self.run_script()
        self.assertEqual(self.github.labels(1), [])

    def test_a_closed_issue_loses_the_label_without_a_comment(self):
        self.github.add(1, claim(1), labelled=1, state="closed")
        self.run_script()
        self.assertEqual(self.github.labels(1), [])
        self.assertEqual(len(self.github.comments[1]), 1)

    def test_a_failed_read_keeps_the_claim_and_does_not_stop_the_others(self):
        self.github.add(1, claim(49), labelled=49)
        self.github.broken.add("repos/o/r/branches/claude/x")
        self.github.add(2, claim(49, "claude/y"), labelled=49)
        failed = self.run_script()
        self.assertEqual((self.github.labels(1), self.github.labels(2)), ([LABEL], []))
        self.assertEqual(failed, [1])

    def test_a_claim_on_main_stays_while_a_pull_request_fixes_the_item(self):
        # A local session claims on main and makes its branch afterwards.
        self.github.add(1, claim(90, "main"), labelled=90)
        self.github.add_pull("fix/1", body="Fixes #7\nFixes #1\n\nText.")
        self.assert_kept()

    def test_the_pull_request_of_another_item_or_of_a_stranger_keeps_nothing(self):
        self.github.add(1, claim(90, "main"), labelled=90)
        self.github.add_pull("fix/11", body="Fixes #11")
        self.github.add_pull("fix/1", body="Fixes #1", author="NONE")
        self.run_script()
        self.assertEqual(self.github.labels(1), [])

    def test_a_reopened_issue_is_free_until_it_is_claimed_again(self):
        self.github.add(1, claim(3), labelled=3)
        self.github.closed[1] = ago(1)
        self.run_script()
        self.assertEqual((self.github.labels(1), len(self.github.comments[1])), ([], 1))
        self.github.add(2, claim(3), claim(0.5), labelled=3)
        self.github.closed[2] = ago(1)
        self.assert_kept(2)

    def test_an_issue_without_a_label_event_does_not_stop_the_others(self):
        self.github.add(1, labelled=None)
        self.github.add(2, claim(49), labelled=49)
        self.run_script()
        self.assertEqual((self.github.labels(1), self.github.labels(2)), ([], []))

    def test_a_branch_name_can_hold_other_characters(self):
        self.github.add(1, claim(1, "fix/c++-parser#2"), labelled=90)
        self.assert_kept()

    def test_a_claim_made_during_the_check_stays(self):
        self.github.add(1, claim(49), labelled=49)
        self.github.before_branch_read = lambda: self.github.comments[1].append(claim(0, "claude/y"))
        self.run_script()
        self.assertEqual(self.github.labels(1), [LABEL])

    def test_a_label_released_meanwhile_is_no_failure_and_gets_no_comment(self):
        self.github.add(1, claim(49), labelled=49)
        self.github.gone.add(1)
        self.assertEqual(self.run_script(), [])
        self.assertEqual(len(self.github.comments[1]), 1)

    def test_items_without_the_label_and_pull_requests_are_left_alone(self):
        self.github.add(1, claim(90), labelled=90, labels=("type: fix",))
        self.github.add(2, claim(90), labelled=90, pull=True)
        self.run_script()
        self.assertEqual((self.github.labels(1), self.github.labels(2)), (["type: fix"], [LABEL]))


if __name__ == "__main__":
    unittest.main()
