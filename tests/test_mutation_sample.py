"""
scripts/mutation_sample.py: each mutant gets its own test result (#579, #631),
`--since` tests the changed lines and no others (#674), the script never
writes to the working tree (#676), `--workers` changes no verdict (#746), and
`--quick` and the removed calls of `--since` (#914), and a time limit that follows
the run without a mutant (#916).
"""

import ast
import contextlib
import importlib.util
import io
import os
import re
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
    # The script passes these on to git. A git hook can set them, and git would then work on the real repository.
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
            sites = {site[1]: site for site in script.mutation_sites(TARGET)}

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
            site = script.mutation_sites(TARGET)[0]
            killed = script.run_mutant(root, target, site, ["test_child"], 60)
            compiled = list(root.rglob("mutant_target*.pyc"))

        self.assertFalse(killed, "the child must run and import the mutant")
        self.assertEqual(compiled, [], "the next mutant could run this compiled code")

    def test_the_first_failed_test_ends_the_run(self):
        script = load_script()
        with tempfile.TemporaryDirectory() as folder:
            root = make_root(folder, test_first=TEST, test_second=LATER_TEST)
            target = root / "mutant_target.py"
            site = script.mutation_sites(TARGET)[0]
            for tests in (["tests.test_first", "tests.test_second"], []):  # by name, and the whole suite
                with self.subTest(tests):
                    outcome = script.run_mutant(root, target, site, tests, 60)
                    self.assertFalse((root / "later").exists(), "a test ran after the one that failed")
                    self.assertRegex(outcome, r"^test_same \(")

            self.assertFalse(script.tests_fail(root, [], 60))
            self.assertTrue((root / "later").exists(), "without a failure, every test runs")


# Its failure message holds the report of another run, and a clean-up step then fails too.
NOISY_TEST = """\
import unittest

import mutant_target


class NoisyTest(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        raise ValueError("the clean-up fails too")

    def test_noisy(self):
        if not mutant_target.same(1, 2):
            raise ValueError("=" * 70 + "\\nFAIL: test_of_another_run (x.Y)")
"""


class FailedTestNameTest(unittest.TestCase):
    def outcome(self, test):
        script = load_script()
        with tempfile.TemporaryDirectory() as folder:
            return script.tests_fail(make_root(folder, test_target=test), ["tests.test_target"], 60)

    def test_the_name_is_that_of_the_test_and_not_of_a_report_or_a_clean_up(self):
        # Python 3.10 does not repeat the name of the method in the brackets.
        self.assertRegex(self.outcome(NOISY_TEST), r"^test_noisy \(tests\.test_target\.NoisyTest")

    def test_a_run_that_ends_without_a_report_says_so(self):
        self.assertEqual(self.outcome("import os\nos._exit(3)\n"), "no failed test recorded (exit code 3)")

    def test_the_line_of_a_killed_mutant_names_the_test(self):
        script = load_script()
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as folder:
            root = make_root(folder, test_target=TEST)
            argv = ["mutation_sample.py", "mutant_target.py"]
            with mock.patch.object(script, "ROOT", root), mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(output):
                script.main()

        killed = [line for line in output.getvalue().splitlines() if line.startswith("killed")]
        self.assertEqual(len(killed), 1, output.getvalue())
        self.assertRegex(killed[0], r"return a == b  <- test_same \(tests\.test_target\.SameTest")


# Imports the module in a way that `tests_importing` does not see, so only the whole suite runs it.
HIDDEN_TEST = """\
import unittest


class HiddenTest(unittest.TestCase):
    def test_differ(self):
        self.assertTrue(__import__("mutant_" + "target").differ(1, 2))
"""


class QuickTest(unittest.TestCase):
    def run_script(self, *arguments, **tests):
        script = load_script()
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as folder:
            root = make_root(folder, **tests)
            argv = ["mutation_sample.py", "mutant_target.py", *arguments]
            with mock.patch.object(script, "ROOT", root), mock.patch.object(sys, "argv", argv), \
                    contextlib.redirect_stdout(output):
                script.main()
        return output.getvalue()

    def test_a_survivor_of_its_own_tests_does_not_run_the_whole_suite(self):
        tests = {"test_target": TEST, "test_hidden": HIDDEN_TEST}

        full = self.run_script(**tests)
        quick = self.run_script("--quick", **tests)

        self.assertRegex(full, r"killed +mutant_target\.py:6 ")
        self.assertNotIn("whole suite", full)
        self.assertRegex(quick, r"SURVIVED mutant_target\.py:6 ")
        self.assertIn("1 of the survivors did not run against the whole suite", quick)

    def test_a_file_that_no_test_imports_still_runs_the_whole_suite(self):
        output = self.run_script("--quick", test_hidden=HIDDEN_TEST)

        self.assertRegex(output, r"killed +mutant_target\.py:6 ")
        self.assertRegex(output, r"SURVIVED mutant_target\.py:2 ")
        self.assertNotIn("did not run against the whole suite", output)


