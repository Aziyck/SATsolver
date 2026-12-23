"""
scripts/mutation_sample.py: each mutant gets its own test result (#579, #631),
and `--since` tests the changed lines and no others (#674).
"""

import ast
import contextlib
import importlib.util
import io
import os
import re
import subprocess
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
            sites = {site[1]: site for site in script.mutation_sites(TARGET)}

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
            site = script.mutation_sites(TARGET)[0]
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


def git(repo, *arguments):
    # A git hook exports GIT_DIR: with it, these commands would act on the real repository.
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    result = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                             "-c", "commit.gpgsign=false", *arguments],
                            cwd=repo, env=env, check=True, capture_output=True, text=True)
    return result.stdout.strip()


# Python starts the `and` expression at `(first`, two lines above the last operator.
CONDITIONS = """\
def ready(first, second, third):
    return (first
            and second
            and third)
"""

WHOLE_FILE_SAMPLE = [
    "mutant_target.py:6 compare", "mutant_target.py:2 compare",
    "conditions.py:7 int+1", "conditions.py:19 int+1", "conditions.py:11 int+1", "conditions.py:13 int+1",
    "conditions.py:21 int+1", "conditions.py:10 int+1", "conditions.py:17 int+1", "conditions.py:8 int+1",
    "conditions.py:24 int+1", "conditions.py:2 and/or", "conditions.py:5 int+1", "conditions.py:18 int+1",
]


