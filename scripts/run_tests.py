"""
Run the Python test suite in parallel parts with one command.

    python scripts/run_tests.py [--workers N]

Splits the test modules of `tests/` into N parts and runs each part in its own
Python process. Prints each failure, each skip line and the total number of
tests, as `python -m unittest discover -s tests -v` does. Ends with an error
when a test fails, when a test module cannot be imported, and when a part dies
before its summary.

The list of test modules comes from the folder, so a new test file is run
automatically. Module names are those of `discover -s tests` (`test_api`, not
`tests.test_api`), with both `tests/` and the repository root on the import
path. A module that raises `SkipTest` at import time is reported as a skipped
module, as `discover` does.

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

# A runner that loads each module by name and handles module-level SkipTest and
# import errors the same way `unittest discover` does: a SkipTest becomes a
# skipped module, another import error becomes a failed test.
RUNNER = """
import sys
import unittest
from unittest import case
from unittest.loader import _make_skipped_test, _make_failed_import_test

sys.path.insert(0, {tests_dir!r})
sys.path.insert(0, {root!r})

loader = unittest.TestLoader()
suite = unittest.TestSuite()
for name in sys.argv[1:]:
    try:
        module = __import__(name)
    except case.SkipTest as exc:
        suite.addTests(_make_skipped_test(name, exc, unittest.TestSuite))
    except Exception:
        error_case, _ = _make_failed_import_test(name, unittest.TestSuite)
        suite.addTests(error_case)
    else:
        suite.addTests(loader.loadTestsFromModule(module))

runner = unittest.TextTestRunner(verbosity=2)
result = runner.run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
"""


def find_test_modules():
    """The test module names in `tests/`, as `discover -s tests` sees them."""
    return sorted(
        path.stem
        for path in TESTS_DIR.glob("test_*.py")
        if path.is_file()
    )


def split_parts(modules, parts):
    """Split modules into `parts` groups, round-robin, so new files are included."""
    groups = [[] for _ in range(parts)]
    for index, module in enumerate(modules):
        groups[index % parts].append(module)
    return [group for group in groups if group]


def run_part(modules):
    """Run one part of the test modules and return its combined output and exit code."""
    runner_code = RUNNER.format(tests_dir=str(TESTS_DIR), root=str(ROOT))
    command = [sys.executable, "-c", runner_code, *modules]
    result = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout + result.stderr


SKIP_RE = re.compile(r"\.\.\. skipped")
RAN_RE = re.compile(r"^Ran (\d+) tests? in ([\d.]+)s?", re.MULTILINE)
OK_RE = re.compile(r"^OK", re.MULTILINE)
FAILED_RE = re.compile(r"^FAILED \(([^)]*)\)", re.MULTILINE)


def parse_output(output):
    """Extract skip lines, test count and result from unittest output."""
    skip_lines = [line for line in output.splitlines() if SKIP_RE.search(line)]
    ran_match = RAN_RE.search(output)
    test_count = int(ran_match.group(1)) if ran_match else 0
    ok = bool(OK_RE.search(output))
    failed_match = FAILED_RE.search(output)
    has_summary = ran_match is not None and (ok or failed_match is not None)
    return {
        "skip_lines": skip_lines,
        "test_count": test_count,
        "ok": ok,
        "has_summary": has_summary,
    }


def extract_failures(output):
    """Extract FAIL/ERROR header lines from unittest verbose output."""
    return [line for line in output.splitlines() if re.match(r"^(FAIL|ERROR): ", line)]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workers", type=int, default=None, metavar="N",
                        help="run N parts at the same time (default: number of CPUs)")
    args = parser.parse_args()

    workers = args.workers or os.cpu_count() or 1
    if workers < 1:
        parser.error("--workers must be at least 1")

    modules = find_test_modules()
    if not modules:
        sys.exit(f"No test modules found in {TESTS_DIR}")

    parts = split_parts(modules, workers)
    print(f"Running {len(modules)} test modules in {len(parts)} parts "
          f"({len(parts)} workers, {os.cpu_count()} CPUs)", flush=True)

    results = []
    with ThreadPoolExecutor(max_workers=len(parts)) as pool:
        futures = {pool.submit(run_part, part): part for part in parts}
        for future in as_completed(futures):
            part = futures[future]
            code, output = future.result()
            results.append({"part": part, "code": code, "output": output})

    total_tests = 0
    all_skip_lines = []
    all_failures = []
    errors = []

    for result in results:
        parsed = parse_output(result["output"])
        total_tests += parsed["test_count"]
        all_skip_lines.extend(parsed["skip_lines"])

        if not parsed["has_summary"]:
            errors.append(f"a part died before its summary (exit code {result['code']})")
        all_failures.extend(extract_failures(result["output"]))

    for line in all_skip_lines:
        print(line)

    if all_failures:
        print()
        for failure in all_failures:
            print(failure)

    print()
    print(f"Ran {total_tests} tests ({len(all_skip_lines)} skipped)")

    if errors:
        print()
        for error in errors:
            print(f"ERROR: {error}")
        print("FAILED")
        sys.exit(1)

    if all_failures:
        print("FAILED")
        sys.exit(1)

    print("OK")


if __name__ == "__main__":
    main()
