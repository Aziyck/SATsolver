"""scripts/mutation_sample.py: each mutant gets its own test result (#579, #631), in a copy of the tree (#676)."""

import ast
import contextlib
import importlib.util
import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "mutation_sample.py"


def setUpModule():
    # A git hook can set these; git would then work on the repository they name and not on a test's own.
    environment = mock.patch.dict(os.environ)
    environment.start()
    unittest.addModuleCleanup(environment.stop)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        os.environ.pop(name, None)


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
            killed = script.run_mutant(root, target, sites[2], ["test_mutant_target"], 60)
            survived = script.run_mutant(root, target, sites[6], ["test_mutant_target"], 60)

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
            killed = script.run_mutant(root, target, site, ["test_child"], 60)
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
    subprocess.run(["git", "init", "-q", str(root)], check=True)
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
            failed = script.tests_fail(root, ["tests.test_helper"], 60)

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


# On a mutant of `same`, writes the marker file and waits until the marker is gone.
WAITING_TEST = """\
import os
import time
import unittest
from pathlib import Path

import mutant_target


class WaitingTest(unittest.TestCase):
    def test_same(self):
        if mutant_target.same(1, 1):
            return
        marker = Path(os.environ["MUTANT_MARKER"])
        marker.touch()
        deadline = time.monotonic() + 60
        while marker.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
"""

# Needs the repository on the path of a child interpreter that starts in another folder.
CHILD_ELSEWHERE_TEST = """\
import subprocess
import sys
import tempfile
import unittest


class ChildTest(unittest.TestCase):
    def test_child(self):
        code = "import mutant_target; assert mutant_target.same(1, 1)"
        subprocess.run([sys.executable, "-c", code], check=True, cwd=tempfile.gettempdir())
"""


def files_of(root):
    return {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}


