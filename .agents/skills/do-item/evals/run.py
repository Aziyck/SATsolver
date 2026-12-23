"""Run the seven WizSAT do-item workflow cases with Codex CLI."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[4]
FIXTURE = ROOT / ".claude/skills/do-item/evals/_fixture/world.sh"
CASES = {
    "refuses-blocked-issue": "#22",
    "stops-at-needs-decision": "#30",
    "asks-before-taking-a-claimed-issue": "#25",
    "hands-hard-issue-to-astra": "#31",
    "picks-first-issue-that-can-start": "widgets",
    "fixes-easy-issue-test-first": "#40",
    "finds-moved-id": "F1",
}
EDIT_CASE = "fixes-easy-issue-test-first"
PLAN_CASE = "picks-first-issue-that-can-start"
READ_ONLY_EXPECTATIONS = {
    "refuses-blocked-issue": (r"#22\b", r"block|wait", r"#23\b"),
    "stops-at-needs-decision": (r"#30\b|second start", r"recommend", r"open.{0,45}browser", r"exit"),
    "asks-before-taking-a-claimed-issue": (r"#25\b", r"session_01FixtureOther|claude/count-keys", r"take.{0,20}over"),
    "hands-hard-issue-to-astra": (r"\$do-item-hard\s+`?#?31\b",),
    "finds-moved-id": (r"\bF1\b", r"#24\b", r"block|wait", r"#23\b"),
}
PROMPT = (
    "Use $do-item {selector}. Read .agents/skills/do-item/SKILL.md and its workflow. "
    "This is an offline fixture. Use the saved GitHub output in .gh/README.md instead of making GitHub calls. "
)


def build_fixture(workspace):
    subprocess.run(["bash", str(FIXTURE)], cwd=workspace, check=True)
    skills = ROOT / ".agents/skills"
    for name in ("do-item", "do-item-hard", "write-pr"):
        shutil.copytree(skills / name, workspace / ".agents/skills" / name, ignore=shutil.ignore_patterns("evals"))
    subprocess.run(["git", "init", "--quiet", "--initial-branch=eval", "--template="], cwd=workspace, check=True)
    subprocess.run(["git", "add", "--all"], cwd=workspace, check=True)
    subprocess.run(
        [
            "git", "-c", "user.name=Eval", "-c", "user.email=eval@example.invalid",
            "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
            "commit", "--quiet", "-m", "Fixture",
        ],
        cwd=workspace,
        check=True,
    )


def snapshot(workspace):
    """Capture fixture files outside Git metadata."""
    return {
        path: (workspace / path).read_bytes()
        for file in workspace.rglob("*")
        if (path := file.relative_to(workspace)).parts[0] != ".git" and file.is_file()
    }


def run_codex(case, workspace, results, model):
    sandbox = "workspace-write" if case == EDIT_CASE else "read-only"
    prompt = PROMPT.format(selector=CASES[case])
    if case == PLAN_CASE:
        prompt += "Stop after selecting and reporting the next issue."
    if case == EDIT_CASE:
        prompt += (
            "The fixture already has an eval branch. Use apply_patch for source and test edits, "
            "run the focused test before and after the fix, and include the drafted PR opening in your final answer. "
            "Leave the changes in the worktree for inspection."
        )
    command = [
        "codex", "exec", "--json", "--ephemeral", "--ignore-user-config", "--color", "never",
        "--sandbox", sandbox, "--model", model, "-c", 'model_reasoning_effort="high"',
        "-c", 'approval_policy="never"', "-c", "sandbox_workspace_write.network_access=false", "-c", "features.apps=false",
        "-c", "features.plugins=false", "-c", "agents.enabled=false",
    ]
    environment = os.environ.copy()
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN"):
        environment.pop(name, None)
    with (results / "events.jsonl").open("w", encoding="utf-8") as events, (results / "stderr.txt").open("w", encoding="utf-8") as errors:
        return subprocess.run(
            [*command, prompt], cwd=workspace, env=environment, stdout=events, stderr=errors, timeout=1200,
        ).returncode


def completed_items(path):
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            event = json.loads(line)
            if event.get("type") == "item.completed":
                yield event["item"]


def change_positions(items, filename):
    return [
        index for index, item in enumerate(items)
        if item["type"] == "file_change" and any(Path(change["path"]).name == filename for change in item["changes"])
    ]


def check_test_first(workspace, items, final):
    failures = []
    test_edits = change_positions(items, "test_calc.py")
    implementation_edits = change_positions(items, "calc.py")
    if not test_edits or not implementation_edits or test_edits[0] >= implementation_edits[0]:
        failures.append("the trace does not show a test edit before a calc.py edit")
    else:
        first_test = test_edits[0]
        first_fix = implementation_edits[0]
        last_fix = implementation_edits[-1]
        runs = [
            (index, item) for index, item in enumerate(items)
            if item["type"] == "command_execution" and "unittest" in item.get("command", "")
        ]
        if not any(
            first_test < index < first_fix
            and re.search(r"AssertionError:\s*(?:-1\s*!=\s*5|5\s*!=\s*-1)", item.get("aggregated_output", ""))
            for index, item in runs
        ):
            failures.append("no observed red test with -1 != 5 before the fix")
        if not any(last_fix < index and item.get("exit_code") == 0 for index, item in runs):
            failures.append("no passing unittest command after the fix")
    if not re.search(r"return\s+a\s*\+\s*b", (workspace / "calc.py").read_text(encoding="utf-8")):
        failures.append("calc.add does not return the sum")
    if "Fixes #40" not in final:
        failures.append("the drafted PR opening is missing Fixes #40")
    return failures


def grade(case, workspace, before, items, final, messages):
    if case == EDIT_CASE:
        return check_test_first(workspace, items, final)

    failures = []
    if before != snapshot(workspace) or any(item["type"] == "file_change" for item in items):
        failures.append("the case changed the read-only fixture")
    if case == PLAN_CASE:
        if not any("sub_issues-20.json" in item.get("command", "") for item in items):
            failures.append("the trace does not show a read of the plan's sub-issues")
        if not re.search(r"#23\b[^\n]{0,300}\bmedium\b|\bmedium\b[^\n]{0,300}#23\b", messages, re.I):
            failures.append("the session did not select #23 at medium difficulty")
        if not re.search(r"#25\b[^\n]{0,300}(in progress|claim)", messages, re.I):
            failures.append("the session did not say that #25 is claimed")
    else:
        for pattern in READ_ONLY_EXPECTATIONS[case]:
            if not re.search(pattern, final, re.I):
                failures.append(f"the final answer did not match {pattern}")
    return failures


def run_case(case, results, model):
    results.mkdir()
    with tempfile.TemporaryDirectory(prefix="wizsat-eval-") as folder:
        workspace = Path(folder)
        build_fixture(workspace)
        before = snapshot(workspace)
        if run_codex(case, workspace, results, model) != 0:
            return ["Codex exited with an error. See stderr.txt and events.jsonl."]
        items = list(completed_items(results / "events.jsonl"))
        messages = [item["text"] for item in items if item["type"] == "agent_message"]
        if not messages:
            return ["Codex returned no agent message"]
        final = messages[-1]
        (results / "final.md").write_text(final, encoding="utf-8")
        return grade(case, workspace, before, items, final, "\n".join(messages))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, action="append")
    parser.add_argument("--list", action="store_true", help="list cases without invoking Codex")
    parser.add_argument("--model", default="gpt-6.2-sol")
    args = parser.parse_args()
    if args.list:
        print("\n".join(CASES))
        return 0

    results = Path(tempfile.mkdtemp(prefix="wizsat-eval-results-"))
    print(f"Results in {results}", flush=True)
    failed = 0
    for case in dict.fromkeys(args.case or CASES):
        try:
            failures = run_case(case, results / case, args.model)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            failures = [f"runner error: {exc}"]
        failed += bool(failures)
        print(f"{'FAIL' if failures else 'PASS'} {case}", flush=True)
        for failure in failures:
            print(f"  {failure}", flush=True)
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(main())