# On a mutant of `same`, waits longer than any limit that the script can set from a fast run. It finds the module as
# `tests_importing` sees it or not, so the mutant waits in the first pass or in the whole suite.
HANG_TEST = """\
import time
import unittest


class HangTest(unittest.TestCase):
    def test_same(self):
        if not __import__("mutant_" + "target").same(1, 1):
            time.sleep(200)
            self.fail("nothing stopped the wait")
"""


# On a mutant of `same`, the test is slow and still passes.
SLOW_TEST = """\
import time
import unittest

import mutant_target


class SlowTest(unittest.TestCase):
    def test_same(self):
        if not mutant_target.same(1, 1):
            time.sleep(3)
"""


class TimeLimitTest(unittest.TestCase):
    def test_a_mutant_that_waits_ends_long_before_the_timeout(self):
        passes = {
            "first pass": {"test_target": "import mutant_target\n" + HANG_TEST},
            "whole suite": {"test_target": TEST.replace("mutant_target.same(1, 1)", "True"), "test_hang": HANG_TEST},
        }
        for name, tests in passes.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as folder:
                script = load_script()
                output = io.StringIO()
                root = make_root(folder, **tests)
                argv = ["mutation_sample.py", "mutant_target.py"]
                with mock.patch.object(script, "ROOT", root), mock.patch.object(sys, "argv", argv), \
                        mock.patch.object(script, "LIMIT_FLOOR", 5), \
                        mock.patch.object(script, "run_mutant", wraps=script.run_mutant) as run, \
                        contextlib.redirect_stdout(output):
                    script.main()

                self.assertRegex(output.getvalue(), r"TIMEOUT +mutant_target\.py:2 ")
                if name == "whole suite":  # the wait must be in the rerun, not in a first pass slowed by load
                    reruns = [call.args for call in run.call_args_list if call.args[2][1] == 2 and not call.args[3]]
                    self.assertEqual(len(reruns), 1, output.getvalue())

    def test_a_given_timeout_is_the_limit_of_each_run(self):
        outputs = []
        for options in ([], ["--timeout", "100"]):
            script = load_script()
            output = io.StringIO()
            with tempfile.TemporaryDirectory() as folder:
                root = make_root(folder, test_slow=SLOW_TEST)
                argv = ["mutation_sample.py", "mutant_target.py", *options]
                with mock.patch.object(script, "ROOT", root), mock.patch.object(sys, "argv", argv), \
                        mock.patch.object(script, "LIMIT_FLOOR", 1), mock.patch.object(script, "LIMIT_FACTOR", 0), \
                        contextlib.redirect_stdout(output):
                    script.main()
            outputs.append(output.getvalue())

        self.assertRegex(outputs[0], r"TIMEOUT +mutant_target\.py:2 ", "the script's limit is 1 second here")
        self.assertRegex(outputs[1], r"SURVIVED mutant_target\.py:2 ")

    def test_the_limit_follows_the_run_between_the_floor_and_300_seconds(self):
        time_limit = load_script().time_limit

        self.assertEqual(time_limit(1), 60)
        self.assertEqual(time_limit(20), 100)
        self.assertEqual(time_limit(100), 300)


