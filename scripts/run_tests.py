"""
Run the Python test suite in parallel parts with one command.

    python scripts/run_tests.py [--workers N]

Splits the test modules of `tests/` into N parts and runs each part in its own
Python process. Prints each skip line and the total number of tests, as
`python -m unittest discover -s tests -v` does. On a failure, prints the whole
output of each failed part. Ends with an error when a test fails, when a test
module cannot be imported, when a part dies before its summary, and when a part
exits with a non-zero code.

The list of test modules comes from the folder, so a new test file is run
automatically. Module names are those of `discover -s tests` (`test_api`, not
`tests.test_api`), with both `tests/` and the repository root on the import
path. Each module is loaded with `unittest discover`, so a module that raises
`SkipTest` at import time is reported as a skipped module, as `discover` does.

Run the script alone: it starts many test processes. On a machine where the
parts disturb each other (shared ports, temporary folders, time limits), use
the single command `python -m unittest discover -s tests -v` instead.
"""

import argparse
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = ROOT / "tests"

# A runner that loads each module with `unittest discover`, which handles
# module-level SkipTest and import errors the same way `discover -s tests` does.
RUNNER = """
import sys
import unittest

sys.path.insert(0, {tests_dir!r})
sys.path.insert(0, {root!r})

loader = unittest.TestLoader()
suite = unittest.TestSuite()
for name in sys.argv[1:]:
    suite.addTests(loader.discover({tests_dir!r}, pattern=name + ".py"))

runner = unittest.TextTestRunner(verbosity=2)
result = runner.run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
"""


def find_test_modules(tests_dir):
    """The test module names in `tests_dir`, as `discover -s tests` sees them."""
    return sorted(
        path.stem
        for path in tests_dir.glob("test_*.py")
        if path.is_file()
    )


def split_parts(modules, parts):
    """Split modules into `parts` groups, round-robin, so new files are included."""
    groups = [[] for _ in range(parts)]
    for index, module in enumerate(modules):
        groups[index % parts].append(module)
    return [group for group in groups if group]


def run_part(modules, tests_dir, root):
    """Run one part of the test modules and return its combined output and exit code."""
    runner_code = RUNNER.format(tests_dir=str(tests_dir), root=str(root))
    command = [sys.executable, "-c", runner_code, *modules]
    result = subprocess.run(
        command,
        cwd=root,
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout + result.stderr


SKIP_RE = re.compile(r"\.\.\. skipped")
RAN_RE = re.compile(r"^Ran (\d+) tests? in ([\d.]+)s?", re.MULTILINE)
FAILED_RE = re.compile(r"^FAILED", re.MULTILINE)


def parse_output(output):
    """Extract skip lines, test count and result from unittest output."""
    skip_lines = [line for line in output.splitlines() if SKIP_RE.search(line)]
    ran_matches = RAN_RE.findall(output)
    # A test can print a line that looks like the summary; the real summary is the last one.
    test_count = int(ran_matches[-1][0]) if ran_matches else 0
    failed = bool(FAILED_RE.search(output))
    has_summary = bool(ran_matches)
    return {
        "skip_lines": skip_lines,
        "test_count": test_count,
        "failed": failed,
        "has_summary": has_summary,
    }


def run_tests(tests_dir, root, workers):
    """Run the test suite in parallel parts. Return (exit_code, output_text)."""
    modules = find_test_modules(tests_dir)
    if not modules:
        return 1, f"No test modules found in {tests_dir}\n"

    parts = split_parts(modules, workers)
    header = (f"Running {len(modules)} test modules in {len(parts)} parts "
              f"({len(parts)} workers, {os.cpu_count()} CPUs)\n")

    results = []
    with ThreadPoolExecutor(max_workers=len(parts)) as pool:
        futures = {pool.submit(run_part, part, tests_dir, root): part for part in parts}
        for future in as_completed(futures):
            part = futures[future]
            code, output = future.result()
            results.append({"part": part, "code": code, "output": output})

    total_tests = 0
    all_skip_lines = []
    failed_parts = []
    errors = []

    for result in results:
        parsed = parse_output(result["output"])
        total_tests += parsed["test_count"]
        all_skip_lines.extend(parsed["skip_lines"])

        if not parsed["has_summary"]:
            errors.append(f"a part died before its summary (exit code {result['code']})")
        if result["code"] != 0:
            errors.append(f"a part exited with code {result['code']}")
        if parsed["failed"] or result["code"] != 0 or not parsed["has_summary"]:
            failed_parts.append(result)

    lines = [header]
    lines.extend(line + "\n" for line in all_skip_lines)
    lines.append(f"\nRan {total_tests} tests ({len(all_skip_lines)} skipped)\n")

    if failed_parts or errors:
        lines.append("\n")
        for error in errors:
            lines.append(f"ERROR: {error}\n")
        for result in failed_parts:
            lines.append(f"\n--- Part output (exit code {result['code']}) ---\n")
            lines.append(result["output"])
            if not result["output"].endswith("\n"):
                lines.append("\n")
        lines.append("\nFAILED\n")
        return 1, "".join(lines)

    lines.append("OK\n")
    return 0, "".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workers", type=int, default=None, metavar="N",
                        help="run N parts at the same time (default: number of CPUs)")
    args = parser.parse_args()

    workers = args.workers or os.cpu_count() or 1
    if workers < 1:
        parser.error("--workers must be at least 1")

    exit_code, output = run_tests(TESTS_DIR, ROOT, workers)
    sys.stdout.write(output)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
