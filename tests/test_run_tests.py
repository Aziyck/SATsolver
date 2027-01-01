"""Tests for scripts/run_tests.py: module discovery, part splitting, output parsing,
and the error cases of #961 (a failing test, an import error, a non-zero exit code,
an unexpected success)."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "run_tests.py"


def load():
    spec = importlib.util.spec_from_file_location("run_tests", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rt = load()


class FindTestModulesTests(unittest.TestCase):
    def test_finds_test_modules(self):
        modules = rt.find_test_modules(rt.TESTS_DIR)
        self.assertIn("test_answers", modules)
        self.assertIn("test_dpll", modules)
        self.assertTrue(all(m.startswith("test_") for m in modules))
        self.assertEqual(modules, sorted(modules))


class SplitPartsTests(unittest.TestCase):
    def test_splits_into_parts(self):
        modules = [f"test_mod_{i}" for i in range(10)]
        parts = rt.split_parts(modules, 3)
        self.assertEqual(len(parts), 3)
        flattened = [m for part in parts for m in part]
        self.assertEqual(sorted(flattened), sorted(modules))

    def test_more_parts_than_modules(self):
        modules = ["test_a", "test_b"]
        parts = rt.split_parts(modules, 5)
        self.assertEqual(len(parts), 2)
        self.assertEqual(parts, [["test_a"], ["test_b"]])

    def test_round_robin_distribution(self):
        modules = [f"test_mod_{i}" for i in range(6)]
        parts = rt.split_parts(modules, 2)
        self.assertEqual(parts[0], ["test_mod_0", "test_mod_2", "test_mod_4"])
        self.assertEqual(parts[1], ["test_mod_1", "test_mod_3", "test_mod_5"])


class ParseOutputTests(unittest.TestCase):
    def test_parses_ok_output(self):
        output = """test_something ... ok
----------------------------------------------------------------------
Ran 5 tests in 0.1s

OK
"""
        parsed = rt.parse_output(output)
        self.assertEqual(parsed["test_count"], 5)
        self.assertFalse(parsed["failed"])
        self.assertTrue(parsed["has_summary"])
        self.assertEqual(parsed["skip_lines"], [])

    def test_parses_skips(self):
        output = """test_a ... ok
test_b ... skipped 'reason'
----------------------------------------------------------------------
Ran 2 tests in 0.1s

OK (skipped=1)
"""
        parsed = rt.parse_output(output)
        self.assertEqual(parsed["test_count"], 2)
        self.assertEqual(len(parsed["skip_lines"]), 1)
        self.assertIn("skipped 'reason'", parsed["skip_lines"][0])

    def test_parses_failed(self):
        output = """test_a ... FAIL
----------------------------------------------------------------------
Ran 1 test in 0.1s

FAILED (failures=1)
"""
        parsed = rt.parse_output(output)
        self.assertEqual(parsed["test_count"], 1)
        self.assertTrue(parsed["failed"])
        self.assertTrue(parsed["has_summary"])

    def test_takes_last_ran_match(self):
        # A test can print a line that looks like the summary; the real one is last.
        output = """test_a ... ok
Ran 500 tests in 1s
test_b ... ok
----------------------------------------------------------------------
Ran 2 tests in 0.1s

OK
"""
        parsed = rt.parse_output(output)
        self.assertEqual(parsed["test_count"], 2)

    def test_parses_unexpected_successes_as_failed(self):
        output = """test_a ... ok
----------------------------------------------------------------------
Ran 1 test in 0.1s

FAILED (unexpected successes=1)
"""
        parsed = rt.parse_output(output)
        self.assertTrue(parsed["failed"])

    def test_no_summary(self):
        output = "some random output without a summary\n"
        parsed = rt.parse_output(output)
        self.assertEqual(parsed["test_count"], 0)
        self.assertFalse(parsed["has_summary"])


class RunTestsIntegrationTests(unittest.TestCase):
    """Run the script on a temporary tests/ folder and check the exit code."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tests_dir = self.root / "tests"
        self.tests_dir.mkdir()

    def write_test(self, name, content):
        (self.tests_dir / name).write_text(content, encoding="utf-8")

    def test_all_pass_returns_zero(self):
        self.write_test("test_ok.py", """
import unittest

class OkTests(unittest.TestCase):
    def test_passes(self):
        pass
""")
        code, output = rt.run_tests(self.tests_dir, self.root, workers=1)
        self.assertEqual(code, 0, output)
        self.assertIn("OK", output)
        self.assertIn("Ran 1 test", output)

    def test_failing_test_returns_one(self):
        self.write_test("test_fail.py", """
import unittest

class FailTests(unittest.TestCase):
    def test_fails(self):
        self.fail("boom")
""")
        code, output = rt.run_tests(self.tests_dir, self.root, workers=1)
        self.assertEqual(code, 1, output)
        self.assertIn("FAILED", output)

    def test_import_error_returns_one(self):
        self.write_test("test_broken.py", "import nonexistent_module_xyz\n")
        code, output = rt.run_tests(self.tests_dir, self.root, workers=1)
        self.assertEqual(code, 1, output)
        self.assertIn("FAILED", output)

    def test_nonzero_exit_code_after_summary_returns_one(self):
        self.write_test("test_exit.py", """
import unittest
import atexit
import os

class ExitTests(unittest.TestCase):
    def test_passes(self):
        pass

atexit.register(os._exit, 3)
""")
        code, output = rt.run_tests(self.tests_dir, self.root, workers=1)
        self.assertEqual(code, 1, output)
        self.assertIn("exited with code 3", output)

    def test_unexpected_success_returns_one(self):
        self.write_test("test_unexpected.py", """
import unittest

class UnexpectedTests(unittest.TestCase):
    @unittest.expectedFailure
    def test_should_fail_but_passes(self):
        pass
""")
        code, output = rt.run_tests(self.tests_dir, self.root, workers=1)
        self.assertEqual(code, 1, output)
        self.assertIn("FAILED", output)

    def test_no_test_modules_returns_one(self):
        code, output = rt.run_tests(self.tests_dir, self.root, workers=1)
        self.assertEqual(code, 1, output)
        self.assertIn("No test modules found", output)


if __name__ == "__main__":
    unittest.main()