# Leaves a file behind when it runs.
LATER_TEST = """\
import unittest
from pathlib import Path


class LaterTest(unittest.TestCase):
    def test_later(self):
        Path("later").touch()
"""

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
    git(root, "init", "-q")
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
        self.assertRegex(str(stop.exception.code), r"test_fails \([\w.]*FailingTest")
        self.assertNotIn("killed", output.getvalue())

    def test_a_timeout_on_the_unchanged_source_is_not_called_a_failed_test(self):
        script = load_script()
        with tempfile.TemporaryDirectory() as folder:
            root = make_root(folder, test_slow="import time\ntime.sleep(60)\n")
            with self.assertRaises(SystemExit) as stop:
                script.require_passing(root, ["tests.test_slow"], 1)

        self.assertIn("did not end within 1 seconds", str(stop.exception.code))

    def test_stops_when_the_tests_of_the_module_already_fail(self):
        self.assert_stops_and_counts_nothing_killed(
            test_target="import mutant_target\n" + FAILING_TEST)

    def test_stops_before_a_survivor_meets_a_suite_that_already_fails(self):
        # No test of the module fails a mutant, so the first one goes on to the whole suite.
        self.assert_stops_and_counts_nothing_killed(
            test_target="import mutant_target\n" + TEST.replace("mutant_target.same(1, 1)", "True"),
            test_other=FAILING_TEST)


