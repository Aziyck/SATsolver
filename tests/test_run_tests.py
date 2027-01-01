"""Tests for scripts/run_tests.py: module discovery, part splitting, output parsing."""

import importlib.util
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
        modules = rt.find_test_modules()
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


if __name__ == "__main__":
    unittest.main()
