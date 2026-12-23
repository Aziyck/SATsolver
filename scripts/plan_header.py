"""Write the number of a plan's parent issue into the plan's header.

The step after Claude in .github/workflows/plan-issues.yml. Claude makes the
issues of an accepted plan and cannot push. This script then changes the
plan's line `- **Issues:** none yet` to `- **Issues:** #N`, and the workflow
pushes that one file with a key that Claude's job never gets.

It prints N, or it changes nothing and exits with 1. A half-finished set of
issues is refused: the tasks that block the closing task must be exactly the
other tasks of the parent (.claude/skills/to-issues/SKILL.md, step 2). It cannot
see a missing link between two other tasks; for that, the workflow needs the
file that Claude writes as its last step.

    python scripts/plan_header.py OWNER/REPO PLAN
"""

from __future__ import annotations

from pathlib import Path
import sys

from conflicting_pull_requests import GhApi
from plans_without_issues import HEADER_LINE, plans_without_issues

PLANS = Path(__file__).resolve().parent.parent / "docs" / "plans"


def parent_issue(api, repo: str, name: str) -> int:
    # The repository is public: anyone can open an issue with this title, but
    # only a collaborator or the workflow can give it the `plan` label.
    found = [
        issue["number"]
        for issue in api.get_all(f"repos/{repo}/issues?state=open&per_page=100")
        if issue["title"] == f"Plan: {name}"
        and "pull_request" not in issue
        and any(label["name"] == "plan" for label in issue["labels"])
    ]
    if not found:
        raise ValueError(f"no open issue `Plan: {name}` with the label `plan`")
    if len(found) > 1:
        raise ValueError(f"more than one issue `Plan: {name}`: {', '.join(f'#{number}' for number in found)}")
    return found[0]


def check_finished(api, repo: str, parent: int) -> None:
    tasks = api.get_all(f"repos/{repo}/issues/{parent}/sub_issues?per_page=100")
    closing = [task["number"] for task in tasks if task["title"].endswith("Close the plan")]
    if len(closing) != 1:
        raise ValueError(f"#{parent} has {len(closing)} tasks `Close the plan`, not 1")
    blockers = api.get_all(f"repos/{repo}/issues/{closing[0]}/dependencies/blocked_by?per_page=100")
    others = {task["number"] for task in tasks} - {closing[0]}
    if not others:
        raise ValueError(f"#{parent} has no other task than `Close the plan`")
    # In one set only: a task that does not block the closing task, or one that is not linked to the parent.
    if wrong := others ^ {blocker["number"] for blocker in blockers}:
        numbers = ", ".join(f"#{number}" for number in sorted(wrong))
        raise ValueError(f"the tasks of #{parent} and the blockers of #{closing[0]} differ: {numbers}")


def set_header(api, repo: str, name: str, folder: Path = PLANS) -> int:
    """Change the header line of one plan and return the parent's number; ValueError changes nothing."""
    # A name from this list is also a safe file name.
    if name not in plans_without_issues(folder):
        raise ValueError(f"no plan {name!r} whose header says `{HEADER_LINE}`")
    parent = parent_issue(api, repo, name)
    check_finished(api, repo, parent)
    path = folder / f"{name}.md"
    # Bytes, so that the line endings stay as they are.
    lines = path.read_bytes().decode("utf-8").splitlines(keepends=True)
    # The first such line is the one in the header: the text comes after it.
    at = next(i for i, line in enumerate(lines) if line.strip() == HEADER_LINE)
    lines[at] = lines[at].replace("none yet", f"#{parent}")
    path.write_bytes("".join(lines).encode("utf-8"))
    return parent


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        print(set_header(GhApi(), argv[1], argv[2]))
    except (ValueError, RuntimeError) as error:
        print(f"::error::{argv[2]}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
