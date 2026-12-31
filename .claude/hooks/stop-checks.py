"""Stop hook (Claude Code, Antigravity and Mistral Vibe): run ruff and the layer test when Python files changed.

Claude Code: exit code 2 sends stderr back once (`stop_hook_active` ends the second stop).
Antigravity (`hookEventName == "Stop"`): exit code 0 with `{"decision": "continue", "reason": ...}`
on stdout sends errors back once (`continuationActive` or a non-NO_TOOL_CALL stop ends the turn).
Mistral Vibe (`hook_event_name == "post_agent"`, `.vibe/hooks.toml`): exit code 0 with
`{"decision": "deny", "reason": ...}` on stdout asks for a retry with the errors (Vibe caps
retries at 3 per turn); a clean run exits 0 with empty stdout, or with a `system_message` when
ruff is missing.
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
    payload = json.load(sys.stdin.buffer)
    is_antigravity = payload.get("hookEventName") == "Stop"
    is_vibe = payload.get("hook_event_name") == "post_agent"
    if is_vibe:
        if not python_changed():
            return 0
    elif is_antigravity:
        if (
            payload.get("continuationActive")
            or payload.get("terminationReason", "NO_TOOL_CALL") != "NO_TOOL_CALL"
            or not python_changed()
        ):
            print("{}")
            return 0
    elif payload.get("stop_hook_active") or not python_changed():
        return 0
    # `python -m ruff` exits with 1 for a lint error and for a missing package, so look first.
    has_ruff = importlib.util.find_spec("ruff") is not None
    checks = [("-m", "unittest", "discover", "-s", "tests", "-p", "test_layers.py")]
    if has_ruff:
        checks.insert(0, ("-m", "ruff", "check", "."))
    failed = [done for done in (run(sys.executable, *check) for check in checks) if done.returncode]
    if failed:
        errors = [done.stdout + done.stderr for done in failed]
        message = "\n".join([*errors, *([] if has_ruff else [NO_RUFF])])
        if is_vibe:
            print(json.dumps({"decision": "deny", "reason": message}))
            return 0
        if is_antigravity:
            print(json.dumps({"decision": "continue", "reason": message}))
            return 0
        print(message, file=sys.stderr)
        return 2
    if is_antigravity:
        print("{}")
    elif not has_ruff:
        print(json.dumps({"system_message" if is_vibe else "systemMessage": NO_RUFF}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
