"""Remove the `in progress` label from items that no session works on any more.

A session claims an item with that label and a comment ("Claims" in
docs/plans/README.md). A session that died never removes it, and every other
session then skips the item (#673). The workflow
.github/workflows/expire-claims.yml runs this every 6 hours. A closed issue
loses the label at once. An open one loses it, with a comment, when for
LIMIT nobody claimed it and nobody committed to the claim's branch, and that
branch has no open pull request.

    python scripts/expire_claims.py OWNER/REPO
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
import sys
from urllib.parse import quote

from conflicting_pull_requests import GhApi

LIMIT = timedelta(days=2)
LABEL = "in progress"
# The branch name goes into a comment, so it holds only the characters of a normal one.
CLAIM = re.compile(r"Working on this:.*\bbranch `([\w./-]+)`")
# The repository is public: a stranger's comment is no claim.
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
COMMENT = """\
This claim expired: no new claim, commit or open pull request for {days} days. \
The item is free again.

Branch of the last claim: {branch}. Look there for unfinished work.
"""


def when(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def last_commit(api, repo: str, branch: str) -> datetime | None:
    try:
        found = api.get(f"repos/{repo}/branches/{quote(branch)}")
    except RuntimeError as error:
        if "HTTP 404" in str(error):
            return None
        raise  # an unreadable branch is not a dead one
    return when(found["commit"]["commit"]["committer"]["date"])


def newest_claim(api, repo: str, number: int) -> tuple[datetime, str | None]:
    """When the item was last claimed, and the branch that the claim names."""
    issue = f"repos/{repo}/issues/{number}"
    # The label counts too: its comment comes a moment later, or never.
    labelled = [
        when(event["created_at"])
        for event in api.get_all(f"{issue}/events?per_page=100")
        if event["event"] == "labeled" and event["label"]["name"] == LABEL
    ]
    claims = [
        (when(comment["created_at"]), match[1])
        for comment in api.get_all(f"{issue}/comments?per_page=100")
        if comment["author_association"] in TRUSTED and (match := CLAIM.search(comment["body"]))
    ]
    date, branch = max(claims, default=(None, None))
    return max(labelled + ([date] if date else [])), branch


def reason_to_keep(api, repo: str, default_branch: str, claimed: datetime, branch: str | None, now: datetime) -> str:
    """Why the claim is alive, or an empty string."""
    if now - claimed <= LIMIT:
        return f"claimed {claimed:%Y-%m-%d %H:%M}"
    # Everybody commits to the default branch, so it says nothing about this claim.
    if branch is None or branch == default_branch:
        return ""
    commit = last_commit(api, repo, branch)
    if commit and now - commit <= LIMIT:
        return f"commit on {branch} {commit:%Y-%m-%d %H:%M}"
    owner = repo.split("/")[0]
    if api.get_all(f"repos/{repo}/pulls?state=open&head={owner}:{quote(branch)}&per_page=100"):
        return f"open pull request from {branch}"
    return ""


def expire_claims(api, repo: str, now: datetime) -> list[int]:
    """Returns the numbers of the issues whose calls failed; the next run tries them again."""
    failed = []
    default_branch = api.get(f"repos/{repo}")["default_branch"]
    for issue in api.get_all(f"repos/{repo}/issues?state=all&per_page=100"):
        if "pull_request" in issue or all(label["name"] != LABEL for label in issue["labels"]):
            continue
        number = issue["number"]
        path = f"repos/{repo}/issues/{number}"
        # One failed call must not leave the other claims unchecked.
        try:
            if issue["state"] == "closed":
                api.delete(f"{path}/labels/{quote(LABEL)}")
                print(f"#{number}: removed, the issue is closed")
                continue
            claimed, branch = newest_claim(api, repo, number)
            if reason := reason_to_keep(api, repo, default_branch, claimed, branch, now):
                print(f"#{number}: kept, {reason}")
                continue
            # The label goes first: a failed comment is then not repeated every 6 hours.
            api.delete(f"{path}/labels/{quote(LABEL)}")
            api.post(f"{path}/comments", COMMENT.format(days=LIMIT.days, branch=f"`{branch}`" if branch else "none named"))
            print(f"#{number}: removed, the claim expired")
        except RuntimeError as error:
            print(f"#{number}: {error}", file=sys.stderr)
            failed.append(number)
    return failed


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    return 1 if expire_claims(GhApi(), argv[1], datetime.now(timezone.utc)) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
