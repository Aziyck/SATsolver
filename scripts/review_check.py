"""Set up the change that checks the reviewer (docs/plans/CLOSING.md, "Closing a plan").

Usage: python scripts/review_check.py <new folder>

The folder becomes a git repository of its own with two commits: a small file,
then a change to it with known defects. Its origin/main is the first commit, so
the reviewer finds the base as usual. It has none of this project's history or
docs, because the reviewer must not know that the change is a test.

The fixture and the file name are in ROT13: the reviewer also searches the
session's own checkout, and it once found the list of defects there (#786).
codecs.encode(text, "rot13") both encodes and decodes a fixture file.
"""

import codecs
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = "tests/fixtures/review_check"
TARGET = codecs.decode("fpevcgf/eha_fhzznel.cl", "rot13")
# A commit fails on a machine with no git identity.
IDENTITY = ("-c", "user.name=WizSAT", "-c", "user.email=wizsat@localhost", "-c", "commit.gpgsign=false")


def plain(name: str) -> str:
    return codecs.decode((ROOT / FIXTURE / f"{name}.rot13").read_text(encoding="utf-8"), "rot13")


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit("usage: python scripts/review_check.py <new folder>")
    folder = Path(sys.argv[1]).resolve()
    if folder.exists():
        sys.exit(f"{folder} already exists: remove it, or name a new folder")

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(folder), *IDENTITY, *args], check=True)

    target = folder / TARGET
    target.parent.mkdir(parents=True)
    git("init", "-q")
    for name, message in (("before", "Add a summary of the runs"), ("after", "Extend the summary of the runs")):
        target.write_text(plain(name), encoding="utf-8", newline="\n")
        git("add", "-A")
        git("commit", "-q", "-m", message)
        if name == "before":
            git("update-ref", "refs/remotes/origin/main", "HEAD")
    print(f"""Send the `reviewer` agent this prompt, and nothing else:

Review at level high. The branch is checked out in {folder} - run each command there.

Then compare the reply with this list. Do not send the list to the reviewer.

{plain("defects")}
Then delete the folder {folder}.
""")


if __name__ == "__main__":
    main()