# On a mutant of `same`, writes the marker file and waits until the marker is gone. Its child
# makes a `beats-*` file longer for as long as it runs, and also ends when the marker is gone.
WAITING_TEST = """\
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import mutant_target

CHILD = '''
import os, sys, time
from pathlib import Path
marker = Path(sys.argv[1])
end = time.monotonic() + 60
while marker.exists() and time.monotonic() < end:
    with open(marker.with_name(f"beats-{os.getpid()}"), "a") as beats:
        beats.write(".")
    time.sleep(0.02)
'''


class WaitingTest(unittest.TestCase):
    def test_same(self):
        if mutant_target.same(1, 1):
            return
        marker = Path(os.environ["MUTANT_MARKER"])
        marker.touch()
        subprocess.Popen([sys.executable, "-c", CHILD, str(marker)])
        if "FAIL_AT_ONCE" in os.environ:
            while not list(marker.parent.glob("beats-*")):
                time.sleep(0.02)
            self.fail("leaves its child running")
        deadline = time.monotonic() + 60
        with tempfile.TemporaryDirectory():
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

    def run_to_end(self, root, *arguments, **env):
        output, errors = self.start(root, *arguments, **env).communicate(timeout=60)
        return output + errors

    def assert_no_child_runs(self):
        """Each child of WAITING_TEST ran, and does not run any more."""

        sizes = {beats: beats.stat().st_size for beats in self.folder.glob("beats-*")}
        self.assertTrue(sizes, "no child ran")
        time.sleep(0.5)
        self.assertEqual({beats: beats.stat().st_size for beats in sizes}, sizes, "a child of a test still runs")

    def stop_during_a_mutant(self, stop, workers=1):
        """
        Stop the script while a test and its child run on a mutant in each worker.

        Return the files before, during and after.
        """

        # With two workers, the mutant of `differ` must wait too.
        waiting = WAITING_TEST.replace("same(1, 1):", "same(1, 1) and not mutant_target.differ(1, 1):")
        root = self.make_root(test_target=waiting if workers == 2 else WAITING_TEST)
        self.addCleanup(self.marker.unlink, missing_ok=True)  # ends the processes that a stopped script leaves
        before = files_of(root)
        process = self.start(root, "mutant_target.py", "--workers", str(workers))
        deadline = time.monotonic() + 60
        while len(list(self.folder.glob("beats-*"))) < workers:
            self.assertIsNone(process.poll(), "the script ended before the test ran on a mutant")
            self.assertLess(time.monotonic(), deadline, "no test ran on a mutant")
            time.sleep(0.02)
        during = files_of(root)
        stop(process)
        process.wait(timeout=30)
        return before, during, files_of(root)

    def assert_leaves_the_working_tree_as_it_was(self, stop):
        before, during, after = self.stop_during_a_mutant(stop)
        self.assertEqual(during, before, "a mutant was written into the working tree")
        self.assertEqual(after, before)

    def test_sigterm_leaves_the_working_tree_as_it_was(self):
        self.assert_leaves_the_working_tree_as_it_was(subprocess.Popen.terminate)

    def test_sigkill_leaves_the_working_tree_as_it_was(self):
        self.assert_leaves_the_working_tree_as_it_was(subprocess.Popen.kill)

    @unittest.skipIf(os.name == "nt", "Windows: these signals cannot be sent to one process")
    def test_each_stop_signal_stops_the_tests_and_removes_the_copy(self):
        # Ctrl+C, a closed terminal, `kill` or `timeout`, and Ctrl+\.
        for number in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM, signal.SIGQUIT):
            with self.subTest(number.name):
                self.setUp()
                # A shell starts `command &` with SIGINT ignored, and a child inherits that but not a handler.
                for name in {signal.SIGINT, number}:
                    self.addCleanup(signal.signal, name, signal.signal(name, signal.default_int_handler))

                def stop(process, number=number):
                    process.send_signal(number)
                    time.sleep(0.005)
                    process.send_signal(number)  # a second one must not break off the clean-up

                before, _, after = self.stop_during_a_mutant(stop)

                self.assert_no_child_runs()
                self.assertEqual(after, before)
                self.assertEqual(list(self.temp.iterdir()), [], "the copy or a folder of the test is still there")

    @unittest.skipIf(os.name == "nt", "Windows: this signal cannot be sent to one process")
    def test_ctrl_c_stops_the_tests_of_every_worker_and_removes_every_copy(self):
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))

        before, during, after = self.stop_during_a_mutant(lambda process: process.send_signal(signal.SIGINT), workers=2)

        self.assert_no_child_runs()
        self.assertEqual((during, after), (before, before))
        self.assertEqual(list(self.temp.iterdir()), [], "a copy or a folder of a test is still there")

    @unittest.skipIf(os.name == "nt", "Windows: a killed test leaves its temporary folder")
    def test_an_error_in_one_worker_stops_the_tests_of_the_other(self):
        # A shell starts `command &` with SIGINT ignored: the waiting test would then not remove its folder.
        self.addCleanup(signal.signal, signal.SIGINT, signal.signal(signal.SIGINT, signal.default_int_handler))
        # The mutant of `differ` survives, and the whole suite already fails, while the mutant of `same` waits.
        fails_late = FAILING_TEST.replace("import unittest\n", "import os\nimport time\nimport unittest\nfrom pathlib import Path\n")
        fails_late = fails_late.replace("        self.fail", """\
        deadline = time.monotonic() + 30
        while not list(Path(os.environ["MUTANT_MARKER"]).parent.glob("beats-*")) and time.monotonic() < deadline:
            time.sleep(0.02)
        self.fail""")
        root = self.make_root(test_target=WAITING_TEST, test_other=fails_late)
        self.addCleanup(self.marker.unlink, missing_ok=True)

        output = self.run_to_end(root, "mutant_target.py", "--workers", "2")

        self.assertIn("fail on the unchanged source (the whole suite)", output)
        self.assertNotIn("Traceback", output)
        self.assertTrue(self.marker.exists(), "the mutant of `same` must still wait")
        self.assert_no_child_runs()
        self.assertEqual(list(self.temp.iterdir()), [], "a copy or a folder of a test is still there")

    def test_two_workers_give_each_mutant_the_verdict_that_one_gives(self):
        # Every second constant has a test. Workers that shared a copy would test each other's mutants.
        count = 12
        test = ("import time\nimport unittest\n\nimport numbers_target\n\n\nclass NumbersTest(unittest.TestCase):\n"
                "    def test_numbers(self):\n        time.sleep(0.1)\n"
                f"        for n in range(0, {count}, 2):\n"
                "            self.assertEqual(getattr(numbers_target, f'N{n}'), n)\n")
        root = self.make_root(test_target=TEST, test_numbers=test)
        (root / "numbers_target.py").write_text("".join(f"N{n} = {n}\n" for n in range(count)), encoding="utf-8")

        one, two = (self.run_to_end(root, "numbers_target.py", "mutant_target.py", "--workers", workers).splitlines()
                    for workers in "12")

        self.assertCountEqual(two, one)
        self.assertEqual(one[-1], "7 of 14 mutants killed (50%), 7 survived")

    def test_a_file_that_a_mutant_leaves_behind_does_not_kill_the_mutants_of_the_next_file(self):
        leaves = TEST.replace("        self.assertTrue", "        if not mutant_target.same(1, 1):\n"
                              "            open('left', 'w').close()\n        self.assertTrue")
        fails_then = "import os\nimport unittest\n\nimport second\n\n\nclass LeftTest(unittest.TestCase):\n"
        fails_then += "    def test_left(self):\n        self.assertFalse(os.path.exists('left'), second)\n"
        root = self.make_root(test_target=leaves, test_second=fails_then)
        (root / "second.py").write_text("ON = True\n", encoding="utf-8")

        output = self.run_to_end(root, "mutant_target.py", "second.py")

        self.assertNotIn("killed   second.py", output)
        self.assertIn("fail on the unchanged source (tests.test_second)", output)

    def test_fewer_than_one_worker_is_refused(self):
        root = self.make_root(test_target=TEST)

        self.assertIn("--workers must be at least 1", self.run_to_end(root, "mutant_target.py", "--workers", "0"))

    @unittest.skipIf(os.name == "nt", "Windows has no process groups")
    def test_a_signal_while_the_tests_start_stops_them(self):
        script = load_script()
        started = []

        def start_and_signal(*arguments, **options):
            started.append(subprocess_popen(*arguments, **options))
            script.note_signal(signal.SIGTERM, None)
            return started[0]

        subprocess_popen = subprocess.Popen
        with tempfile.TemporaryDirectory() as folder:
            root = make_root(folder, test_slow="import time\ntime.sleep(60)\n")
            with mock.patch.object(script.subprocess, "Popen", start_and_signal), self.assertRaises(SystemExit) as stop:
                script.tests_fail(root, ["tests.test_slow"], 60)

        self.assertEqual(stop.exception.code, 128 + signal.SIGTERM)
        self.assertIsNotNone(started[0].returncode, "the tests still run")

    @unittest.skipIf(os.name == "nt", "Windows has no SIGHUP")
    @unittest.skipIf(sys.implementation.name == "pypy", "PyPy does not tell a program that it inherited an ignored signal")
    def test_a_run_under_nohup_goes_on_when_the_terminal_closes(self):
        self.addCleanup(signal.signal, signal.SIGHUP, signal.signal(signal.SIGHUP, signal.SIG_IGN))

        def close_terminal(process):
            process.send_signal(signal.SIGHUP)
            time.sleep(0.5)
            self.assertIsNone(process.poll(), "nohup makes the script ignore a closed terminal")
            process.kill()

        self.stop_during_a_mutant(close_terminal)

    def test_a_mutant_that_times_out_leaves_no_child_of_its_test(self):
        root = self.make_root(test_target=WAITING_TEST)
        self.addCleanup(self.marker.unlink, missing_ok=True)

        output = self.run_to_end(root, "mutant_target.py", "--timeout", "5")

        self.assertRegex(output, r"TIMEOUT +mutant_target\.py:2 ")
        self.assertIn("1 of 2 mutants killed (50%), 1 of them by the timeout, 1 survived", output)
        self.assert_no_child_runs()

    @unittest.skipIf(os.name == "nt", "Windows: the children of a process that has ended cannot be found")
    def test_a_mutant_that_fails_a_test_leaves_no_child_of_it(self):
        root = self.make_root(test_target=WAITING_TEST)
        self.addCleanup(self.marker.unlink, missing_ok=True)

        output = self.run_to_end(root, "mutant_target.py", FAIL_AT_ONCE="1")

        self.assertRegex(output, r"killed +mutant_target\.py:2 ")
        self.assert_no_child_runs()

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

    def test_a_file_that_is_not_python_stops_the_script_before_any_test(self):
        root = self.make_root(test_target=TEST)
        # Text, a NUL byte (ValueError on Python 3.10) and bytes that are not UTF-8.
        for name, data in {"notes.md": b"# Some notes\n\nNot code.\n", "nul.py": b"x = 1\0\n", "latin.py": b"x = '\xe9'\n"}.items():
            (root / name).write_bytes(data)
            with self.subTest(name):
                process = self.start(root, "mutant_target.py", name)
                output, errors = process.communicate(timeout=60)
                self.assertEqual(process.returncode, 1)
                self.assertIn(f"{name} cannot be read as UTF-8 Python source", errors)
                self.assertNotIn("Traceback", errors)
                self.assertEqual(output, "", "a file that is not Python must stop the script before any mutant runs")

    def test_a_mutant_after_a_form_feed_is_printed_with_its_own_line(self):
        # str.splitlines() also ends a line at a form feed; Python and git do not.
        root = self.make_root(test_target=TEST)
        (root / "mutant_target.py").write_text("\f\n" + TARGET, encoding="utf-8")

        output = self.run_to_end(root)

        self.assertRegex(output, r"killed +mutant_target\.py:3 compare +return a == b  <- test_same ")


class CopyTest(unittest.TestCase):
    def test_the_copy_holds_uncommitted_and_untracked_files_but_no_ignored_ones(self):
        script = load_script()
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as copy:
            root = make_root(folder, test_target=TEST)
            (root / ".gitignore").write_text("output/\n", encoding="utf-8")
            (root / "deleted.py").write_text("", encoding="utf-8")
            git(root, "add", ".")
            (root / "deleted.py").unlink()
            (root / "mutant_target.py").write_text("changed = 1\n", encoding="utf-8")
            (root / "new.py").write_text("new = 1\n", encoding="utf-8")
            (root / "deep" / "folder").mkdir(parents=True)
            (root / "deep" / "folder" / "file.txt").write_text("deep", encoding="utf-8")
            (root / "output").mkdir()
            (root / "output" / "wizsat.db").write_text("", encoding="utf-8")
            expected = {name: data for name, data in files_of(root).items() if not name.startswith((".git/", "output/"))}
            with mock.patch.object(script, "ROOT", root):
                script.copy_tree(Path(copy))

            self.assertEqual(files_of(Path(copy)), expected)

    @unittest.skipIf(os.name == "nt", "Windows needs a privilege to make a link")
    def test_a_link_to_a_folder_is_copied_as_a_link(self):
        # A linked frontend/node_modules is such a link, and git lists it as one untracked file.
        script = load_script()
        with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory() as copy:
            root = make_root(folder)
            (root / "link").symlink_to("tests", target_is_directory=True)
            with mock.patch.object(script, "ROOT", root):
                script.copy_tree(Path(copy))

            self.assertEqual(os.readlink(Path(copy) / "link"), "tests")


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

# A statement that is only a call: on one line, over several lines, awaited and alone in its block.
CALLS = """\
async def run(work, items):
    '''A docstring.'''
    work.add(1)
    total = work.count()
    work.add(
        total,
        2,
    )
    if items:
        await work.stop()
    return len(items)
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

    def test_a_changed_statement_that_is_only_a_call_is_removed(self):
        self.write("calls.py", CALLS)

        _, mutants = self.run_script("--since", "HEAD", "calls.py")

        removed = [mutant for mutant in mutants if mutant.endswith(" call")]
        self.assertCountEqual(removed, ["calls.py:3 call", "calls.py:5 call", "calls.py:10 call"])

    def test_the_mutant_of_a_call_leaves_pass_in_its_place(self):
        script = load_script()
        sites = [site for site in script.mutation_sites(CALLS, each_operator=True) if site[0] == "call"]

        mutants = {site[1]: script.mutate(CALLS, site) for site in sites}

        self.assertEqual(sorted(mutants), [3, 5, 10])
        for mutant in mutants.values():
            ast.parse(mutant)
        self.assertNotIn("add(1)", mutants[3])
        self.assertNotIn("add(total, 2)", mutants[5])
        self.assertIn("add(1)", mutants[5])
        self.assertRegex(mutants[10], r"if items:\n +pass\n")

    def test_only_a_changed_call_is_removed(self):
        self.write("calls.py", CALLS)
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "calls")
        self.write("calls.py", CALLS.replace("        total,\n", "        total + 0,\n"))

        output, mutants = self.run_script("--since", "HEAD", "calls.py")

        self.assertEqual([mutant for mutant in mutants if mutant.endswith(" call")], ["calls.py:6 call"])
        self.assertIn("work.add(total + 0, 2)", output)

    def test_the_default_mode_removes_no_call(self):
        sites = load_script().mutation_sites(CALLS)

        self.assertNotIn("call", {site[0] for site in sites})

    def test_the_removed_calls_are_counted_and_split_into_parts(self):
        self.write("calls.py", "".join(f"work_{n}()\n" for n in range(5)))
        run = ("--since", "HEAD", "calls.py")

        count, _ = self.run_script(*run, "--per-module", "0")
        parts = [self.run_script(*run, "--part", f"{number}/2")[1] for number in (1, 2)]

        self.assertIn("calls.py: 5 places", count)
        self.assertCountEqual(sum(parts, []), [f"calls.py:{line} call" for line in range(1, 6)])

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

    def test_the_parts_together_test_every_place_once(self):
        # 7 + 1 + 3 places: the parts are even over all files, not only within each one.
        for name, count in (("one.py", 7), ("two.py", 1), ("three.py", 3)):
            self.write(name, "".join(f"N{n} = {n}\n" for n in range(count)))
        run = ("--since", "HEAD", "one.py", "two.py", "three.py")

        _, every = self.run_script(*run)
        parts = [self.run_script(*run, "--part", f"{number}/3")[1] for number in (1, 2, 3)]

        self.assertEqual(len(every), 11)
        self.assertCountEqual(sum(parts, []), every)
        self.assertEqual(sorted(map(len, parts)), [3, 4, 4])

    def test_the_order_and_a_repeat_of_the_files_do_not_change_a_part(self):
        for name in ("one.py", "two.py"):
            self.write(name, "A = 1\nB = 2\nC = 3\n")
        run = ("--since", "HEAD", "--part", "1/2")

        _, listed = self.run_script(*run, "one.py", "two.py")
        _, reversed_and_repeated = self.run_script(*run, "two.py", "one.py", "two.py")

        self.assertEqual(len(listed), 3)
        self.assertEqual(reversed_and_repeated, listed)

    def test_a_part_says_which_part_it_is_also_when_it_is_empty(self):
        self.write("one.py", "A = 1\nB = 2\n")
        for part, tested in (("1/3", 1), ("3/3", 0)):
            output, _ = self.run_script("--since", "HEAD", "one.py", "--part", part)
            self.assertIn(f"part {part}: {tested} of 2 places", output)

    def test_a_part_that_does_not_exist_stops_the_script(self):
        for part in ("0/3", "4/3", "1/0", "2", "a/b", "-1/3", "1/2/3"):
            with self.subTest(part), contextlib.redirect_stderr(io.StringIO()) as error, \
                    self.assertRaises(SystemExit):
                self.run_script("--since", "HEAD", "mutant_target.py", f"--part={part}")
            self.assertIn("argument --part", error.getvalue())

    def test_a_count_runs_no_test(self):
        self.write("mutant_target.py", TARGET + "N = 1\n")

        output, mutants = self.run_script("--since", "HEAD", "mutant_target.py", "--per-module", "0")

        self.assertIn("mutant_target.py: 1 places for a mutant", output)
        self.assertEqual(mutants, [])
        self.checked.assert_not_called()

    def test_the_line_of_a_place_is_the_line_of_its_operator(self):
        self.write("conditions.py", CONDITIONS.replace("and third", "and not third"))
        _, operator_changed = self.run_script("--since", "HEAD", "conditions.py")
        self.write("conditions.py", CONDITIONS.replace("return (first", "return (not first  # and"))
        _, only_operand_changed = self.run_script("--since", "HEAD", "conditions.py")

        self.assertCountEqual(operator_changed, ["conditions.py:4 and/or", "conditions.py:4 drop"])
        self.assertEqual(only_operand_changed, ["conditions.py:2 drop"], "the operator did not change")

    def test_a_new_condition_without_a_test_survives(self):
        # #677: the old test of `second` also catches the swap of the new `and`.
        two = "def ready(first, second, third=True):\n    return (first\n            and second\n            )\n"
        self.write("conditions.py", two)
        test = "import unittest\n\nimport conditions\n\n\nclass ReadyTest(unittest.TestCase):\n    def test_ready(self):\n"
        test += "        self.assertTrue(conditions.ready(1, 1))\n        self.assertFalse(conditions.ready(1, 0))\n"
        self.write("tests/test_conditions.py", test)
        git(self.root, "add", ".")
        git(self.root, "commit", "-q", "-m", "two conditions")
        self.write("conditions.py", two.replace("            )", "            and third)"))

        output, mutants = self.run_script("--since", "HEAD", "conditions.py", real_tests=True)

        self.assertCountEqual(mutants, ["conditions.py:4 and/or", "conditions.py:4 drop"])
        self.assertIn("killed   conditions.py:4 and/or", output)
        self.assertIn("SURVIVED conditions.py:4 drop     `third` from: and third)", output)

    def dropped(self, source, changed):
        """The source after each `drop` mutant for these changed lines, as ast.unparse writes it."""

        script = load_script()
        sites = script.mutation_sites(source, each_operator=True)
        mutants = [script.mutate(source, site) for site in sites if site[0] == "drop" and script.is_changed(site, changed)]
        return [ast.unparse(ast.parse(mutant)) for mutant in mutants]

    def test_a_mutant_drops_only_a_condition_in_a_changed_line(self):
        source = "x = (a\n     or b\n     or not c)\n"
        self.assertEqual(self.dropped(source, {1}), ["x = b or not c"])
        self.assertEqual(self.dropped(source, {3}), ["x = a or b"])
        self.assertEqual(self.dropped("x = (a and\n     b)\n", {2}), ["x = a"])
        self.assertEqual(self.dropped("x = not (a or f(b,\n               c))\n", {2}), ["x = not a"])
        # An `or` inside a call does not make the call a group of conditions.
        source = "x = (a and any(\n     b or c\n     for b in d))\n"
        self.assertEqual(self.dropped(source, {3}), ["x = a"])

    def test_a_group_of_conditions_is_dropped_only_when_all_of_it_changed(self):
        source = "x = (a\n     and not (b\n              or c))\n"
        self.assertEqual(self.dropped(source, {3}), ["x = a and (not b)"], "`b` did not change")
        self.assertCountEqual(self.dropped(source, {2, 3}), ["x = a", "x = a and (not b)", "x = a and (not c)"])

    def test_the_default_mode_drops_no_condition(self):
        kinds = {site[0] for site in load_script().mutation_sites(CONDITIONS)}
        self.assertEqual(kinds, {"and/or"})

    def test_and_before_or_gets_its_own_mutant(self):
        # Both expressions start at `a`, and only the inner one has its operator in line 1.
        source = "x = (a and b\n     or c)\n"
        script = load_script()

        mutants = {script.mutate(source, site): site[4] for site in script.mutation_sites(source)}

        self.assertEqual(mutants, {"x = (a or b) or c": [1], "x = (a and b) and c": [2]})

    def test_with_since_a_mutant_swaps_only_one_operator(self):
        source = "x = (a and b\n     and c\n     and d)\n"
        script = load_script()

        mutants = {site[4][0]: script.mutate(source, site) for site in script.mutation_sites(source, each_operator=True)
                   if site[0] == "and/or"}
        whole = [script.mutate(source, site) for site in script.mutation_sites(source)]

        # Through ast, so that a bracket without meaning makes no difference.
        expected = {1: "x = a or (b and c and d)", 2: "x = (a and b) or (c and d)", 3: "x = (a and b and c) or d"}
        self.assertEqual({line: ast.dump(ast.parse(text)) for line, text in mutants.items()},
                         {line: ast.dump(ast.parse(text)) for line, text in expected.items()})
        self.assertEqual(whole, ["x = a or b or c or d"])

    def test_a_place_in_a_multi_line_f_string_has_a_line(self):
        # Python 3.10 gives wrong columns there (`pypy3 -m unittest tests.test_mutation_sample`).
        source = 'y = f"""a\n{a and\n b}\n{c ==\n 1}\n"""\n'
        for each_operator in (False, True):
            for site in load_script().mutation_sites(source, each_operator):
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

    def test_a_form_feed_does_not_add_a_changed_line(self):
        self.write("new_module.py", "\f\nx = 1\n")

        output, _ = self.run_script("--since", "HEAD", "new_module.py")

        self.assertIn("in the 2 lines changed", output)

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
            script = load_script()
            with mock.patch.object(script, "ROOT", self.root), self.assertRaises(subprocess.CalledProcessError):
                script.changed_lines("HEAD", outside, TARGET)

    def test_an_edit_during_the_run_does_not_move_the_changed_lines(self):
        # The copy holds the files of the start, and git compares the working tree, which can change later.
        self.write("conditions.py", CONDITIONS.replace("and third", "and not third"))
        self.write("mutant_target.py", TARGET.replace("a == b", "b == a"))

        def edit(*_):
            self.write("conditions.py", "# new\n# lines\n" + CONDITIONS.replace("and third", "and not third"))

        script = load_script()
        output = io.StringIO()
        argv = ["mutation_sample.py", "--since", "HEAD", "mutant_target.py", "conditions.py"]
        with mock.patch.object(script, "ROOT", self.root), mock.patch.object(sys, "argv", argv), \
                mock.patch.object(script, "require_passing", edit), \
                mock.patch.object(script, "tests_fail", return_value=True), contextlib.redirect_stdout(output):
            script.main()

        self.assertIn("killed   conditions.py:4 and/or", output.getvalue())

    def test_without_since_the_sample_is_the_one_of_the_whole_file(self):
        # The output of the script before `--since` existed, for these arguments.
        self.write("conditions.py", CONDITIONS + "".join(f"N{n} = {n}\n" for n in range(20)))

        _, mutants = self.run_script("mutant_target.py", "conditions.py", "--seed", "3")

        self.assertEqual(mutants, WHOLE_FILE_SAMPLE)


if __name__ == "__main__":
    unittest.main()