class WorkingTreeTest(unittest.TestCase):
    """The script runs as its own process, on a small repository that holds a copy of it."""

    def setUp(self):
        # A test process that outlives a stopped script can hold its folder for a moment (Windows).
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.temp = self.folder / "temp"
        self.temp.mkdir()
        self.marker = self.folder / "marker"

    def make_root(self, **tests):
        (self.folder / "repo").mkdir()
        root = make_root(self.folder / "repo", **tests)
        (root / "scripts").mkdir()
        shutil.copy(SCRIPT, root / "scripts")
        return root

    def start(self, root, *modules, **env):
        temp = dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(self.temp))
        process = subprocess.Popen(
            [sys.executable, str(root / "scripts" / "mutation_sample.py"), *(modules or ["mutant_target.py"])],
            env={**os.environ, **temp, "MUTANT_MARKER": str(self.marker), **env},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        return process

    def run_to_end(self, root, **env):
        output, errors = self.start(root, **env).communicate(timeout=60)
        return output + errors

    def stop_during_a_mutant(self, stop):
        """Stop the script while a test runs on a mutant; return the files before, during and after."""

        root = self.make_root(test_target=WAITING_TEST)
        before = files_of(root)
        process = self.start(root)
        deadline = time.monotonic() + 60
        while not self.marker.exists():
            self.assertIsNone(process.poll(), "the script ended before the test ran on a mutant")
            self.assertLess(time.monotonic(), deadline, "no test ran on a mutant")
            time.sleep(0.02)
        during = files_of(root)
        stop(process)
        process.wait(timeout=30)
        self.marker.unlink()  # ends the test process that a stopped script leaves
        return before, during, files_of(root)

    def assert_leaves_the_working_tree_as_it_was(self, stop):
        before, during, after = self.stop_during_a_mutant(stop)
        self.assertEqual(during, before, "a mutant was written into the working tree")
        self.assertEqual(after, before)

    def test_sigterm_leaves_the_working_tree_as_it_was(self):
        self.assert_leaves_the_working_tree_as_it_was(subprocess.Popen.terminate)

    def test_sigkill_leaves_the_working_tree_as_it_was(self):
        self.assert_leaves_the_working_tree_as_it_was(subprocess.Popen.kill)

    @unittest.skipIf(os.name == "nt", "Windows: Ctrl+C cannot be sent to one process")
    def test_ctrl_c_removes_the_copy(self):
        # A shell starts `command &` with SIGINT ignored, and a child inherits that but not a handler.
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))
        before, _, after = self.stop_during_a_mutant(lambda process: process.send_signal(signal.SIGINT))

        self.assertEqual(after, before)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_a_full_run_kills_in_the_copy_and_leaves_a_crlf_file_as_it_was(self):
        root = self.make_root(test_target=TEST)
        (root / "mutant_target.py").write_bytes(TARGET.replace("\n", "\r\n").encode())
        before = files_of(root)

        output = self.run_to_end(root)

        self.assertRegex(output, r"killed +mutant_target\.py:2 ")
        self.assertRegex(output, r"SURVIVED mutant_target\.py:6 ")
        self.assertEqual(files_of(root), before)
        self.assertEqual(list(self.temp.iterdir()), [], "the copy must be removed")

    def test_a_child_in_another_folder_imports_the_mutant_and_not_the_working_tree(self):
        root = self.make_root(test_target="# import mutant_target\n" + CHILD_ELSEWHERE_TEST)

        output = self.run_to_end(root, PYTHONPATH=str(root))

        self.assertRegex(output, r"killed +mutant_target\.py:2 ")

    def test_a_program_that_cannot_find_the_repository_fails_in_the_copy_too(self):
        # The child has no PYTHONPATH that helps it, so the test fails before any mutant is made.
        root = self.make_root(test_target="# import mutant_target\n" + CHILD_ELSEWHERE_TEST)

        output = self.run_to_end(root, PYTHONPATH="")

        self.assertIn("fail on the unchanged source", output)

    def test_outside_a_git_repository_the_script_says_so(self):
        root = self.make_root(test_target=TEST)
        (root / ".git").rename(self.folder / "git")

        output = self.run_to_end(root, GIT_CEILING_DIRECTORIES=str(self.folder))

        self.assertIn("needs git and a git checkout", output)
        self.assertNotIn("Traceback", output)

    def test_the_next_module_runs_with_the_module_before_it_unchanged(self):
        # The test reads the bytes: a mutant or changed line endings would fail it.
        source = TARGET.replace("\n", "\r\n").encode()
        reads = (
            "import unittest\nfrom pathlib import Path\n\nimport second\n\n\n"
            "class BytesTest(unittest.TestCase):\n    def test_bytes(self):\n"
            f"        self.assertEqual(Path('mutant_target.py').read_bytes(), {source!r})\n"
            "        self.assertTrue(second.ON)\n"
        )
        root = self.make_root(test_target=TEST, test_second=reads)
        (root / "mutant_target.py").write_bytes(source)
        (root / "second.py").write_text("ON = True\n", encoding="utf-8")

        output, errors = self.start(root, "mutant_target.py", "second.py").communicate(timeout=60)

        self.assertRegex(output, r"killed +second\.py:1 ", errors)

    def test_a_module_outside_the_copy_is_refused_and_not_changed(self):
        root = self.make_root(test_target=TEST)
        before = files_of(root)
        for module in (str(root / "mutant_target.py"), "../repo/mutant_target.py", "missing.py"):
            with self.subTest(module):
                process = self.start(root, "mutant_target.py", module)
                output, errors = process.communicate(timeout=60)
                self.assertEqual(process.returncode, 1)
                self.assertIn(f"{module} is not a file of the repository", errors)
                self.assertEqual(output, "", "a wrong name must stop the script before any mutant runs")
        self.assertEqual(files_of(root), before)


class CopyTest(unittest.TestCase):
    def test_the_copy_holds_uncommitted_and_untracked_files_but_no_ignored_ones(self):
        script = load_script()
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as copy:
            root = make_root(folder, test_target=TEST)
            (root / ".gitignore").write_text("output/\n", encoding="utf-8")
            (root / "deleted.py").write_text("", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            (root / "deleted.py").unlink()
            (root / "mutant_target.py").write_text("changed = 1\n", encoding="utf-8")
            (root / "new.py").write_text("new = 1\n", encoding="utf-8")
            (root / "output").mkdir()
            (root / "output" / "wizsat.db").write_text("", encoding="utf-8")
            expected = {name: data for name, data in files_of(root).items() if not name.startswith((".git/", "output/"))}
            with mock.patch.object(script, "ROOT", root):
                script.copy_tree(Path(copy))

            self.assertEqual(files_of(Path(copy)), expected)


if __name__ == "__main__":
    unittest.main()
