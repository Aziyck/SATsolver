"""Comment on each open pull request that has a merge conflict with its base.

GitHub sends no event when a pull request becomes unmergeable, so a session
that watches the pull request never wakes (#488). A comment is an event it
does receive. The workflow .github/workflows/pr-conflicts.yml runs this after
each push to `main`.

    python scripts/conflicting_pull_requests.py OWNER/REPO
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import subprocess
import sys
import time

MARKER = "<!-- pr-conflict:{sha} -->"
COMMENT = """\
This pull request now conflicts with `main`.

Merge `origin/main` into the branch (no rebase, no force-push), resolve the
conflicts, run the checks again, and push.

""" + MARKER

# GitHub computes `mergeable` on demand after a push: the first read gives
# null. Read again after a pause. 6 reads cover the usual few seconds.
READS = 6
PAUSE_SECONDS = 5


class GhApi:
    """The REST calls of this script and of expire_claims.py, through the `gh` CLI."""

    def _run(self, path: str, *flags: str) -> str:
        done = subprocess.run(["gh", "api", *flags, path], capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(f"gh api {path}: {done.stderr.strip()}")
        return done.stdout

    def get(self, path: str) -> dict:
        return json.loads(self._run(path))

    def get_all(self, path: str) -> list:
        # --slurp: one array of the pages, so a long list is not cut at page 1.
        return [item for page in json.loads(self._run(path, "--paginate", "--slurp")) for item in page]

    def post(self, path: str, body: str) -> None:
        self._run(path, "-f", f"body={body}")

    def delete(self, path: str) -> None:
        self._run(path, "-X", "DELETE")


def mergeable(api, repo: str, number: int, sleep) -> dict:
    """The pull request as GitHub reports it, once `mergeable` is known (or after the last read)."""
    pull = api.get(f"repos/{repo}/pulls/{number}")
    for _ in range(READS - 1):
        if pull["mergeable"] is not None:
            break
        sleep(PAUSE_SECONDS)
        pull = api.get(f"repos/{repo}/pulls/{number}")
    return pull


@dataclass
class Outcome:
    checked: int = 0
    commented: list[int] = field(default_factory=list)
    unknown: list[int] = field(default_factory=list)  # mergeable still null after both passes
    failed: list[int] = field(default_factory=list)  # a REST call failed


def comment_if_conflict(api, repo: str, pull: dict, outcome: Outcome) -> None:
    number = pull["number"]
    # Only an answer of false is a conflict: a wrong comment costs more than a late one.
    if pull["mergeable"] is not False:
        return
    # One comment per branch head: a push to main that leaves the same
    # conflict in place must not comment again.
    marker = MARKER.format(sha=pull["head"]["sha"])
    if any(marker in comment["body"] for comment in api.get_all(f"repos/{repo}/issues/{number}/comments?per_page=100")):
        return
    api.post(f"repos/{repo}/issues/{number}/comments", COMMENT.format(sha=pull["head"]["sha"]))
    outcome.commented.append(number)


def comment_on_conflicts(api, repo: str, sleep=time.sleep) -> Outcome:
    outcome = Outcome()
    # base=main: the comment tells the session to merge main, which does not
    # help a pull request into another branch.
    numbers = [item["number"] for item in api.get_all(f"repos/{repo}/pulls?state=open&base=main&per_page=100")]
    outcome.checked = len(numbers)
    # The second pass reads again the pull requests that were still unknown:
    # GitHub had the time of the first pass to compute them.
    for _ in range(2):
        unknown = []
        for number in numbers:
            # One failed call (a locked conversation, a pull request closed
            # meanwhile) must not leave the other pull requests without a comment.
            try:
                pull = mergeable(api, repo, number, sleep)
                if pull["mergeable"] is None:
                    unknown.append(number)
                else:
                    comment_if_conflict(api, repo, pull, outcome)
            except RuntimeError as error:
                print(f"#{number}: {error}", file=sys.stderr)
                outcome.failed.append(number)
        numbers = unknown
    outcome.unknown = numbers
    return outcome


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    outcome = comment_on_conflicts(GhApi(), argv[1])
    print(f"checked {outcome.checked} open pull requests into main")
    for number in outcome.commented:
        print(f"commented on #{number}")
    if outcome.unknown:
        # A GitHub Actions annotation: the run summary shows it.
        print(f"::warning::mergeable still unknown, no comment: {' '.join(f'#{n}' for n in outcome.unknown)}")
    return 1 if outcome.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
