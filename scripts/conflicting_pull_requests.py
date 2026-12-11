"""Comment on each open pull request that has a merge conflict with its base.

GitHub sends no event when a pull request becomes unmergeable, so a session
that watches the pull request never wakes (#488). A comment is an event it
does receive. The workflow .github/workflows/pr-conflicts.yml runs this after
each push to `main`.

    python scripts/conflicting_pull_requests.py OWNER/REPO
"""

from __future__ import annotations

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
    """The three REST calls the script needs, through the `gh` CLI."""

    def _run(self, *args: str) -> str:
        return subprocess.run(["gh", "api", *args], check=True, capture_output=True, text=True).stdout

    def get(self, path: str) -> dict:
        return json.loads(self._run(path))

    def get_all(self, path: str) -> list:
        # --slurp: one array of the pages, so a long list is not cut at page 1.
        return [item for page in json.loads(self._run("--paginate", "--slurp", path)) for item in page]

    def post(self, path: str, body: str) -> None:
        self._run(path, "-f", f"body={body}")


def mergeable(api, repo: str, number: int, sleep) -> dict:
    """The pull request as GitHub reports it, once `mergeable` is known (or after the last read)."""
    pull = api.get(f"repos/{repo}/pulls/{number}")
    for _ in range(READS - 1):
        if pull["mergeable"] is not None:
            break
        sleep(PAUSE_SECONDS)
        pull = api.get(f"repos/{repo}/pulls/{number}")
    return pull


def comment_on_conflicts(api, repo: str, sleep=time.sleep) -> list[int]:
    """Return the numbers of the pull requests that got a comment."""
    commented = []
    for item in api.get_all(f"repos/{repo}/pulls?state=open&per_page=100"):
        number = item["number"]
        pull = mergeable(api, repo, number, sleep)
        # Only an answer of false is a conflict. null (still unknown) is left
        # for the next push to main: a wrong comment costs more than a late one.
        if pull["mergeable"] is not False:
            continue
        # One comment per branch head: a push to main that leaves the same
        # conflict in place must not comment again.
        marker = MARKER.format(sha=pull["head"]["sha"])
        if any(marker in comment["body"] for comment in api.get_all(f"repos/{repo}/issues/{number}/comments?per_page=100")):
            continue
        api.post(f"repos/{repo}/issues/{number}/comments", COMMENT.format(sha=pull["head"]["sha"]))
        commented.append(number)
    return commented


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    for number in comment_on_conflicts(GhApi(), argv[1]):
        print(f"commented on #{number}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
