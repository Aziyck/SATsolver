"""scripts/mutation_sample.py: each mutant gets its own test result (#579, #631)."""

import ast
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "mutation_sample.py"


def load_script():
    spec = importlib.util.spec_from_file_location("mutation_sample", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# `same` and `differ` each have one comparison, and flipping either keeps the file size.
TARGET = """\
def same(a, b):
    return a == b


def differ(a, b):
    return a != b
"""

# Only `same` has a test, so a mutant of `differ` must survive.
TEST = """\
import unittest

import mutant_target


class SameTest(unittest.TestCase):
    def test_same(self):
        self.assertTrue(mutant_target.same(1, 1))
"""

# Imports the module only in a child interpreter, as tests/test_memory.py does.
CHILD_TEST = """\
import subprocess
import sys
import unittest


class ChildTest(unittest.TestCase):
    def test_child(self):
        subprocess.run([sys.executable, "-c", "import mutant_target"], check=True)
"""


class MutantResultTest(unittest.TestCase):
    def test_same_size_mutants_in_one_second_each_get_their_own_result(self):
        script = load_script()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            target = root / "mutant_target.py"
            target.write_text(TARGET, encoding="utf-8")
            (root / "test_mutant_target.py").write_text(TEST, encoding="utf-8")
            sites = {site[1]: site for site in script.mutation_sites(ast.parse(TARGET))}

            # Python reuses compiled code for a file with the same size and modification second.
            # Start both runs at the beginning of a second, so they cannot straddle its end.
            time.sleep(1 - time.time() % 1)
            with mock.patch.object(script, "ROOT", root):
                killed = script.run_mutant(target, TARGET, sites[2], ["test_mutant_target"], 60)
                survived = script.run_mutant(target, TARGET, sites[6], ["test_mutant_target"], 60)

        self.assertTrue(killed, "the mutant of `same` must fail its test")
        self.assertFalse(survived, "no test covers `differ`: its mutant must survive")

    def test_a_child_interpreter_of_a_test_leaves_no_compiled_mutant(self):
        script = load_script()
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ):
            os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
            root = Path(folder)
            target = root / "mutant_target.py"
            target.write_text(TARGET, encoding="utf-8")
            (root / "test_child.py").write_text(CHILD_TEST, encoding="utf-8")
            site = script.mutation_sites(ast.parse(TARGET))[0]
            with mock.patch.object(script, "ROOT", root):
                killed = script.run_mutant(target, TARGET, site, ["test_child"], 60)
            compiled = list(root.rglob("mutant_target*.pyc"))

        self.assertFalse(killed, "the child must run and import the mutant")
        self.assertEqual(compiled, [], "the next mutant could run this compiled code")

# Imports a helper of its own folder, as tests/test_api.py imports process_table.
HELPER_TEST = """\
import unittest

import a_helper


class HelperTest(unittest.TestCase):
    def test_helper(self):
        self.assertEqual(a_helper.ONE, 1)
"""

FAILING_TEST = """\
import unittest


class FailingTest(unittest.TestCase):
    def test_fails(self):
        self.fail("fails without any mutant")
"""


def make_root(folder, **tests):
    """A repository with `mutant_target.py` and the given files in `tests/`."""

    root = Path(folder)
    (root / "mutant_target.py").write_text(TARGET, encoding="utf-8")
    (root / "tests").mkdir()
    for name, source in tests.items():
        (root / "tests" / f"{name}.py").write_text(source, encoding="utf-8")
    return root


class UnchangedSourceTest(unittest.TestCase):
    def test_a_test_that_imports_a_helper_of_the_tests_folder_passes_by_name(self):
        script = load_script()
        with tempfile.TemporaryDirectory() as folder:
            root = make_root(folder, a_helper="ONE = 1\n", test_helper=HELPER_TEST)
            with mock.patch.object(script, "ROOT", root):
                failed = script.tests_fail(["tests.test_helper"], 60)

        self.assertFalse(failed, "nothing changed, so the test must pass")

    def assert_stops_and_counts_nothing_killed(self, **tests):
        script = load_script()
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as folder:
            root = make_root(folder, **tests)
            argv = ["mutation_sample.py", "mutant_target.py", "--per-module", "2"]
            with mock.patch.object(script, "ROOT", root), mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as stop:
                script.main()

        self.assertIn("fail on the unchanged source", str(stop.exception.code))
        self.assertNotIn("killed", output.getvalue())

    def test_stops_when_the_tests_of_the_module_already_fail(self):
        self.assert_stops_and_counts_nothing_killed(
            test_target="import mutant_target\n" + FAILING_TEST)

    def test_stops_before_a_survivor_meets_a_suite_that_already_fails(self):
        # No test of the module fails a mutant, so the first one goes on to the whole suite.
        self.assert_stops_and_counts_nothing_killed(
            test_target="import mutant_target\n" + TEST.replace("mutant_target.same(1, 1)", "True"),
            test_other=FAILING_TEST)


if __name__ == "__main__":
    unittest.main()
