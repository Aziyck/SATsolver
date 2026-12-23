"""Remove the `in progress` label from items that no session works on any more.

A session claims an item with that label and a comment ("Claims" in
docs/plans/README.md). A session that died never removes it, and every other
session then skips the item (#673). The workflow
.github/workflows/expire-claims.yml runs this every 6 hours. A closed issue
loses the label at once. An open one loses it, with a comment, when for
LIMIT nobody claimed it and nobody pushed a commit to the claim's branch, and
no open pull request comes from that branch or fixes the item.

    python scripts/expire_claims.py OWNER/REPO
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
import sys
from urllib.parse import quote

from check_pull_request import FIXES
from conflicting_pull_requests import GhApi

LIMIT = timedelta(days=2)
LABEL = "in progress"
CLAIM = re.compile(r"Working on this:.*\bbranch `([^`\s]+)`")
# The repository is public: a stranger's comment is no claim, and a stranger's
# pull request does not hold an item.
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
COMMENT = """\
This claim expired: no new claim, pushed commit or open pull request for {hours:g} hours. \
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


def newest_claim(api, repo: str, number: int) -> tuple[datetime | None, str | None]:
    """When the item was last claimed since it was last closed, and the branch that the claim names."""
    issue = f"repos/{repo}/issues/{number}"
    events = api.get_all(f"{issue}/events?per_page=100")
    closed = [when(event["created_at"]) for event in events if event["event"] == "closed"]
    # The label counts too: its comment comes a moment later, or never.
    claims = [
        (when(event["created_at"]), "")
        for event in events
        if event["event"] == "labeled" and event["label"]["name"] == LABEL
    ]
    claims += [
        (when(comment["created_at"]), match[1])
        for comment in api.get_all(f"{issue}/comments?per_page=100")
        if comment["author_association"] in TRUSTED and (match := CLAIM.search(comment["body"]))
    ]
    claims = sorted(claim for claim in claims if not closed or claim[0] > max(closed))
    if not claims:
        return None, None
    return claims[-1][0], next((branch for _, branch in reversed(claims) if branch), None)


def reason_to_keep(api, repo: str, number: int, claimed: datetime, branch: str | None, now: datetime) -> str:
    """Why the claim is alive, or an empty string."""
    if now - claimed <= LIMIT:
        return f"claimed {claimed:%Y-%m-%d %H:%M}"
    default_branch = api.get(f"repos/{repo}")["default_branch"]
    # Everybody commits to the default branch, so its commits say nothing about this claim.
    if branch and branch != default_branch:
        commit = last_commit(api, repo, branch)
        if commit and now - commit <= LIMIT:
            return f"commit on {branch} {commit:%Y-%m-%d %H:%M}"
    for pull in api.get_all(f"repos/{repo}/pulls?state=open&per_page=100"):
        # A session can claim before it makes its branch: the body names the item too.
        if pull["author_association"] in TRUSTED and (
            pull["head"]["ref"] == branch or str(number) in FIXES.findall(pull["body"] or "")
        ):
            return f"open pull request from {pull['head']['ref']}"
    return ""


def remove_label(api, path: str) -> bool:
    try:
        api.delete(f"{path}/labels/{quote(LABEL)}")
    except RuntimeError as error:
        if "HTTP 404" in str(error):
            return False  # the session released the item meanwhile
        raise
    return True


def check(api, repo: str, issue: dict, now: datetime) -> str:
    """Handle one issue that has the label, and say what was done."""
    number = issue["number"]
    path = f"repos/{repo}/issues/{number}"
    if issue["state"] == "closed":
        remove_label(api, path)
        return "removed, the issue is closed"
    claimed, branch = newest_claim(api, repo, number)
    if claimed is None:
        remove_label(api, path)
        return "removed, no claim since the issue was opened"
    if reason := reason_to_keep(api, repo, number, claimed, branch, now):
        return f"kept, {reason}"
    # A session can claim the item during the reads above.
    if newest_claim(api, repo, number) != (claimed, branch):
        return "kept, claimed during this check"
    if not remove_label(api, path):
        return "already released"
    # The label goes first: a comment that fails is lost, but never repeated every 6 hours.
    print(f"#{number}: removed, the claim expired")
    hours = LIMIT.total_seconds() / 3600
    api.post(f"{path}/comments", COMMENT.format(hours=hours, branch=f"`{branch}`" if branch else "none named"))
    return "commented"


def expire_claims(api, repo: str, now: datetime) -> list[int]:
    """Returns the numbers of the issues with a failed call."""
    issues = [
        issue
        for issue in api.get_all(f"repos/{repo}/issues?state=all&per_page=100")
        if "pull_request" not in issue and any(label["name"] == LABEL for label in issue["labels"])
    ]
    failed = []
    for issue in issues:
        number = issue["number"]
        # One failed call must not leave the other claims unchecked.
        try:
            print(f"#{number}: {check(api, repo, issue, now)}")
        except RuntimeError as error:
            print(f"#{number}: {error}", file=sys.stderr)
            failed.append(number)
    print(f"checked {len(issues)} issues with the label `{LABEL}`")
    return failed


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    return 1 if expire_claims(GhApi(), argv[1], datetime.now(timezone.utc)) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