class SinceTest(unittest.TestCase):
    """`--since <commit>`, in a repository whose only commit holds the starting files."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = make_root(folder.name, test_target=TEST)
        (self.root / "conditions.py").write_text(CONDITIONS, encoding="utf-8")
        git(self.root, "init", "-q")
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "start")

    def write(self, name, source):
        (self.root / name).write_text(source, encoding="utf-8")

    def run_script(self, *arguments, real_tests=False):
        """Run the script. Return its output and each mutant as `file:line kind`."""

        script = load_script()
        output = io.StringIO()
        with contextlib.ExitStack() as patches:
            patches.enter_context(mock.patch.object(script, "ROOT", self.root))
            patches.enter_context(mock.patch.object(sys, "argv", ["mutation_sample.py", *arguments]))
            patches.enter_context(contextlib.redirect_stdout(output))
            if not real_tests:
                self.checked = patches.enter_context(mock.patch.object(script, "require_passing"))
                patches.enter_context(mock.patch.object(script, "tests_fail", return_value=True))
            script.main()
        mutants = re.findall(r"^(?:killed  |SURVIVED) (\S+ \S+)", output.getvalue(), re.MULTILINE)
        return output.getvalue(), mutants

    def test_a_place_in_an_unchanged_line_is_left_out(self):
        changed = TARGET.replace("a != b", "b != a")
        self.write("mutant_target.py", changed)

        output, mutants = self.run_script("--since", "HEAD", "mutant_target.py", real_tests=True)

        self.assertEqual(mutants, ["mutant_target.py:6 compare"], "line 2 also has a place, but did not change")
        self.assertIn("SURVIVED mutant_target.py:6", output, "no test covers `differ`")
        self.assertEqual((self.root / "mutant_target.py").read_text(encoding="utf-8"), changed)

    def test_committed_and_uncommitted_changes_since_the_commit_both_count(self):
        start = git(self.root, "rev-parse", "HEAD")
        self.write("mutant_target.py", TARGET.replace("a == b", "b == a"))
        git(self.root, "commit", "-q", "-a", "-m", "second")
        self.write("mutant_target.py", TARGET.replace("a == b", "b == a").replace("a != b", "b != a"))

        _, mutants = self.run_script("--since", start, "mutant_target.py")

        self.assertCountEqual(mutants, ["mutant_target.py:2 compare", "mutant_target.py:6 compare"])

    def test_every_changed_place_is_tested_unless_per_module_is_given(self):
        self.write("mutant_target.py", TARGET + "".join(f"N{n} = {n}\n" for n in range(20)))
        added = [f"mutant_target.py:{line} int+1" for line in range(7, 27)]

        _, every = self.run_script("--since", "HEAD", "mutant_target.py")
        _, some = self.run_script("--since", "HEAD", "mutant_target.py", "--per-module", "3")

        self.assertCountEqual(every, added)
        self.assertEqual(len(some), 3)
        self.assertLessEqual(set(some), set(added))

    def test_the_line_of_a_place_is_the_line_of_its_operator(self):
        self.write("conditions.py", CONDITIONS.replace("and third", "and not third"))
        _, operator_changed = self.run_script("--since", "HEAD", "conditions.py")
        self.write("conditions.py", CONDITIONS.replace("return (first", "return (not first  # and"))
        _, only_operand_changed = self.run_script("--since", "HEAD", "conditions.py")

        self.assertEqual(operator_changed, ["conditions.py:4 and/or"])
        self.assertEqual(only_operand_changed, [])

    def test_and_before_or_gets_its_own_mutant(self):
        # Both expressions start at `a`, and only the inner one has its operator in line 1.
        source = "x = (a and b\n     or c)\n"
        script = load_script()

        mutants = {script.mutate(source, site): site[4] for site in script.mutation_sites(source)}

        self.assertEqual(mutants, {"x = (a or b) or c": [1], "x = (a and b) and c": [2]})

    def test_with_since_a_mutant_swaps_only_one_operator(self):
        source = "x = (a and b\n     and c\n     and d)\n"
        script = load_script()

        mutants = {site[4][0]: script.mutate(source, site) for site in script.mutation_sites(source, each_operator=True)}
        whole = [script.mutate(source, site) for site in script.mutation_sites(source)]

        # Through ast, so that a bracket without meaning makes no difference.
        expected = {1: "x = a or (b and c and d)", 2: "x = (a and b) or (c and d)", 3: "x = (a and b and c) or d"}
        self.assertEqual({line: ast.dump(ast.parse(text)) for line, text in mutants.items()},
                         {line: ast.dump(ast.parse(text)) for line, text in expected.items()})
        self.assertEqual(whole, ["x = a or b or c or d"])

    def test_a_place_in_a_multi_line_f_string_has_a_line(self):
        # Python 3.10 gives wrong columns there (`pypy3 -m unittest tests.test_mutation_sample`).
        source = 'y = f"""a\n{a and\n b}\n{c ==\n 1}\n"""\n'
        for site in load_script().mutation_sites(source):
            self.assertTrue(site[4], site)

    def test_a_path_that_git_spells_in_another_way_stops_the_script(self):
        # On Windows and macOS, `Mutant_target.py` opens the file, but git has no file of that name.
        script = load_script()

        def answers(*arguments):
            return "" if arguments[0] == "ls-files" else self.fail("git must not compare the file")

        with mock.patch.object(script, "git", answers), self.assertRaises(SystemExit) as stop:
            script.changed_lines("HEAD", Path("Mutant_target.py"), TARGET)

        self.assertIn("Mutant_target.py", str(stop.exception.code))

    def test_a_file_without_a_changed_place_is_named_and_its_tests_do_not_run(self):
        self.write("mutant_target.py", TARGET.replace("def same(a, b):\n    return a == b\n", "# gone\n"))

        output, mutants = self.run_script("--since", "HEAD", "mutant_target.py", "conditions.py")

        self.assertEqual(mutants, [])
        self.assertRegex(output, r"mutant_target\.py: 0 places .* 1 lines")
        self.assertRegex(output, r"conditions\.py: 0 places .* 0 lines")
        self.checked.assert_not_called()

    def test_every_line_of_a_file_that_git_does_not_track_yet_is_new(self):
        self.write("new_module.py", TARGET)

        _, mutants = self.run_script("--since", "HEAD", "new_module.py")

        self.assertCountEqual(mutants, ["new_module.py:2 compare", "new_module.py:6 compare"])

    def test_the_git_settings_of_the_user_do_not_change_the_lines(self):
        git(self.root, "config", "diff.interHunkContext", "50")
        git(self.root, "config", "color.ui", "always")
        git(self.root, "config", "diff.external", "false")
        # Two changes with the unchanged line 2 between them.
        self.write("mutant_target.py", TARGET.replace("same(a, b)", "same(b, a)").replace("a != b", "b != a"))

        with mock.patch.dict(os.environ, GIT_DIFF_OPTS="-u3"):
            _, mutants = self.run_script("--since", "HEAD", "mutant_target.py")

        self.assertEqual(mutants, ["mutant_target.py:6 compare"])

    def test_an_unknown_commit_stops_the_script_before_it_does_anything(self):
        # An empty value is what `--since "$BASE"` passes when BASE is not set.
        for commit in ("no-such-commit", "", "HEAD~5", "HEAD..HEAD", "^HEAD"):
            with self.subTest(commit=commit):
                errors = io.StringIO()
                with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit) as stop, \
                        mock.patch.object(Path, "write_text") as write:
                    self.run_script(f"--since={commit}", "mutant_target.py")

                self.assertEqual(stop.exception.code, 2)
                self.assertIn(f"unknown commit: {commit!r}", errors.getvalue())
                self.checked.assert_not_called()
                write.assert_not_called()

    def test_a_git_command_that_fails_stops_the_script(self):
        # Read as an empty answer, the failure would make every line look new.
        with tempfile.TemporaryDirectory() as folder:
            outside = Path(folder) / "outside.py"
            outside.write_text(TARGET, encoding="utf-8")
            with self.assertRaises(subprocess.CalledProcessError):
                self.run_script("--since", "HEAD", str(outside))

        self.checked.assert_not_called()

    def test_without_since_the_sample_is_the_one_of_the_whole_file(self):
        # The output of the script before `--since` existed, for these arguments.
        self.write("conditions.py", CONDITIONS + "".join(f"N{n} = {n}\n" for n in range(20)))

        _, mutants = self.run_script("mutant_target.py", "conditions.py", "--seed", "3")

        self.assertEqual(mutants, WHOLE_FILE_SAMPLE)


if __name__ == "__main__":
    unittest.main()
