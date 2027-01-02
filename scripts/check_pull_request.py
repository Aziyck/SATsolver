"""Check a pull request's title and body (.github/workflows/pr-check.yml).

Three rules. This is their one description; the skills and GLOSSARY.md point here:

1. A pull request that changes what a user sees needs a `## Screenshots`
   section with a Before image and an After image. A change is visible when
   it touches a non-test `.tsx` or `.css` file under `frontend/src/`, or any
   non-test file under `frontend/src/processes/` (its narration text is in
   `.ts` files). Plain `.ts` logic elsewhere does not count. A line
   `No visible change: <reason>` in the section, with a reason, stands in
   for the images; the check prints the reason.
2. When the issue in the first `Fixes #N` line has a title that starts with
   an ID (`A4.`, `PLP-3.`), the pull request title starts with `<ID> (#N):`.
3. GitHub closes an issue when a closing word (`close`, `fix`, `resolve` and
   their forms, with or without a colon) precedes its number (`#N`), an
   `owner/repo#N` reference or a full issue URL, also inside a sentence. This
   holds for the pull request body and for the commit messages that reach the
   default branch. The check rejects such a line unless it starts with
   `Fixes #N`, and its message names the line.

    PR_TITLE=... PR_BODY=... python scripts/check_pull_request.py <changed-files.txt> [commit-messages.txt]

The file holds one changed path per line; the workflow leaves out deleted
files, because a deletion that changes a page also edits the file that used it. The optional second file holds the
commit messages of the pull request one after another; only rule 3 applies to them. The script asks `gh api` for the
issue title, so it needs GH_TOKEN.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Callable

FIXES = re.compile(r"^\s*fixes\s+#(\d+)", re.IGNORECASE | re.MULTILINE)
# GitHub treats these words as closing keywords, also inside a sentence and
# with a colon between the word and the reference (#966). The reference is
# `#N`, `owner/repo#N` or the full issue URL (#975).
CLOSING_WORD = re.compile(
    r"\b(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?)\b[ \t]*:?[ \t]*"
    r"(?:#\d+|[\w.-]+/[\w.-]+#\d+|https?://github\.com/[\w.-]+/[\w.-]+/issues/\d+)",
    re.IGNORECASE,
)
# The one allowed form: a line that starts with `Fixes #N`.
LINE_FIXES = re.compile(r"[ \t]*fixes[ \t]+#\d+", re.IGNORECASE)
ISSUE_ID = re.compile(r"([A-Z]+-?\d+)\. ")
IMAGE = re.compile(r"!\[|<img\b", re.IGNORECASE)
# A line that starts with the words (after an optional list marker); the reason is the rest of the line.
NO_CHANGE = re.compile(r"^\s*(?:[-*]\s+)?no visible change:[ \t]*(\S.*?)\s*$", re.IGNORECASE | re.MULTILINE)


def is_test(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    return ".test." in name or path.startswith("frontend/src/test/")


def changes_what_a_user_sees(path: str) -> bool:
    if not path.startswith("frontend/src/") or is_test(path):
        return False
    return path.endswith((".tsx", ".css")) or path.startswith("frontend/src/processes/")


def screenshots_section(body: str) -> str | None:
    """The text under `## Screenshots`, up to the next `## ` heading."""
    lines = body.splitlines()
    for start, line in enumerate(lines):
        if line.lower().startswith("## screenshots"):
            end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
            return "\n".join(lines[start + 1 : end])
    return None


def has_before_and_after(section: str) -> bool:
    text = section.lower()
    return "before" in text and "after" in text and len(IMAGE.findall(section)) >= 2


def no_visible_change_reason(section: str) -> str | None:
    found = NO_CHANGE.search(section)
    # The placeholder `<reason>` copied from the docs is no reason.
    return found.group(1) if found and not re.fullmatch(r"<[^>]*>", found.group(1)) else None


def closing_word_lines(body: str) -> list[str]:
    """The lines where a closing word precedes an issue reference outside a leading `Fixes #N`."""
    lines = []
    for line in body.splitlines():
        allowed = LINE_FIXES.match(line)
        for match in CLOSING_WORD.finditer(line):
            if allowed and match.end() <= allowed.end():
                continue
            lines.append(line)
            break
    return lines


def check(title: str, body: str | None, files: list[str], issue_title: Callable[[int], str], commits: str = "") -> list[str]:
    """Return one message per broken rule; an empty list means the pull request passes."""
    body = body or ""
    commits = commits or ""
    problems = []
    if any(changes_what_a_user_sees(path) for path in files):
        section = screenshots_section(body)
        if section is None or not (has_before_and_after(section) or no_visible_change_reason(section)):
            problems.append(
                "The diff changes what a user sees (a non-test .tsx or .css file under frontend/src/, or "
                "a file under frontend/src/processes/). Add a `## Screenshots` section with a Before image "
                "and an After image, or the line `No visible change: <reason>` with a reason. "
                "`## Known gaps` is not a place to skip them."
            )
    fixes = FIXES.search(body)
    if fixes:
        number = int(fixes.group(1))
        found = ISSUE_ID.match(issue_title(number))
        if found and not title.startswith(f"{found.group(1)} (#{number}):"):
            problems.append(f"Issue #{number} starts with the ID {found.group(1)}. Start the title with `{found.group(1)} (#{number}):`.")
    for line in closing_word_lines(body):
        problems.append(closing_word_problem(line, "the pull request body", "when the pull request merges"))
    for line in closing_word_lines(commits):
        problems.append(closing_word_problem(line, "a commit message", "when the commit reaches the default branch"))
    return problems


def closing_word_problem(line: str, where: str, when: str) -> str:
    return (
        f"A closing word (close, fix, resolve and their forms) before an issue reference (`#N`, `owner/repo#N` "
        f"or an issue URL) in {where} closes that issue {when}, also inside a sentence and with a colon. "
        "Put `Fixes #N` alone at the start of a line, or another word between the closing word and the reference. "
        f"Line: `{line.strip()}`"
    )


class IssueLookupError(Exception):
    pass


def gh_issue_title(number: int) -> str:
    out = subprocess.run(
        ["gh", "api", f"repos/{{owner}}/{{repo}}/issues/{number}", "--jq", ".title"],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        raise IssueLookupError(f"Cannot read issue #{number} named in `Fixes #{number}`: {out.stderr.strip()}")
    return out.stdout.strip()


def main(argv: list[str]) -> int:
    files = Path(argv[1]).read_text(encoding="utf-8").splitlines()
    commits = Path(argv[2]).read_text(encoding="utf-8") if len(argv) > 2 else ""
    try:
        problems = check(os.environ["PR_TITLE"], os.environ.get("PR_BODY"), files, gh_issue_title, commits)
    except IssueLookupError as error:
        problems = [str(error)]
    section = screenshots_section(os.environ.get("PR_BODY") or "")
    reason = no_visible_change_reason(section) if section is not None else None
    if reason and not has_before_and_after(section):
        print(f"::notice::No visible change: {reason}")
    for problem in problems:
        print(f"::error::{problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
