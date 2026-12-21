"""scripts/mutation_sample.py: each mutant gets its own test result (#579)."""

import ast
import importlib.util
import os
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


if __name__ == "__main__":
    unittest.main()
