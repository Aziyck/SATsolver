"""Print the accepted plans whose issues are not made yet, one name per line.

A plan is accepted and without issues when its header says
`- **Issues:** none yet` (.claude/skills/write-plan/DESIGN-DOC-FORMAT.md).
The workflow .github/workflows/plan-issues.yml starts Claude only when this
prints a name, so a push that leaves nothing to do costs no tokens.

    python scripts/plans_without_issues.py [docs/plans]
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

HEADER_LINE = "- **Issues:** none yet"
# The names reach a shell script and Claude's prompt in the workflow, so a
# file name that could be read as code stops the run instead.
SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")


def plans_without_issues(folder: Path) -> list[str]:
    names = []
    for path in sorted(folder.glob("*.md")):  # not done/: those are finished
        if path.name == "README.md":
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        # The header is the bullet list before the first section heading; a
        # plan may quote the line in its text without being in that state.
        header = []
        for line in lines[1:]:
            if line.startswith("## "):
                break
            header.append(line.strip())
        if HEADER_LINE in header:
            if not SAFE_NAME.fullmatch(path.stem):
                raise ValueError(f"plan file name {path.name!r} is not lowercase letters, digits and dashes")
            names.append(path.stem)
    return names


def main(argv: list[str]) -> int:
    folder = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent / "docs" / "plans"
    for name in plans_without_issues(folder):
        print(name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
