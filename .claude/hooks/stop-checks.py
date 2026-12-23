"""Claude Code Stop hook: run ruff and the layer test when Python files changed.

Exit code 2 sends stderr back to Claude, which then fixes the errors. It does so
once: on the next stop `stop_hook_active` is true and the turn ends.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON_FILES = ("--", "*.py", ":(exclude)legacy")
NO_RUFF = "Stop hook: ruff is not installed, so the lint check did not run (python -m pip install -r requirements-dev.txt)."


def run(*command):
    return subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")


def python_changed():
    """True when a Python file differs from the merge base with origin/main; also when git cannot tell."""

    try:
        base = run("git", "merge-base", "HEAD", "origin/main")
    except OSError:  # git is not on PATH
        return True
    if base.returncode:
        return True
    diff = run("git", "diff", "--name-only", base.stdout.strip(), *PYTHON_FILES)
    new = run("git", "ls-files", "--others", "--exclude-standard", *PYTHON_FILES)
    return bool(diff.returncode or new.returncode or diff.stdout or new.stdout)


def main():
    # Bytes: the input is UTF-8, and sys.stdin on Windows decodes with the locale code page.
    if json.load(sys.stdin.buffer).get("stop_hook_active") or not python_changed():
        return 0
    # `python -m ruff` exits with 1 for a lint error and for a missing package, so look first.
    has_ruff = importlib.util.find_spec("ruff") is not None
    checks = [("-m", "unittest", "discover", "-s", "tests", "-p", "test_layers.py")]
    if has_ruff:
        checks.insert(0, ("-m", "ruff", "check", "."))
    failed = [done for done in (run(sys.executable, *check) for check in checks) if done.returncode]
    if failed:
        errors = [done.stdout + done.stderr for done in failed]
        print(*errors, *([] if has_ruff else [NO_RUFF]), sep="\n", file=sys.stderr)
        return 2
    if not has_ruff:
        print(json.dumps({"systemMessage": NO_RUFF}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
