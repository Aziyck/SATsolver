"""scripts/compare_solvers.py: the comparison set, its download and the shuffle (SOLT-1, #879), the runner (SOLT-2, #880),
the two interpreters with the peak memory (SOLT-3, #881), the pilot (SOLT-4, #882), the pass mark run (SOLT-5, #883),
and the reference solver rows (SOLT-10, #888)."""

import ast
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import pysat

from problems import build_problem
from sat_core import solver_process
from sat_core.models import STATUS_ERROR, STATUS_SAT, STATUS_TIMEOUT, STATUS_UNKNOWN, STATUS_UNSAT, SolveResult
from sat_core.solver_registry import SOLVER_PYTHON_ENV, all_solvers, run_solver
from sat_web.data_lock import holding
from scripts import compare_solvers
from scripts.compare_solvers import MARK_RULES, ComparisonError, FormulaError, Run, cnf_sha256, compare, download, load_formula, mark_report, mark_runs, mark_seeds, pilot_report, pilot_runs, shuffled
from scripts.comparison_set import LIMIT_SECONDS, MAIN_SET, OTHER_SIZES, SHUFFLES, SMALL_SET, Encoded, Entry, Satlib
from tests.fake_python import write_fake_python

FIRST = [[1, -2], [2, 3], [-1, -3]]
SECOND = [[1, 2], [-1, 2]]


def satlib_entry(file, clauses):
    return Entry(file.removesuffix(".cnf"), Satlib("RND3SAT/tiny.tar.gz", file), STATUS_SAT, cnf_sha256(clauses))


ENTRIES = (satlib_entry("first.cnf", FIRST), satlib_entry("second.cnf", SECOND))


def cnf(clauses):
    """The text of a SATLIB file, with the "%" end marker that its random formulas have."""
    lines = "".join(" ".join(map(str, clause)) + " 0\n" for clause in clauses)
    return f"c a comment\np cnf 3 {len(clauses)}\n{lines}%\n0\n".encode()


def archive(files):
    """A .tar.gz whose files stand in a folder, as in most SATLIB archives."""
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as tar:
        for name, content in files.items():
            info = tarfile.TarInfo(f"some/folder/{name}")
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return data.getvalue()


class ComparisonSetTests(unittest.TestCase):
    def test_every_entry_has_a_known_status_and_its_own_name_and_formula(self):
        others = {name: entries for sizes in OTHER_SIZES.values() for name, entries in sizes.items()}
        entries = {entry.name: entry for family in (*MAIN_SET.values(), *SMALL_SET.values(), *others.values()) for entry in family}
        # A result file tells formulas apart by their name, so two sets may share a formula but not a name.
        formulas = {(entry.name, entry.cnf_sha256) for family in (*MAIN_SET.values(), *SMALL_SET.values(), *others.values()) for entry in family}
        self.assertEqual(len(formulas), len(entries))
        for families in (MAIN_SET, SMALL_SET):
            listed = [entry for family in families.values() for entry in family]
            self.assertEqual(len({entry.name for entry in listed}), len(listed))
        self.assertEqual(len({entry.cnf_sha256 for entry in entries.values()}), len(entries))
        for entry in entries.values():
            self.assertIn(entry.status, (STATUS_SAT, STATUS_UNSAT), entry.name)
            self.assertRegex(entry.cnf_sha256, re.compile(r"\A[0-9a-f]{64}\Z"), entry.name)

    def test_the_list_holds_the_choice_of_the_owner(self):
        self.assertEqual(
            {family: len(entries) for family, entries in MAIN_SET.items()},
            {
                "Random 3-SAT, 200 variables": 50,
                "Random 3-SAT, 150 variables": 50,
                "Flat graph colouring": 50,
                "Logistics planning": 4,
                "Sudoku 25x25, 40% givens": 10,
                "3-colouring, 250 nodes, degree 4.6": 50,
                "Clique of 6, 40 nodes, degree 12": 50,
                "Hamiltonian path, 25 nodes, degree 4.5": 50,
            },
        )
        self.assertEqual({len(entries) for entries in SMALL_SET.values()}, {10})
        self.assertIn("Sudoku 16x16, 50% givens", SMALL_SET)
        self.assertIn("Hamiltonian path, 14 nodes, degree 3", SMALL_SET)
        self.assertEqual((LIMIT_SECONDS, SHUFFLES), (120, {"Logistics planning": 12}))

    def test_our_encoders_still_build_the_listed_formulas_without_any_satlib_file(self):
        # One entry of each family, because a 25x25 Sudoku takes a second: load_formula checks the others when they are used.
        with tempfile.TemporaryDirectory() as folder:
            for family in (*MAIN_SET.values(), *SMALL_SET.values(), *(entries for sizes in OTHER_SIZES.values() for entries in sizes.values())):
                if isinstance(family[0].source, Encoded):
                    with self.subTest(family[0].name):
                        self.assertTrue(load_formula(family[0], Path(folder)))

    def test_a_formula_that_differs_from_the_list_is_refused(self):
        changed = Entry("changed", Encoded("n_queens", {"size": 5}), STATUS_SAT, "0" * 64)
        with self.assertRaisesRegex(FormulaError, "changed"):
            load_formula(changed)


class DownloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "satlib"

    def download(self, reply):
        """Run download() with `reply` (bytes or an error) as the answer of the SATLIB server; return the URLs it asked for."""
        reply = {"return_value": io.BytesIO(reply)} if isinstance(reply, bytes) else {"side_effect": reply}
        with mock.patch.object(compare_solvers.urllib.request, "urlopen", **reply) as urlopen, contextlib.redirect_stdout(io.StringIO()):
            try:
                download(ENTRIES, self.folder)
            finally:
                self.urls = [call.args[0] for call in urlopen.call_args_list]

    def test_the_files_can_be_loaded_after_the_download(self):
        self.download(archive({"first.cnf": cnf(FIRST), "second.cnf": cnf(SECOND), "not listed.cnf": b"x"}))
        self.assertEqual(self.urls, ["https://www.cs.ubc.ca/~hoos/SATLIB/Benchmarks/SAT/RND3SAT/tiny.tar.gz"])
        self.assertEqual([load_formula(entry, self.folder) for entry in ENTRIES], [FIRST, SECOND])
        self.assertEqual(len(list(self.folder.iterdir())), 2)

    def test_a_second_download_fetches_nothing(self):
        self.download(archive({"first.cnf": cnf(FIRST), "second.cnf": cnf(SECOND)}))
        self.download(AssertionError("asked the server again"))
        self.assertEqual(self.urls, [])

    def test_a_changed_file_is_refused_and_named(self):
        for changed in (cnf([[1, 2], [-1, -2]]), b"p cnf 2 2\n1 two 0\n", b"\xff\xfe"):
            with self.subTest(changed), self.assertRaisesRegex(FormulaError, "second.cnf"):
                self.download(archive({"first.cnf": cnf(FIRST), "second.cnf": changed}))
            self.assertFalse((self.folder / "second.cnf").exists())

    def test_a_file_that_is_no_longer_in_the_archive_is_named(self):
        with self.assertRaisesRegex(FormulaError, "second.cnf"):
            self.download(archive({"first.cnf": cnf(FIRST)}))

    def test_an_unreachable_server_or_a_broken_archive_is_named(self):
        whole = archive({"first.cnf": cnf(FIRST), "second.cnf": cnf(SECOND)})
        for reply in (urllib.error.URLError("no network"), TimeoutError("too slow"), b"<html>moved</html>", whole[: len(whole) // 2]):
            with self.subTest(reply), self.assertRaisesRegex(FormulaError, "tiny.tar.gz"):
                self.download(reply)

    def test_a_file_changed_on_the_disk_is_refused_and_downloaded_again(self):
        whole = archive({"first.cnf": cnf(FIRST), "second.cnf": cnf(SECOND)})
        self.download(whole)
        (self.folder / "first.cnf").write_bytes(cnf(SECOND))
        with self.assertRaisesRegex(FormulaError, "first.cnf"):
            load_formula(ENTRIES[0], self.folder)
        self.download(whole)
        self.assertEqual(load_formula(ENTRIES[0], self.folder), FIRST)

    def test_a_missing_file_names_the_command_that_fetches_it(self):
        with self.assertRaisesRegex(FormulaError, "first.cnf.*--download"):
            load_formula(ENTRIES[0], self.folder)

    def test_the_command_ends_with_the_error(self):
        with (
            mock.patch.object(compare_solvers.urllib.request, "urlopen", side_effect=urllib.error.URLError("no network")),
            contextlib.redirect_stdout(io.StringIO()),
            mock.patch.object(compare_solvers, "SATLIB_FOLDER", self.folder),
            self.assertRaisesRegex(SystemExit, "uf200-860"),
        ):
            compare_solvers.main(["--download"])

    def test_a_folder_that_cannot_be_written_gives_one_line(self):
        self.folder.write_text("a file, not a folder")
        with mock.patch.object(compare_solvers, "SATLIB_FOLDER", self.folder), self.assertRaisesRegex(SystemExit, "satlib"):
            compare_solvers.main(["--download"])


class ShuffleTests(unittest.TestCase):
    CLAUSES = [[10203, -7], [7, 40, -10203], [-40], [7, -40], [40, 10203]]

    def test_the_copy_is_the_formula_with_other_names_and_another_order(self):
        copy, renamed = shuffled(self.CLAUSES, 1)
        self.assertEqual(sorted(renamed), [7, 40, 10203])
        self.assertEqual(sorted(renamed.values()), [1, 2, 3])
        # The names applied by hand: each literal keeps its sign.
        expected = [sorted(renamed[abs(lit)] * (1 if lit > 0 else -1) for lit in clause) for clause in self.CLAUSES]
        self.assertCountEqual([sorted(clause) for clause in copy], expected)

    def test_the_clauses_are_reordered(self):
        clauses = [[a] for a in range(1, 30)]
        copy, renamed = shuffled(clauses, 1)
        self.assertNotEqual(copy, [[renamed[a]] for a in range(1, 30)])

    def test_a_seed_gives_the_same_copy_on_every_machine_and_python(self):
        # CPython 3.13 and PyPy 3.10 gave this copy. Another one here means that old results cannot be repeated.
        self.assertEqual(shuffled(self.CLAUSES, 1), ([[-3, 1], [-2], [2, 1], [3, -2], [3, 2, -1]], {7: 3, 40: 2, 10203: 1}))

    def test_another_seed_gives_another_copy(self):
        clauses = [[a, b] for a in range(1, 9) for b in range(a + 1, 9)]
        copies = [shuffled(clauses, seed) for seed in range(5)]
        self.assertEqual(len({str(copy) for copy, _ in copies}), 5)
        self.assertEqual(len({str(renamed) for _, renamed in copies}), 5)

    def test_two_formulas_with_the_same_variables_get_different_names_from_one_seed(self):
        # Otherwise one lucky renaming moves all formulas of a family together, and their results are not independent.
        clauses = [[a, b] for a in range(1, 9) for b in range(a + 1, 9)]
        self.assertNotEqual(shuffled(clauses, 1)[1], shuffled(clauses[1:], 1)[1])

    def test_the_cnf_hash_and_the_seed_decide_the_copy(self):
        # The CNF hash ignores the order, so load_formula accepts this formula as the same one.
        other_order = [clause[::-1] for clause in reversed(self.CLAUSES)]
        self.assertEqual(cnf_sha256(other_order), cnf_sha256(self.CLAUSES))
        self.assertEqual(shuffled(other_order, 1), shuffled(self.CLAUSES, 1))

    def test_the_formula_itself_stays_as_it_is(self):
        clauses = [list(clause) for clause in self.CLAUSES]
        shuffled(clauses, 1)
        self.assertEqual(clauses, self.CLAUSES)


def queens(size, status):
    clauses = build_problem("n_queens", {"size": size}).clauses
    return Entry(f"queens{size}", Encoded("n_queens", {"size": size}), status, cnf_sha256(clauses))


QUEENS4 = queens(4, STATUS_SAT)
QUEENS3 = queens(3, STATUS_UNSAT)
RUNS = [Run(QUEENS4, 1, "cdcl"), Run(QUEENS3, 1, "cdcl", {"branching": "dlis"}), Run(QUEENS4, 1, "dpll")]


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "comparison" / "full.jsonl"
        environment = mock.patch.dict(os.environ)  # some tests set the interpreter of the solver child
        environment.start()
        self.addCleanup(environment.stop)
        self.set_pypy({"path": sys.executable, "version": "3.10.14"})  # so the tests need no real PyPy
        self.calls = []

    def set_pypy(self, found):
        """Make `found` the answer of find_pypy()."""
        pypy = mock.patch.object(compare_solvers, "find_pypy", return_value=found)
        pypy.start()
        self.addCleanup(pypy.stop)

    def compare(self, runs=RUNS, limit=20, solver=run_solver, path=None):
        """Run compare() with `solver` in the place of run_solver; self.calls gets the solver of each run that started."""

        def spy(clauses, name, *args, **kwargs):
            self.calls.append(name)
            return solver(clauses, name, *args, **kwargs)

        self.calls = []
        self.output = io.StringIO()
        with mock.patch.object(compare_solvers, "run_solver", spy), contextlib.redirect_stdout(self.output):
            compare(runs, limit, path or self.path)

    def lines(self):
        return [json.loads(line) for line in self.path.read_text(encoding="ascii").splitlines()]

    def rows(self):
        return self.lines()[1:]

    def interrupted(self, finished):
        """Leave a result file with `finished` rows, as after Ctrl+C in the run that follows them."""

        def solver(*args, **kwargs):
            if len(self.calls) > finished:
                raise KeyboardInterrupt
            return run_solver(*args, **kwargs)

        with self.assertRaises(KeyboardInterrupt):
            self.compare(solver=solver)

    def test_the_file_starts_with_what_the_numbers_depend_on_and_has_one_row_for_each_run(self):
        self.compare()
        header, *rows = self.lines()
        self.assertEqual(header["limit_seconds"], 20)
        self.assertEqual(header["reference_solvers"], {"minisat22": "2.2", "cadical195": "1.9.5", "python_sat": pysat.__version__})
        # The options of a row hold only what it changes, so the header names the setting of each other option.
        self.assertEqual(sorted(header["solver_defaults"]), ["cdcl", "dpll", "probsat", "walksat"])
        # Not the whole dict: a new option must not break this test.
        self.assertLessEqual({"max_tries": 10, "max_flips": 100_000, "noise": 0.567, "adaptive_noise": False}.items(), header["solver_defaults"]["walksat"].items())
        self.assertEqual(header["solver_defaults"]["cdcl"]["restart_interval"], 100)
        for fact in ("git_commit", "os", "cpu_model", "ram_total_gb", "python_implementation", "python_version"):
            self.assertIn(fact, header)
        self.assertEqual([row["status"] for row in rows], [STATUS_SAT, STATUS_UNSAT, STATUS_SAT])
        self.assertEqual(rows[1]["run"], {"formula": "queens3", "shuffle_seed": 1, "solver": "cdcl", "options": {"branching": "dlis"}, "interpreter": "python"})
        self.assertGreater(rows[0]["elapsed"], 0)
        self.assertGreater(rows[0]["wall"], rows[0]["elapsed"])  # also the start of the child and the shuffle
        self.assertIn("conflicts", rows[0]["stats"])
        self.assertGreater(rows[0]["stats"]["peak_memory_mb"], 0)  # only a solver child reports it

    def test_each_run_uses_its_own_interpreter_and_its_row_names_it(self):
        pypy = write_fake_python(str(self.folder), line="3.10.14 [PyPy 7.3.17]")
        self.set_pypy({"path": pypy, "version": "3.10.14"})
        used = []

        def solver(*args, **kwargs):
            used.append(os.environ[SOLVER_PYTHON_ENV])
            os.environ[SOLVER_PYTHON_ENV] = sys.executable
            return run_solver(*args, **kwargs)

        # The setting says where PyPy is, so a second compare() in the same process needs it as it was.
        for number, setting in enumerate(("the setting", None), 1):
            os.environ.pop(SOLVER_PYTHON_ENV, None)
            if setting:
                os.environ[SOLVER_PYTHON_ENV] = setting
            self.compare([Run(QUEENS4, number, "cdcl", {}, name) for name in ("python", "pypy")], solver=solver)
            self.assertEqual(os.environ.get(SOLVER_PYTHON_ENV), setting)
        self.assertEqual(used, [sys.executable, pypy] * 2)
        self.assertEqual([row["run"]["interpreter"] for row in self.rows()], ["python", "pypy"] * 2)
        self.assertEqual(self.lines()[0]["pypy_version"], "3.10.14 [PyPy 7.3.17]")

    def test_without_pypy_or_when_started_by_pypy_nothing_runs(self):
        environment = {**compare_solvers.run_environment(), "python_implementation": "PyPy"}
        with mock.patch.object(compare_solvers, "run_environment", return_value=environment), self.assertRaisesRegex(ComparisonError, "CPython"):
            self.compare()
        self.set_pypy(None)
        os.environ[SOLVER_PYTHON_ENV] = "/old/pypy3"  # a wrong setting hides a PyPy on PATH, so the message names it
        with self.assertRaisesRegex(ComparisonError, "WIZSAT_SOLVER_PYTHON is '/old/pypy3'"):
            self.compare()
        self.assertEqual(self.calls, [])
        self.assertFalse(self.path.exists())

    def test_a_run_that_was_ended_at_the_limit_has_an_empty_peak_memory(self):
        # A margin this small ends the child at once, before it can report anything.
        with mock.patch.object(solver_process, "KILL_MARGIN_SECONDS", -1000):
            self.compare(RUNS[:1])
        self.assertEqual(self.rows()[0]["status"], STATUS_TIMEOUT)
        self.assertEqual(self.rows()[0]["stats"], {"baseline_memory_mb": None, "peak_memory_mb": None})

    def test_a_row_is_on_the_disk_before_the_next_run_starts(self):
        on_disk = []

        def solver(*args, **kwargs):
            on_disk.append(self.path.read_bytes().count(b"\n"))
            return run_solver(*args, **kwargs)

        self.compare(solver=solver)
        self.assertEqual(on_disk, [1, 2, 3])

    def test_the_same_command_continues_with_the_first_run_that_is_missing(self):
        self.interrupted(finished=1)
        before = self.path.read_bytes()
        self.compare()
        self.assertEqual(self.calls, ["cdcl", "dpll"])
        self.assertEqual(len(self.rows()), 3)
        self.assertTrue(self.path.read_bytes().startswith(before))
        self.compare()
        self.assertEqual(self.calls, [])

    def test_a_half_written_last_line_is_dropped_and_its_run_is_done_again(self):
        self.compare()
        whole = self.path.read_bytes()
        last = whole.rindex(b"\n", 0, -1) + 1
        for cut in (last + 1, last + 40, len(whole) - 1):  # the last one is a whole row without its line end
            with self.subTest(cut=cut):
                self.path.write_bytes(whole[:cut])
                self.compare()
                self.assertEqual(self.calls, ["dpll"])
                self.assertEqual(len(self.rows()), 3)
                self.assertTrue(self.path.read_bytes().startswith(whole[:last]))

    def test_a_half_written_first_line_starts_the_file_again(self):
        self.compare()
        self.path.write_bytes(self.path.read_bytes()[:30])
        self.compare()
        self.assertEqual(len(self.calls), 3)
        self.assertIn("limit_seconds", self.lines()[0])

    def test_a_broken_line_in_the_middle_is_named_and_nothing_is_lost(self):
        self.compare()
        broken = self.path.read_bytes().replace(b'{"run"', b"\0\0", 1)
        self.path.write_bytes(broken)
        with self.assertRaisesRegex(ComparisonError, "line 2 of .*full.jsonl"):
            self.compare()
        self.assertEqual(self.path.read_bytes(), broken)

    def test_another_limit_machine_or_code_is_named_and_stops_the_script(self):
        self.interrupted(finished=1)
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ComparisonError, "limit_seconds: 20 .*30"):
            self.compare(limit=30)
        environment = {**compare_solvers.run_environment(), "cpu_model": "Another CPU"}
        with (
            mock.patch.object(compare_solvers, "run_environment", return_value=environment),
            self.assertRaisesRegex(ComparisonError, "cpu_model: .*Another CPU"),
        ):
            self.compare()
        # Another PyPy release with the same Python version: its JIT differs, and so do its times.
        self.set_pypy({"path": write_fake_python(str(self.folder), line="3.10.14 [PyPy 7.3.16]"), "version": "3.10.14"})
        with self.assertRaisesRegex(ComparisonError, "pypy_version: .*PyPy 7.3.16"):
            self.compare()
        with mock.patch.object(compare_solvers, "code_sha256", return_value="0" * 64), self.assertRaisesRegex(ComparisonError, "code_sha256"):
            self.compare()
        self.assertEqual(self.calls, [])
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_commit_that_changes_only_other_files_lets_the_run_go_on(self):
        self.interrupted(finished=1)
        environment = {**compare_solvers.run_environment(), "git_commit": "0000000", "git_dirty": None}
        with mock.patch.object(compare_solvers, "run_environment", return_value=environment):
            self.compare()
        self.assertEqual(len(self.rows()), 3)

    def test_the_code_hash_changes_with_a_solver_and_not_with_a_guide(self):
        for folder in ("solvers", "sat_core", "scripts", "docs"):
            (self.folder / folder).mkdir()
        (self.folder / "solvers" / "cdcl.py").write_text("a")
        (self.folder / "docs" / "guide.md").write_text("a")
        with mock.patch.object(compare_solvers, "ROOT", self.folder):
            first = compare_solvers.code_sha256()
            (self.folder / "docs" / "guide.md").write_text("b")
            self.assertEqual(compare_solvers.code_sha256(), first)
            (self.folder / "solvers" / "cdcl.py").write_text("b")
            self.assertNotEqual(compare_solvers.code_sha256(), first)

    def test_a_solver_edited_during_a_run_stops_the_script_without_a_row(self):
        with (
            mock.patch.object(compare_solvers, "code_sha256", side_effect=["a", "a", "b"]),
            self.assertRaisesRegex(ComparisonError, "code changed"),
        ):
            self.compare()
        self.assertEqual(len(self.rows()), 1)

    def test_a_solver_that_crashes_gives_one_error_row_and_the_others_go_on(self):
        fake = write_fake_python(str(self.folder))  # its process ends without a result

        def solver(*args, **kwargs):
            if len(self.calls) == 2:
                os.environ[SOLVER_PYTHON_ENV] = fake
            return run_solver(*args, **kwargs)

        self.compare(solver=solver)
        self.assertEqual([row["status"] for row in self.rows()], [STATUS_SAT, STATUS_ERROR, STATUS_SAT])
        self.assertIn("fake-python", self.rows()[1]["error"])
        self.assertIn("fake-python", self.output.getvalue())
        self.compare()
        self.assertEqual(self.calls, [])
        self.assertIn("1 run ended as ERROR", self.output.getvalue())  # also when no run was left to do
        # The way out that the message names, for a solver that something else ended.
        lines = self.path.read_bytes().splitlines(keepends=True)
        self.path.write_bytes(b"".join(line for line in lines if b'"ERROR"' not in line))
        self.compare()
        self.assertEqual(len(self.calls), 1)
        self.assertNotIn("ERROR", self.output.getvalue())

    def test_a_run_that_reaches_the_limit_is_a_row_and_no_wrong_answer(self):
        self.compare([Run(queens(40, STATUS_SAT), 1, "dpll")], limit=0.01)
        self.assertEqual(self.rows()[0]["status"], STATUS_TIMEOUT)

    def test_the_answer_is_checked_against_the_original_formula(self):
        # A copy that lost clauses, as a wrong simplification would: its answer satisfies the copy only.
        def lossy(clauses, seed):
            copy, renamed = shuffled(clauses, seed)
            return [clause for clause in copy if min(clause) < 0], renamed

        with mock.patch.object(compare_solvers, "shuffled", lossy), self.assertRaisesRegex(ComparisonError, "queens4: the answer SAT does not satisfy .*cdcl"):
            self.compare()

    def test_an_answer_that_differs_from_the_known_status_ends_the_script_each_time(self):
        def solver(clauses, name, *args, **kwargs):
            result = run_solver(clauses, name, *args, **kwargs)
            if name == "dpll":
                result.status, result.solution = STATUS_UNSAT, None
            return result

        for expected in (["cdcl", "cdcl", "dpll"], []):  # the second time from the file alone
            with self.assertRaisesRegex(ComparisonError, "queens4: the answer is UNSAT, but the known status is SAT.*dpll"):
                self.compare([*RUNS, Run(QUEENS4, 2, "cdcl")], solver=solver)
            self.assertEqual(self.calls, expected)
        self.assertEqual(len(self.rows()), 3)

    def test_two_solvers_that_disagree_end_the_script_whatever_the_list_says(self):
        runs = [Run(queens(4, status), 1, solver) for status, solver in ((STATUS_SAT, "cdcl"), (STATUS_UNSAT, "dpll"))]
        with self.assertRaisesRegex(ComparisonError, "queens4"):
            self.compare(runs)

    def test_a_missing_satlib_file_does_not_hold_up_the_other_formulas(self):
        clauses = build_problem("n_queens", {"size": 4}).clauses
        missing = Entry("first", Satlib("tiny.tar.gz", "first.cnf"), STATUS_SAT, cnf_sha256(clauses))
        runs = [Run(missing, 1, "cdcl"), Run(missing, 1, "cdcl", {}, "pypy"), Run(QUEENS4, 1, "dpll")]
        with mock.patch.object(compare_solvers, "SATLIB_FOLDER", self.folder):
            with self.assertRaisesRegex(ComparisonError, "first.cnf"):
                self.compare(runs)
            self.assertEqual(self.calls, ["dpll"])
            output = self.output.getvalue()  # named at once, not only after a long night
            self.assertLess(output.index("first.cnf"), output.index("dpll"))
            self.assertEqual(output.count("first.cnf"), 1)  # one line for the formula, not one for each of its runs
            (self.folder / "first.cnf").mkdir()  # there, but it cannot be read
            with self.assertRaisesRegex(ComparisonError, "first.cnf"):
                self.compare([runs[0], Run(QUEENS4, 2, "dpll")])
            self.assertEqual(self.calls, ["dpll"])
            (self.folder / "first.cnf").rmdir()
            (self.folder / "first.cnf").write_bytes(cnf(clauses))
            self.compare(runs)
        self.assertEqual(self.calls, ["cdcl", "cdcl"])

    def test_the_command_runs_cdcl_and_the_reference_solvers_on_the_main_set_and_ends_with_the_error(self):
        with mock.patch.object(compare_solvers, "compare", side_effect=ComparisonError("queens4 is wrong")) as runner:
            with self.assertRaisesRegex(SystemExit, "queens4 is wrong"):
                compare_solvers.main(["--limit", "30"])
            self.assertEqual(runner.call_args.args[1], 30)
            with self.assertRaises(SystemExit):
                compare_solvers.main([])
        runs, limit, path = runner.call_args.args
        copies = [(entry, seed) for family, entries in MAIN_SET.items() for entry in entries for seed in range(1, 13 if family == "Logistics planning" else 2)]
        expected = [
            run
            for entry, seed in copies
            for run in (*(Run(entry, seed, "cdcl", interpreter=name) for name in ("python", "pypy")), *compare_solvers.reference_runs(entry, seed))
        ]
        self.assertEqual(runs, expected)
        self.assertEqual(limit, LIMIT_SECONDS)
        self.assertEqual(path.parent, compare_solvers.ROOT / "output" / "comparison")

    def test_a_second_copy_of_the_script_is_refused(self):
        folder = self.folder / "comparison"
        folder.mkdir()
        with (
            holding(folder, ""),
            mock.patch.object(compare_solvers, "RESULTS_FOLDER", folder),
            mock.patch.object(compare_solvers, "run_solver", side_effect=AssertionError("a second solver started")),
            self.assertRaisesRegex(SystemExit, "Another copy"),
        ):
            compare_solvers.main([])

    def test_a_limit_that_is_not_a_positive_number_is_refused(self):
        for limit in ("0", "-1", "nan", "inf", "x"):
            with self.subTest(limit), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                compare_solvers.main(["--limit", limit])

    def test_the_pilot_has_a_limit_of_ten_minutes_and_a_file_of_its_own(self):
        with (
            mock.patch.object(compare_solvers, "compare", return_value=[]) as runner,
            mock.patch.object(compare_solvers, "pilot_report", return_value="the report") as report,
            mock.patch.object(compare_solvers, "load_formula") as load,
            mock.patch.object(compare_solvers, "RESULTS_FOLDER", self.folder),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            compare_solvers.main(["--pilot"])
        runs, limit, path = runner.call_args.args
        self.assertEqual((runs, limit, path.name), (pilot_runs(), 600, "pilot.jsonl"))
        report.assert_called_once_with([])
        self.assertIn("the report", output.getvalue())
        # The result file cannot be read again after an edit of the list, so the report has a file too.
        self.assertEqual((self.folder / "pilot.md").read_text(), "the report\n")
        self.assertIn("uf250-03", [call.args[0].name for call in load.call_args_list])
        # Another limit would leave a file that the real pilot cannot continue.
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            compare_solvers.main(["--pilot", "--limit", "5"])

    def test_the_pilot_does_not_start_without_all_its_files(self):
        with (
            mock.patch.object(compare_solvers, "SATLIB_FOLDER", self.folder),
            mock.patch.object(compare_solvers, "compare", side_effect=AssertionError("the pilot started")),
            self.assertRaisesRegex(SystemExit, "uf200-01.cnf is missing.*--download"),
        ):
            compare_solvers.main(["--pilot"])

    def test_the_report_gets_the_rows_of_a_run_that_was_continued(self):
        self.interrupted(finished=1)
        with mock.patch.object(compare_solvers, "run_solver", run_solver), contextlib.redirect_stdout(io.StringIO()):
            rows = compare(RUNS, 20, self.path)
        self.assertEqual([row["run"] for row in rows], [run.identity for run in RUNS])


class PilotTests(unittest.TestCase):
    def test_the_pilot_covers_each_size_on_both_interpreters_and_does_no_run_twice(self):
        runs = pilot_runs()
        keys = [json.dumps(run.identity, sort_keys=True) for run in runs]
        self.assertEqual(len(set(keys)), len(keys))
        done = {(run.entry.name, run.solver, run.interpreter) for run in runs}
        for families, solvers in ((MAIN_SET, ("cdcl",)), (SMALL_SET, ("dpll", "cdcl"))):
            for family, entries in families.items():
                for size in (entries[:10], *OTHER_SIZES.get(family, {}).values()):
                    for entry in size:
                        for solver in solvers:
                            self.assertLessEqual({(entry.name, solver, "python"), (entry.name, solver, "pypy")}, done)
        # Each family that our own encoders make for the main set has another size.
        self.assertLessEqual({family for family, entries in MAIN_SET.items() if isinstance(entries[0].source, Encoded)}, set(OTHER_SIZES))
        self.assertIn(("uf200-01", "walksat", "pypy"), done)
        self.assertNotIn("uf200-011", {run.entry.name for run in runs})  # ten formulas of a family are enough for an estimate
        for run in runs:
            if run.solver in ("walksat", "probsat"):
                self.assertEqual((run.entry.status, run.options), (STATUS_SAT, {"random_seed": 1}))

    def report(self, main, small, others, times):
        """
        The report on sets of made-up formulas, which are UNSAT unless their name starts with "sat".
        `times`: (formula, solver) -> (seconds on CPython, on PyPy); 600 is a timeout.
        """

        def entries(name, number):
            status = STATUS_SAT if name.startswith("sat") else STATUS_UNSAT
            return tuple(Entry(f"{name}-{i}", Encoded("n_queens", {}), status, "") for i in range(number))

        def sets(sizes):
            return {name: entries(name, number) for name, number in sizes.items()}

        def row(run):
            seconds = times[run.entry.name.rsplit("-", 1)[0], run.solver][run.interpreter == "pypy"]
            status = STATUS_TIMEOUT if seconds == 600 else run.entry.status
            return {"run": run.identity, "status": status, "elapsed": seconds, "wall": seconds + 1, "stats": {}, "error": None, "wrong": None}

        with (
            mock.patch.object(compare_solvers, "MAIN_SET", sets(main)),
            mock.patch.object(compare_solvers, "SMALL_SET", sets(small)),
            mock.patch.object(compare_solvers, "OTHER_SIZES", {family: sets(sizes) for family, sizes in others.items()}),
        ):
            return pilot_report([row(run) for run in pilot_runs()])

    def cells(self, report, name):
        """The three cells (30, 60 and 120 s) of the line of a size."""
        line = next(line for line in report.splitlines() if line.startswith(f"| {name} |"))
        return [cell.strip() for cell in line.split("|")[2:-1]]

    def test_the_numbers_of_formulas_and_the_hours(self):
        report = self.report(
            {"slow": 10, "fast": 10, "middle": 10, "files": 4},
            {"tiny": 10},
            {},
            {
                ("slow", "cdcl"): (600, 99),
                ("fast", "cdcl"): (1, 1),
                ("middle", "cdcl"): (19, 9),
                ("files", "cdcl"): (1, 1),
                ("tiny", "cdcl"): (1, 1),
                ("tiny", "dpll"): (600, 9),
            },
        )
        # slow, one pass, 10 formulas x 3 versions x 2 CDCL rows: (30+1 + 30+1) s, (60+1 + 60+1) s and (120+1 + 99+1) s.
        self.assertEqual(self.cells(report, "slow"), ["1.03 h, take 10 (no size fits)", "2.03 h, take 10 (no size fits)", "3.68 h, take 10 (no size fits)"])
        # middle: (19+1 + 9+1) s = 30 s for a formula against 62, 122 and 221 s of the slow family.
        self.assertEqual(self.cells(report, "middle"), ["0.50 h, take 20", "0.50 h, take 40", "0.50 h, take 50"])
        self.assertEqual(self.cells(report, "fast"), ["0.07 h, take 50"] * 3)
        self.assertEqual(self.cells(report, "files"), ["0.07 h, take 4 x 12 shuffles"] * 3)
        # tiny: DPLL (30+1 + 9+1) s and CDCL (1+1) x 2 s, one row each, 10 formulas x 3 versions.
        self.assertEqual(self.cells(report, "tiny")[0], "0.38 h, take 10 (no size fits)")
        # The first pass at 30 s: slow 1.0333, middle 20 formulas 1.0, fast 50 formulas 0.3333, files 48 formulas 0.32, tiny 0.375.
        # The later ones have no timeouts: slow 0, tiny (9+1 + 1+1 + 1+1) x 30 s = 0.1167.
        self.assertIn("| 30 s | 3.1 h | 1.8 h | 6.6 h |", report)
        self.assertIn("| slow-0 | cdcl | TIMEOUT | UNSAT 99.00 s |", report)

    def test_only_cdcl_counts_twice_beside_the_local_search(self):
        times = {("sat", "cdcl"): (1, 1), ("sat", "walksat"): (10, 2), ("sat", "probsat"): (10, 2), ("tiny", "cdcl"): (1, 1), ("tiny", "dpll"): (1, 1)}
        report = self.report({"sat": 10}, {"tiny": 10}, {}, times)
        # A formula: CDCL (1+1 + 1+1) x 2 s, WalkSAT and ProbSAT (10+1 + 2+1) s each, so 36 s; 10 formulas x 3 versions.
        self.assertEqual(self.cells(report, "sat"), ["0.30 h, take 10"] * 3)

    def test_the_proposed_size_is_not_trivial_and_is_mostly_finished(self):
        report = self.report(
            {"trivial": 10, "hopeless": 10, "good": 10},
            {"dpll": 10},
            {"trivial": {"bigger": 3}, "hopeless": {"easier": 3}, "good": {"harder": 3}, "dpll": {"smaller": 3}},
            {
                ("trivial", "cdcl"): (0.07, 0.2),
                ("bigger", "cdcl"): (1, 1),
                ("hopeless", "cdcl"): (600, 100),
                ("easier", "cdcl"): (20, 5),
                ("good", "cdcl"): (5, 5),
                ("harder", "cdcl"): (9, 9),
                ("dpll", "dpll"): (100, 50),
                ("dpll", "cdcl"): (1, 1),
                ("smaller", "dpll"): (2, 1),
                ("smaller", "cdcl"): (1, 1),
            },
        )
        taken = {name: ["take" in cell for cell in self.cells(report, name)] for name in ("trivial", "bigger", "hopeless", "easier", "good", "harder", "dpll", "smaller")}
        self.assertEqual(
            taken,
            {
                "trivial": [False] * 3,
                "bigger": [True] * 3,
                "hopeless": [False] * 3,  # at 120 s only half of the runs finish
                "easier": [True] * 3,
                "good": [True] * 3,
                "harder": [False] * 3,
                "dpll": [False, False, True],
                "smaller": [True, True, False],
            },
        )

    def test_a_solver_that_died_costs_its_real_time_up_to_the_limit(self):
        def row(run):  # a dead child gives no time of its own: run_solver says 0.0
            return {"run": run.identity, "status": STATUS_ERROR, "elapsed": 0.0, "wall": 500.0}

        family = {"one": (Entry("formula", Encoded("n_queens", {}), STATUS_UNSAT, ""),)}
        with mock.patch.multiple(compare_solvers, MAIN_SET=family, SMALL_SET=family, OTHER_SIZES={}):
            report = pilot_report([row(run) for run in pilot_runs()])
        # 30, 60 and 120 s x 4 CDCL runs x 3 versions x 10 formulas.
        self.assertTrue(self.cells(report, "one")[0].startswith("1.00 h"), report)
        self.assertTrue(self.cells(report, "one")[2].startswith("4.00 h"), report)

    def test_a_local_search_that_gave_up_is_measured_again_and_a_timeout_is_not(self):
        rows = [{"status": status, "elapsed": elapsed} for status, elapsed in ((STATUS_UNKNOWN, 20), (STATUS_SAT, 31), (STATUS_TIMEOUT, 30), (STATUS_ERROR, 1))]
        self.assertEqual([compare_solvers._finished(row, 30) for row in rows], [True, False, False, False])


class MarkTests(unittest.TestCase):
    """The pass mark run of one CDCL option (SOLT-5, #883)."""

    def test_a_mark_run_covers_the_families_with_both_settings_taking_turns_and_two_checks(self):
        runs = mark_runs("target_phases")
        cpython = [run for run in runs if run.interpreter == "python"]
        self.assertEqual(runs, cpython + [run for run in runs if run.interpreter == "pypy"])  # CPython decides, so it runs first
        self.assertEqual(len(runs), 2 * len(cpython))
        # Off and on follow each other on the same copy.
        for off, on in zip(cpython[::2], cpython[1::2]):
            self.assertEqual((off.entry, off.shuffle_seed, off.solver), (on.entry, on.shuffle_seed, on.solver))
            self.assertEqual((off.options, on.options), ({"target_phases": False}, {"target_phases": True}))
        copies = {}  # (family, check) -> (formula, seed)
        for family, entries in MAIN_SET.items():
            names = {entry.name for entry in entries}
            for check, seeds in enumerate(mark_seeds(family)):
                copies[family, check] = [(run.entry.name, run.shuffle_seed) for run in cpython[::2] if run.entry.name in names and run.shuffle_seed in seeds]
        for (family, _), found in copies.items():
            with self.subTest(family):
                self.assertEqual(len(found), 20 if family.startswith("Sudoku") else 60)
                self.assertEqual(len(set(found)), len(found))
                self.assertEqual(len({name for name, _ in found}), 4 if family == "Logistics planning" else 10)
        for family in MAIN_SET:
            self.assertFalse(set(copies[family, 0]) & set(copies[family, 1]), family)
        self.assertEqual(len(cpython), 2 * sum(len(found) for found in copies.values()))

    def make_rows(self, option, family="Random 3-SAT, 200 variables", on=None, other="Random 3-SAT, 150 variables", off=None):
        """
        Made-up rows of two families. `on(family, check, formula number, interpreter)` gives
        (conflicts, seconds) or (conflicts, seconds, propagations) of the run with the option on;
        off is 100 conflicts in 1 s, or `off(family, formula number)`. 240 s is a timeout.
        """

        sets = {name: tuple(Entry(f"{name}-{i}", Encoded("n_queens", {}), STATUS_SAT, "") for i in range(10)) for name in (family, other)}

        def unpack(values):
            return (*values, None) if len(values) == 2 else values

        def row(run):
            name, number = run.entry.name.rsplit("-", 1)
            check = next(check for check, seeds in enumerate(mark_seeds(name)) if run.shuffle_seed in seeds)
            conflicts, seconds, props = unpack(off(name, int(number)) if off else (100, 1.0))
            if run.options[option]:
                conflicts, seconds, props = unpack(on(name, check, int(number), run.interpreter) if on else (100, 1.0))
            stats = {"conflicts": conflicts} if props is None else {"conflicts": conflicts, "propagations": props}
            status, stats = (STATUS_TIMEOUT, {}) if seconds == 240 else (STATUS_SAT, stats)
            if seconds is None:  # the solver process died
                status, stats, seconds = STATUS_ERROR, {}, 0.0
            return {"run": run.identity, "status": status, "elapsed": seconds, "wall": seconds, "stats": stats, "error": None, "wrong": None}

        with mock.patch.object(compare_solvers, "MAIN_SET", sets):
            return sets, [row(run) for run in mark_runs(option)]

    def report(self, option, family="Random 3-SAT, 200 variables", on=None, other="Random 3-SAT, 150 variables", off=None):
        sets, rows = self.make_rows(option, family=family, on=on, other=other, off=off)
        with mock.patch.object(compare_solvers, "MAIN_SET", sets):
            return mark_report(option, rows, 120)

    def verdict(self, report):
        return next(line for line in report.splitlines() if line.startswith("Verdict"))

    def row_cells(self, report, section, family, check):
        """The cells of one (family, check) line under `section` ("CPython" or "PyPy")."""
        in_section = False
        for line in report.splitlines():
            if line.startswith(section):
                in_section = True
            elif in_section and line.startswith(("CPython", "PyPy")):
                break
            elif in_section and line.startswith(f"| {family} | {check} |"):
                return [cell.strip() for cell in line.split("|")[1:-1]]
        raise AssertionError(f"no row for {section} / {family} / check {check}")

    def test_a_clear_gain_in_both_checks_passes(self):
        report = self.report("target_phases", on=lambda family, *_: (70, 0.7) if "200" in family else (100, 1.0))
        self.assertIn("PASS", self.verdict(report))
        # (70+1)/(100+1) is 29.7% fewer conflicts, and each pair says the same, so the interval has no width.
        self.assertIn("-29.7% [-29.7%, -29.7%]", report)

    def test_no_change_fails(self):
        for option in MARK_RULES:
            with self.subTest(option):
                self.assertIn("FAIL", self.verdict(self.report(option)))

    def test_the_interval_is_the_one_of_the_t_distribution(self):
        # 60 pairs, half with 2 times and half with 0.5 times the conflicts: the mean log is 0, its standard
        # deviation ln 2 x sqrt(60/59), and t(59) = 2.001, so the interval is exp(+-0.1807) - 1.
        report = self.report("rephase", on=lambda family, check, number, _: (201 if number % 2 else 49.5, 1.0))
        self.assertIn("+0.0% [-16.5%, +19.8%]", report)

    def test_a_gain_that_only_one_check_shows_does_not_count(self):
        report = self.report("target_phases", on=lambda family, check, *_: (70, 0.7) if "200" in family and check == 0 else (100, 1.0))
        self.assertIn("FAIL", self.verdict(report))

    def test_target_phases_counts_only_satisfiable_random_3sat_and_rephase_any_family(self):
        gain = lambda family, *_: (70, 0.7) if "150" in family else (100, 1.0)  # noqa: E731
        self.assertIn("FAIL", self.verdict(self.report("target_phases", on=gain)))
        self.assertIn("PASS", self.verdict(self.report("rephase", on=gain)))

    def test_rephase_needs_the_whole_interval_below_zero_and_target_phases_does_not(self):
        # Half of the formulas need 2 conflicts and half 2001 against 101 before: a big gain that could be luck.
        def noisy(family, check, number, interpreter):
            conflicts = (1 if number < 5 else 2000) if "200" in family else 100
            return conflicts, (conflicts + 1) / 101  # the same time per conflict

        self.assertIn("PASS", self.verdict(self.report("target_phases", on=noisy)))
        report = self.report("rephase", on=noisy)
        self.assertRegex(report, r"-3\d\.\d% \[-\d\d\.\d%, \+\d+\.\d%\]")
        self.assertIn("FAIL", self.verdict(report))

    def test_a_family_that_both_checks_find_clearly_worse_fails(self):
        def on(worse_checks):
            def values(family, check, *_):
                if "200" in family:
                    return 70, 0.7
                return (110, 1.1) if check in worse_checks else (100, 1.0)

            return values

        report = self.report("target_phases", on=on((0, 1)))
        self.assertIn("FAIL", self.verdict(report))
        self.assertIn("Random 3-SAT, 150 variables is clearly worse", report)
        self.assertIn("PASS", self.verdict(self.report("target_phases", on=on((1,)))))

    def test_more_than_5_percent_fewer_finished_runs_is_clearly_worse(self):
        # A formula has 6 copies in a check: 1 formula that no longer finishes is 6 of 60 runs.
        report = self.report("target_phases", on=lambda family, check, number, _: (70, 0.7) if "200" in family else (100, 240 if number == 0 else 1.0))
        self.assertIn("FAIL", self.verdict(report))
        self.assertIn("54/60", report)

    def test_a_gain_in_par_2_counts_on_a_family_with_unfinished_runs(self):
        # Off never finishes formula 0, so conflicts and time say nothing about it; PAR-2 counts it as 240 s against 1 s.
        report = self.report("rephase", on=lambda *_: (100, 1.0), off=lambda family, number: (100, 240 if number < 5 and "200" in family else 1.0))
        # The conflicts did not change, so the verdict must not say that they did.
        self.assertIn("less PAR-2", self.verdict(report))
        self.assertNotIn("fewer conflicts", self.verdict(report))

    def test_a_fixed_start_up_time_is_not_a_cost_per_conflict(self):
        # 20 ms to start and 0.4 ms for each conflict, with and without the option. A tiny family needs half the conflicts.
        def seconds(conflicts, start):
            return conflicts, start + conflicts * 0.0004

        report = self.report("rephase", on=lambda family, *_: seconds(15, 0.02) if "200" in family else seconds(5000, 0.02), off=lambda family, _: seconds(30, 0.02) if "200" in family else seconds(5000, 0.02))
        self.assertIn("PASS", self.verdict(report))

    def test_a_run_that_died_counts_as_unfinished(self):
        # A formula has 6 copies in a check: with all of them dead, 6 of 60 runs do not finish.
        def on(family, check, number, interpreter):
            if "150" in family and number == 0 and interpreter == "python":
                return 100, None
            return (70, 0.7) if "200" in family else (100, 1.0)

        report = self.report("rephase", on=on)
        self.assertIn("Random 3-SAT, 150 variables is clearly worse", self.verdict(report))
        self.assertIn("54/60", report)
        self.assertIn("12 runs ended as ERROR", report)

    def test_a_single_lost_run_is_not_clearly_worse_when_few_runs_finish(self):
        # Sudoku has 20 runs in a check. Off finishes 10 of them and on 9: 5% of the runs, and not more.
        def off(family, number):
            return 100, 240 if "Sudoku" in family and number >= 5 else 1.0

        lost: set[tuple[int, str]] = set()  # the checks and interpreters that have lost their one run

        def on(family, check, number, interpreter):
            if "Sudoku" not in family:
                return 70, 0.7
            if number == 0 and (check, interpreter) not in lost:
                lost.add((check, interpreter))
                return 100, 240
            return off(family, number)

        report = self.report("target_phases", other="Sudoku 25x25, 40% givens", on=on, off=off)
        self.assertIn("| 10/20 | 9/20 |", report)
        self.assertIn("PASS", self.verdict(report))

    def test_a_technique_that_costs_more_than_5_percent_time_per_conflict_fails(self):
        slower = lambda family, *_: (70, 0.8) if "200" in family else (100, 1.1)  # noqa: E731
        for option in ("target_phases", "rephase", "bump_reasons"):
            with self.subTest(option):
                self.assertIn("FAIL", self.verdict(self.report(option, on=slower)))

    def test_minimise_learned_needs_10_percent_less_time_and_no_limit_per_conflict(self):
        report = self.report("minimise_learned", on=lambda family, *_: (50, 0.8) if "200" in family else (100, 1.0))
        self.assertIn("PASS", self.verdict(report))
        report = self.report("minimise_learned", on=lambda family, *_: (50, 0.95) if "200" in family else (100, 1.0))
        self.assertIn("FAIL", self.verdict(report))

    def test_pypy_decides_nothing(self):
        report = self.report("target_phases", on=lambda family, check, number, interpreter: (70, 0.7) if interpreter == "pypy" else (100, 1.0))
        self.assertIn("FAIL", self.verdict(report))
        self.assertIn("PyPy", report)
        self.assertIn("-29.7%", report)

    def test_the_report_shows_pairs_total_seconds_timeouts_and_propagation_changes(self):
        # Family 200: 1 formula times out off (6 runs x 240 s), 1 formula dies on (6 ERRORs, not timeouts);
        # finished runs have the same propagations/conflict, 20% slower per propagation.
        # Family 150: 50% more propagations/conflict, same time per propagation (so 50% slower overall).
        def off(family, number):
            if "200" in family and number == 0:
                return 100, 240, 1000
            return 100, 1.0, 1000

        def on(family, check, number, interpreter):
            if "200" in family:
                if number == 1:
                    return 100, None, 1000
                return 100, 1.2, 1000
            return 100, 1.5, 1500

        report = self.report("rephase", on=on, off=off)
        self.assertNotIn("not final", report.lower())
        self.assertNotIn("missing", report.lower())
        # Family 200 check 1: 60/60 pairs, 54/60 off finished, 54/60 on finished, 6 off timeouts, 0 on timeouts (errors are not timeouts).
        # Seconds off: 6 * 240 + 54 * 1.0 = 1494.0; seconds on: 54 * 1.2 + 6 * 0.0 = 64.8.
        cells_200 = self.row_cells(report, "CPython", "Random 3-SAT, 200 variables", 1)
        self.assertEqual(cells_200[2:9], ["60/60", "54/60", "54/60", "6", "0", "1494.0", "64.8"])
        self.assertEqual(cells_200[12:14], ["+0.0%", "+20.0%"])
        # Family 150 check 1: 60/60 pairs, 0 timeouts, 60.0 s off, 90.0 s on, +50.0% props/conflict, +0.0% time/prop.
        cells_150 = self.row_cells(report, "CPython", "Random 3-SAT, 150 variables", 1)
        self.assertEqual(cells_150[2:9], ["60/60", "60/60", "60/60", "0", "0", "60.0", "90.0"])
        self.assertEqual(cells_150[12:14], ["+50.0%", "+0.0%"])
        # CPython total across both checks: off = 2 * (1494 + 60) = 3108.0 s, on = 2 * (64.8 + 90) = 309.6 s; 12 off timeouts, 0 on.
        self.assertIn("Total time: 3108.0 s off, 309.6 s on (-90.0%); timeouts: 12 off, 0 on.", report)
        # Weighted by finished off_seconds (96 s on family 200, 120 s on family 150): 1.5**(5/9)-1 = +25.3%, 1.2**(4/9)-1 = +8.4%.
        self.assertIn("Propagations per conflict: +25.3%; time per propagation: +8.4%.", report)

    def test_a_partial_report_names_missing_runs_and_skips_an_unpaired_run(self):
        sets, rows = self.make_rows("target_phases", on=lambda family, *_: (70, 0.7, 800) if "200" in family else (100, 1.0, 1000), off=lambda *_: (100, 1.0, 1000))
        # First 5 complete pairs + the first ("off") run of pair 6 = 11 of 960 runs (2 families x 60 pairs x 2 checks x 2 interpreters x 2 sides).
        partial = rows[:11]
        with mock.patch.object(compare_solvers, "MAIN_SET", sets):
            report = mark_report("target_phases", partial, 120)
        self.assertIn("not final", report.lower())
        self.assertIn("11/960", report)
        self.assertIn("949 missing", report)
        self.assertIn("1 unpaired run, not in the tables", report)
        # Only the 5 complete pairs count: off seconds must be 5.0, not 6.0.
        cells_done = self.row_cells(report, "CPython", "Random 3-SAT, 200 variables", 1)
        self.assertEqual(cells_done[2:9], ["5/60", "5/5", "5/5", "0", "0", "5.0", "3.5"])
        # Check 2 has no runs yet: 0/60 pairs and dashes, without crashing.
        cells_empty = self.row_cells(report, "CPython", "Random 3-SAT, 200 variables", 2)
        self.assertEqual(cells_empty[2:9], ["0/60", "-", "-", "-", "-", "-", "-"])
        self.assertEqual(cells_empty[12:15], ["-", "-", "-"])
        # Two unpaired runs (one off-only, one on-only) both stay out of the tables and use plural wording.
        two_unpaired = [*rows[:10], rows[10], rows[13]]
        with mock.patch.object(compare_solvers, "MAIN_SET", sets):
            plural_report = mark_report("target_phases", two_unpaired, 120)
        self.assertIn("12/960 runs done, 948 missing (2 unpaired runs, not in the tables).", plural_report)
        self.assertEqual(self.row_cells(plural_report, "CPython", "Random 3-SAT, 200 variables", 1)[2], "5/60")
        # Zero rows and a single complete pair both render cleanly.
        with mock.patch.object(compare_solvers, "MAIN_SET", sets):
            empty_report = mark_report("target_phases", [], 120)
            one_pair_report = mark_report("target_phases", rows[:2], 120)
        self.assertIn("0/960", empty_report)
        self.assertIn("960 missing", empty_report)
        self.assertIn("2/960", one_pair_report)
        self.assertEqual(self.row_cells(one_pair_report, "CPython", "Random 3-SAT, 200 variables", 1)[2], "1/60")

    def test_verdict_waits_for_all_cpython_runs_and_stands_without_pypy(self):
        sets, rows = self.make_rows("target_phases", on=lambda family, *_: (70, 0.7, 800) if "200" in family else (100, 1.0, 1000), off=lambda *_: (100, 1.0, 1000))
        # Check 1 on CPython is complete (240 runs) with a clear gain; check 2 has 0 pairs.
        check1_only = rows[:240]
        # Almost all of CPython is done, except 1 run.
        one_short = rows[:479]
        # Full CPython half (480 runs), no PyPy runs yet.
        cpython_only = rows[:480]
        with mock.patch.object(compare_solvers, "MAIN_SET", sets):
            partial = mark_report("target_phases", check1_only, 120)
            nearly = mark_report("target_phases", one_short, 120)
            decided = mark_report("target_phases", cpython_only, 120)
        self.assertNotIn("PASS", partial)
        self.assertNotIn("FAIL", partial)
        self.assertIn("240 of 480 CPython runs are missing", self.verdict(partial))
        self.assertIn("240/960 runs done, 720 missing", partial)

        self.assertNotIn("PASS", nearly)
        self.assertNotIn("FAIL", nearly)
        self.assertIn("1 of 480 CPython run is missing", self.verdict(nearly))

        self.assertIn("Verdict: PASS:", decided)
        self.assertIn("480/960 runs done, 480 missing", decided)

    def test_zero_propagations_and_mixed_stats_render_cleanly(self):
        report = self.report("rephase", on=lambda *_: (0, 1.0, 0), off=lambda *_: (0, 1.0, 0))
        cells = self.row_cells(report, "CPython", "Random 3-SAT, 200 variables", 1)
        self.assertEqual(cells[12:14], ["-", "-"])
        self.assertIn("Propagations per conflict: -; time per propagation: -.", report)

        # Mixed rows: first formula has propagations (20% slower per prop), others omit it.
        report_mixed = self.report(
            "rephase",
            on=lambda family, check, number, _: (100, 1.2, 1000) if "200" in family and number == 0 else (100, 1.0),
            off=lambda family, number: (100, 1.0, 1000) if "200" in family and number == 0 else (100, 1.0),
        )
        self.assertEqual(self.row_cells(report_mixed, "CPython", "Random 3-SAT, 200 variables", 1)[12:14], ["+0.0%", "+20.0%"])
        self.assertEqual(self.row_cells(report_mixed, "CPython", "Random 3-SAT, 150 variables", 1)[12:14], ["-", "-"])

    def test_progress_reads_while_locked_ignores_a_cut_off_line_and_changes_no_file(self):
        sets, rows = self.make_rows("target_phases", on=lambda family, *_: (70, 0.7, 700) if "200" in family else (100, 1.0, 1000), off=lambda *_: (100, 1.0, 1000))
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            path = folder / "target_phases.jsonl"
            # Header with limit 30 s, 3 complete pairs, 1 unpaired off run, plus a cut-off last line without newline.
            lines = [json.dumps({"limit_seconds": 30}), *(json.dumps(row) for row in rows[:7])]
            content = ("\n".join(lines) + '\n{"run": {"formula": "cut-off').encode("ascii")
            path.write_bytes(content)

            # First check on an unlocked clean folder: no lock file, .md file or other file is created.
            with (
                mock.patch.object(compare_solvers, "MAIN_SET", sets),
                mock.patch.object(compare_solvers, "RESULTS_FOLDER", folder),
                mock.patch.object(compare_solvers, "compare", side_effect=AssertionError("started a run")),
                mock.patch.object(compare_solvers, "load_formula", side_effect=AssertionError("loaded a formula")),
                mock.patch.object(compare_solvers, "find_pypy", side_effect=AssertionError("checked pypy")),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                compare_solvers.main(["--option", "target_phases", "--progress"])
            self.assertEqual(list(folder.iterdir()), [path])
            self.assertEqual(path.read_bytes(), content)

            # Next check while another copy holds the folder lock.
            with (
                holding(folder, ""),
                mock.patch.object(compare_solvers, "MAIN_SET", sets),
                mock.patch.object(compare_solvers, "RESULTS_FOLDER", folder),
                mock.patch.object(compare_solvers, "compare", side_effect=AssertionError("started a run")),
                mock.patch.object(compare_solvers, "load_formula", side_effect=AssertionError("loaded a formula")),
                mock.patch.object(compare_solvers, "find_pypy", side_effect=AssertionError("checked pypy")),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                compare_solvers.main(["--option", "target_phases", "--progress"])
            text = output.getvalue()
            self.assertIn("limit 30 s", text)
            self.assertIn("not final", text.lower())
            self.assertIn("7/960", text)
            self.assertIn("953 missing", text)
            self.assertEqual(self.row_cells(text, "CPython", "Random 3-SAT, 200 variables", 1)[2], "3/60")
            # The result file stays byte-for-byte untouched and no .md report is written.
            self.assertEqual(path.read_bytes(), content)
            self.assertFalse((folder / "target_phases.md").exists())

            # A file with only a half-written first line still prints a 0-run report without changing the file.
            half_header = b'{"limit_seconds": 30'
            path.write_bytes(half_header)
            with (
                mock.patch.object(compare_solvers, "MAIN_SET", sets),
                mock.patch.object(compare_solvers, "RESULTS_FOLDER", folder),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                compare_solvers.main(["--option", "target_phases", "--progress"])
            self.assertIn("0/960", output.getvalue())
            self.assertEqual(path.read_bytes(), half_header)

            # A complete file with --progress prints the final verdict and still writes no .md file.
            full = ("\n".join([json.dumps({"limit_seconds": 45}), *(json.dumps(row) for row in rows)]) + "\n").encode("ascii")
            path.write_bytes(full)
            with (
                mock.patch.object(compare_solvers, "MAIN_SET", sets),
                mock.patch.object(compare_solvers, "RESULTS_FOLDER", folder),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                compare_solvers.main(["--option", "target_phases", "--progress"])
            done_text = output.getvalue()
            self.assertIn("limit 45 s", done_text)
            self.assertIn("Verdict: PASS:", done_text)
            self.assertNotIn("not final", done_text.lower())
            self.assertFalse((folder / "target_phases.md").exists())

            # An explicit --limit overrides the header's limit_seconds.
            with (
                mock.patch.object(compare_solvers, "MAIN_SET", sets),
                mock.patch.object(compare_solvers, "RESULTS_FOLDER", folder),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                compare_solvers.main(["--option", "target_phases", "--progress", "--limit", "15"])
            self.assertIn("limit 15 s", output.getvalue())

    def test_progress_without_a_result_file_names_the_missing_file_and_creates_nothing(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "missing_folder"
            with (
                mock.patch.object(compare_solvers, "RESULTS_FOLDER", folder),
                self.assertRaisesRegex(SystemExit, "target_phases\\.jsonl"),
            ):
                compare_solvers.main(["--option", "target_phases", "--progress"])
            self.assertFalse(folder.exists())

    def test_progress_requires_option_and_rejects_incompatible_flags(self):
        cases = (
            (["--progress"], "--progress needs --option"),
            (["--progress", "--pilot"], "--progress needs --option"),
            (["--progress", "--download"], "--progress needs --option"),
            (["--option", "target_phases", "--progress", "--pilot"], "--option runs alone"),
            (["--option", "target_phases", "--progress", "--download"], "--option runs alone"),
        )
        for argv, expected in cases:
            with self.subTest(argv):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit):
                    compare_solvers.main(argv)
                self.assertIn(expected, stderr.getvalue())

    def test_progress_reports_a_broken_line_or_wrong_answer_without_changing_the_file(self):
        sets, rows = self.make_rows("target_phases")
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            path = folder / "target_phases.jsonl"
            for bad_data, pattern in (
                (b'{"limit_seconds": 120}\nnot-json\n', "line 2"),
                (b'[]\n', "line 1"),
                (b'{"limit_seconds": 120}\n{}\n', "line 2"),
                (b'{"limit_seconds": -5}\n', "limit_seconds"),
                (b'{"limit_seconds": null}\n', "limit_seconds"),
                (b'{"limit_seconds": true}\n', "limit_seconds"),
                (b'{"limit_seconds": "30"}\n', "limit_seconds"),
            ):
                with self.subTest(bad_data=bad_data):
                    path.write_bytes(bad_data)
                    with mock.patch.object(compare_solvers, "RESULTS_FOLDER", folder), self.assertRaisesRegex(SystemExit, pattern):
                        compare_solvers.main(["--option", "target_phases", "--progress"])
                    self.assertEqual(path.read_bytes(), bad_data)

            bad_row = {**rows[0], "wrong": "the answer SAT does not satisfy the original formula"}
            wrong_data = (json.dumps({"limit_seconds": 120}) + "\n" + json.dumps(bad_row) + "\n").encode("ascii")
            path.write_bytes(wrong_data)
            with (
                mock.patch.object(compare_solvers, "MAIN_SET", sets),
                mock.patch.object(compare_solvers, "RESULTS_FOLDER", folder),
                self.assertRaisesRegex(SystemExit, "Wrong answer"),
            ):
                compare_solvers.main(["--option", "target_phases", "--progress"])
            self.assertEqual(path.read_bytes(), wrong_data)

    def test_the_command_runs_the_mark_run_into_a_file_of_its_own(self):
        with tempfile.TemporaryDirectory() as folder:
            with (
                mock.patch.object(compare_solvers, "compare", return_value=[]) as runner,
                mock.patch.object(compare_solvers, "mark_report", return_value="the verdict") as report,
                mock.patch.object(compare_solvers, "load_formula"),
                mock.patch.object(compare_solvers, "_option_fields", return_value={"target_phases"}),
                mock.patch.object(compare_solvers, "RESULTS_FOLDER", Path(folder)),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                compare_solvers.main(["--option", "target_phases"])
            runs, limit, path = runner.call_args.args
            self.assertEqual((runs, limit, path.name), (mark_runs("target_phases"), LIMIT_SECONDS, "target_phases.jsonl"))
            report.assert_called_once_with("target_phases", [], LIMIT_SECONDS)
            self.assertIn("the verdict", output.getvalue())
            self.assertEqual((Path(folder) / "target_phases.md").read_text(), "the verdict\n")

    def test_a_mark_run_does_not_start_when_one_of_our_formulas_has_changed(self):
        sets = {"Sudoku": (Entry("sudoku-1", Encoded("n_queens", {"size": 4}), STATUS_SAT, "0" * 64),)}
        with (
            mock.patch.object(compare_solvers, "MAIN_SET", sets),
            mock.patch.object(compare_solvers, "_option_fields", return_value={"rephase"}),
            mock.patch.object(compare_solvers, "compare", side_effect=AssertionError("ran")),
            self.assertRaisesRegex(SystemExit, "sudoku-1"),
        ):
            compare_solvers.main(["--option", "rephase"])

    def test_an_option_that_cdcl_does_not_have_is_refused_before_any_run(self):
        with mock.patch.object(compare_solvers, "compare", side_effect=AssertionError("ran")):
            with mock.patch.object(compare_solvers, "_option_fields", return_value=set()), self.assertRaisesRegex(SystemExit, "CDCL has no option target_phases"):
                compare_solvers.main(["--option", "target_phases"])
            for argv in (["--option", "restarts"], ["--option", "target_phases", "--pilot"]):
                with self.subTest(argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    compare_solvers.main(argv)


class ReferenceSolverTests(unittest.TestCase):
    """MiniSat 2.2 and CaDiCaL 1.9.5 reference solver rows (SOLT-10, #888)."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "comparison" / "full.jsonl"
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        pypy = mock.patch.object(compare_solvers, "find_pypy", return_value={"path": sys.executable, "version": "3.10.14"})
        pypy.start()
        self.addCleanup(pypy.stop)

    def lines(self):
        return [json.loads(line) for line in self.path.read_text(encoding="ascii").splitlines()]

    def rows(self):
        return self.lines()[1:]

    def test_python_sat_is_pinned_only_for_development_and_hidden_from_the_app(self):
        dev_lines = [
            line.split("#", 1)[0].strip()
            for line in (compare_solvers.ROOT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()
        ]
        self.assertIn(f"python-sat=={pysat.__version__}", dev_lines)
        app_requirements = (compare_solvers.ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        self.assertNotIn("python-sat", app_requirements)
        self.assertNotIn("pysat", app_requirements)
        self.assertEqual(sorted(spec.key for spec in all_solvers()), ["cdcl", "dpll", "probsat", "walksat"])
        for package in ("sat_core", "sat_web", "problems", "solvers"):
            for py_file in (compare_solvers.ROOT / package).rglob("*.py"):
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
                imported = [
                    alias.name
                    for node in ast.walk(tree)
                    if isinstance(node, ast.Import)
                    for alias in node.names
                ] + [
                    node.module or ""
                    for node in ast.walk(tree)
                    if isinstance(node, ast.ImportFrom)
                ]
                for name in imported:
                    self.assertFalse(name == "pysat" or name.startswith("pysat.") or name == "pysolvers", f"{py_file} imports {name}")

    def test_the_three_reference_rows_solve_sat_and_unsat_formulas_and_check_models(self):
        runs_q4 = compare_solvers.reference_runs(QUEENS4, 1)
        self.assertEqual(
            runs_q4,
            [
                Run(QUEENS4, 1, "minisat22"),
                Run(QUEENS4, 1, "cadical195"),
                Run(QUEENS4, 1, "cadical195", compare_solvers.cadical_like_cdcl_options()),
            ],
        )
        self.assertEqual([run.interpreter for run in runs_q4], ["c++", "c++", "c++"])
        for bad_interpreter in ("pypy", "python"):
            with self.subTest(bad_interpreter), self.assertRaisesRegex(ValueError, "C\\+\\+"):
                Run(QUEENS4, 1, "minisat22", interpreter=bad_interpreter)

        sparse_clauses = [[100, 5], [-100, 5], [20, 5]]
        sparse = satlib_entry("sparse.cnf", sparse_clauses)
        (self.folder / "sparse.cnf").write_bytes(cnf(sparse_clauses))
        all_runs = [
            Run(QUEENS4, 1, "cdcl"),
            *runs_q4,
            *compare_solvers.reference_runs(QUEENS3, 1),
            *compare_solvers.reference_runs(sparse, 2),
        ]
        output = io.StringIO()
        with mock.patch.object(compare_solvers, "SATLIB_FOLDER", self.folder), contextlib.redirect_stdout(output):
            compare(all_runs, 20, self.path)
        header, *rows = self.lines()
        self.assertEqual(header["reference_solvers"], {"minisat22": "2.2", "cadical195": "1.9.5", "python_sat": pysat.__version__})
        self.assertEqual(
            [row["status"] for row in rows],
            [STATUS_SAT, STATUS_SAT, STATUS_SAT, STATUS_SAT, STATUS_UNSAT, STATUS_UNSAT, STATUS_UNSAT, STATUS_SAT, STATUS_SAT, STATUS_SAT],
        )
        for row in rows[1:]:
            self.assertEqual(row["run"]["interpreter"], "c++")
            self.assertGreater(row["elapsed"], 0)
            self.assertGreater(row["wall"], row["elapsed"])
            self.assertIsNone(row["error"])
            self.assertIsNone(row["wrong"])
            for count in ("restarts", "conflicts", "decisions", "propagations"):
                self.assertIsInstance(row["stats"][count], int)
                self.assertGreaterEqual(row["stats"][count], 0)
            self.assertGreater(row["stats"]["baseline_memory_mb"], 0)
            self.assertGreaterEqual(row["stats"]["peak_memory_mb"], row["stats"]["baseline_memory_mb"])

        # Resuming runs nothing when the header matches, and stops when a reference solver version changed.
        with (
            mock.patch.object(compare_solvers, "_run_reference_solver", side_effect=AssertionError("re-ran")),
            mock.patch.object(compare_solvers, "SATLIB_FOLDER", self.folder),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            compare(all_runs, 20, self.path)
        with (
            mock.patch.object(compare_solvers, "reference_solver_versions", return_value={"minisat22": "2.2", "cadical195": "1.9.5", "python_sat": "0.0"}),
            self.assertRaisesRegex(ComparisonError, "reference_solvers"),
        ):
            compare(all_runs, 20, self.path)

    def test_cadical_set_up_like_cdcl_matches_cdcl_defaults_and_rejects_unknown_options(self):
        options = compare_solvers.cadical_like_cdcl_options()
        self.assertEqual(options["stabilizeonly"], 1)
        self.assertEqual(options["reluctant"], 100)
        self.assertEqual(options["reluctantmax"], 0)
        self.assertEqual(options["reducetier2glue"], 2)
        self.assertEqual(options["reducetarget"], 50)
        self.assertEqual(options["target"], 1)
        self.assertEqual(options["rephase"], 0)
        self.assertEqual(options["minimize"], 0)
        self.assertEqual(options["bumpreason"], 0)
        for disabled in (
            "chrono",
            "compact",
            "decompose",
            "deduplicate",
            "eagersubsume",
            "elim",
            "inprocessing",
            "lucky",
            "otfs",
            "probe",
            "restartreusetrail",
            "shrink",
            "subsume",
            "ternary",
            "transred",
            "vivify",
            "walk",
        ):
            self.assertEqual(options[disabled], 0, disabled)

        fake_cdcl = mock.Mock(key="cdcl")
        fake_cdcl.default_options.return_value = {
            "restart_interval": 250,
            "target_phases": False,
            "rephase": True,
            "minimise_learned": True,
            "bump_reasons": True,
        }
        with mock.patch.object(compare_solvers, "all_solvers", return_value=[fake_cdcl]):
            updated = compare_solvers.cadical_like_cdcl_options()
        self.assertEqual(
            (updated["reluctant"], updated["target"], updated["rephase"], updated["minimize"], updated["bumpreason"]),
            (250, 0, 1, 1, 1),
        )

        # Configure must run before solving and visibly change CaDiCaL's search from its shipped defaults.
        colouring = MAIN_SET["3-colouring, 250 nodes, degree 4.6"][0]
        with contextlib.redirect_stdout(io.StringIO()):
            rows = compare([Run(colouring, 1, "cadical195"), Run(colouring, 1, "cadical195", options)], 20, self.path)
        self.assertEqual([row["status"] for row in rows], [STATUS_UNSAT, STATUS_UNSAT])
        self.assertNotEqual(rows[0]["stats"]["conflicts"], rows[1]["stats"]["conflicts"])

        # PySAT silently ignores unknown CaDiCaL option names, so our wrapper must reject them and non-int values.
        for solver, bad_options in (
            ("cadical195", {"minimise": 0}),
            ("cadical195", {"target": True}),
            ("minisat22", {"target": 1}),
            ("unknown_ref", {}),
        ):
            with self.subTest(solver=solver, bad_options=bad_options), self.assertRaises(ValueError):
                compare_solvers._validate_reference_options(solver, bad_options)

    def test_each_reference_run_uses_its_own_process_and_stops_at_the_limit_with_empty_counts(self):
        # Two consecutive reference child runs execute in two distinct child PIDs, neither equal to this process.
        probe = "\n".join(
            (
                "import json, os, sys",
                "from scripts import compare_solvers",
                "orig = compare_solvers._solve_with_pysat",
                "def tagged(*a, **kw):",
                "    res = orig(*a, **kw)",
                "    res['stats']['pid'] = os.getpid()",
                "    return res",
                "compare_solvers._solve_with_pysat = tagged",
                "sys.exit(compare_solvers._serve_reference_child())",
            )
        )
        pids = []
        for solver in ("minisat22", "cadical195"):
            proc = subprocess.run(
                [sys.executable, "-c", probe],
                input=json.dumps({"solver": solver, "clauses": FIRST, "options": {}}) + "\n",
                capture_output=True,
                text=True,
                cwd=compare_solvers.ROOT,
                check=True,
            )
            messages = [json.loads(line) for line in proc.stdout.splitlines()]
            self.assertEqual([m["type"] for m in messages], ["ready", "result"])
            pids.append(messages[1]["stats"]["pid"])
        self.assertEqual(len(set(pids)), 2)
        self.assertNotIn(os.getpid(), pids)

        # A hard formula hits the limit in both C++ solvers; the child is killed and the row has TIMEOUT with empty counts.
        hard_params = {"variables": 550, "ratio": 4.3, "mode": "random", "seed": 1}
        hard_clauses = build_problem("random_3sat", hard_params).clauses
        hard = Entry("hard3sat", Encoded("random_3sat", hard_params), STATUS_UNSAT, cnf_sha256(hard_clauses))
        started = time.perf_counter()
        with contextlib.redirect_stdout(io.StringIO()):
            rows = compare([Run(hard, 1, "minisat22"), Run(hard, 1, "cadical195")], 0.05, self.path)
        elapsed_wall = time.perf_counter() - started
        self.assertLess(elapsed_wall, 10.0)
        for row in rows:
            self.assertEqual(row["status"], STATUS_TIMEOUT)
            self.assertGreaterEqual(row["elapsed"], 0.04)
            self.assertEqual(row["stats"], {"baseline_memory_mb": None, "peak_memory_mb": None})
            self.assertIsNone(row["error"])
            self.assertIsNone(row["wrong"])

        # When the parent dies (stdin closes), a --reference-child process exits on its own without leaving C++ running.
        with subprocess.Popen(
            compare_solvers._reference_child_command(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            cwd=compare_solvers.ROOT,
        ) as child:
            assert child.stdin is not None and child.stdout is not None
            child.stdin.write(json.dumps({"solver": "cadical195", "clauses": hard_clauses, "options": {}}) + "\n")
            child.stdin.flush()
            self.assertEqual(json.loads(child.stdout.readline()), {"type": "ready"})
            child.stdin.close()
            self.assertNotEqual(child.wait(timeout=5), 0)

    def test_reference_child_records_peak_memory_before_and_after_solving_and_guards_stdout(self):
        # Verify peak_memory_mb() is sampled once before solving and once after solving, and omitted when unavailable.
        seen_calls = []

        def fake_solve(solver, clauses, options):
            self.assertEqual(len(seen_calls), 1)  # baseline taken before solving, peak not yet taken
            return {"status": STATUS_SAT, "model": [1, -2, 3], "stats": {"restarts": 1, "conflicts": 2, "decisions": 3, "propagations": 4}, "elapsed": 0.12}

        def fake_peak():
            values = (18.24, 42.76)
            val = values[len(seen_calls)]
            seen_calls.append(val)
            return val

        out = io.StringIO()
        with (
            mock.patch.object(compare_solvers, "_solve_with_pysat", side_effect=fake_solve),
            mock.patch.object(compare_solvers, "peak_memory_mb", side_effect=fake_peak),
        ):
            compare_solvers._serve_reference_request({"solver": "minisat22", "clauses": FIRST, "options": {}}, out)
        messages = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(messages[0], {"type": "ready"})
        self.assertEqual(messages[1]["stats"]["baseline_memory_mb"], 18.2)
        self.assertEqual(messages[1]["stats"]["peak_memory_mb"], 42.8)

        out_none = io.StringIO()
        with mock.patch.object(compare_solvers, "peak_memory_mb", return_value=None):
            compare_solvers._serve_reference_request({"solver": "minisat22", "clauses": FIRST, "options": {}}, out_none)
        none_stats = [json.loads(line) for line in out_none.getvalue().splitlines()][1]["stats"]
        self.assertNotIn("baseline_memory_mb", none_stats)
        self.assertNotIn("peak_memory_mb", none_stats)

        # Verify fd 1 (C/C++ stdout) is redirected to stderr so native stdout noise cannot corrupt the JSON pipe.
        noisy_child = "\n".join(
            (
                "import os, sys",
                "from scripts import compare_solvers",
                "orig = compare_solvers._solve_with_pysat",
                "def noisy(*a, **kw):",
                "    os.write(1, b'c native C++ banner\\n')",
                "    print('python stray print')",
                "    return orig(*a, **kw)",
                "compare_solvers._solve_with_pysat = noisy",
                "sys.exit(compare_solvers._serve_reference_child())",
            )
        )
        proc = subprocess.run(
            [sys.executable, "-c", noisy_child],
            input=json.dumps({"solver": "cadical195", "clauses": FIRST, "options": {}}) + "\n",
            capture_output=True,
            text=True,
            cwd=compare_solvers.ROOT,
            check=True,
        )
        parsed = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([m["type"] for m in parsed], ["ready", "result"])
        self.assertIn("c native C++ banner", proc.stderr)
        self.assertIn("python stray print", proc.stderr)

    def test_a_reference_solver_crash_wrong_answer_or_missing_pysat_is_handled_cleanly(self):
        crashing_child = [
            sys.executable,
            "-c",
            "import os, sys; sys.stdin.readline(); sys.stderr.write('native crash: SIGSEGV\\n'); sys.stderr.flush(); os._exit(139)",
        ]
        broken_child = [
            sys.executable,
            "-c",
            "import sys; sys.stdin.readline(); sys.stdout.write('not-json\\n'); sys.stdout.flush()",
        ]
        real_cmd = compare_solvers._reference_child_command
        calls = 0

        def command_for_run():
            nonlocal calls
            calls += 1
            if calls == 2:
                return crashing_child
            if calls == 3:
                return broken_child
            return real_cmd()

        runs = [
            Run(QUEENS4, 1, "minisat22"),
            Run(QUEENS3, 1, "cadical195"),
            Run(QUEENS3, 2, "minisat22"),
            Run(QUEENS4, 1, "cdcl"),
        ]
        output = io.StringIO()
        with mock.patch.object(compare_solvers, "_reference_child_command", side_effect=command_for_run), contextlib.redirect_stdout(output):
            rows = compare(runs, 20, self.path)
        self.assertEqual([row["status"] for row in rows], [STATUS_SAT, STATUS_ERROR, STATUS_ERROR, STATUS_SAT])
        self.assertEqual(rows[1]["elapsed"], 0.0)
        self.assertEqual(rows[1]["stats"], {"baseline_memory_mb": None, "peak_memory_mb": None})
        self.assertIn("cadical195", rows[1]["error"])
        self.assertIn("SIGSEGV", rows[1]["error"])
        self.assertIn("not-json", rows[2]["error"])
        self.assertIn("2 runs ended as ERROR", output.getvalue())

        # A wrong SAT assignment or status mismatch from a reference solver raises ComparisonError and keeps the row.
        bad_sat = SolveResult(solver="minisat22", status=STATUS_SAT, elapsed=0.01, solution={1: False})
        with (
            mock.patch.object(compare_solvers, "_run_reference_solver", return_value=bad_sat),
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaisesRegex(ComparisonError, "queens4: the answer SAT does not satisfy .*minisat22"),
        ):
            compare([Run(QUEENS4, 2, "minisat22")], 20, self.folder / "wrong_sat.jsonl")

        # Missing python-sat gives a readable ComparisonError naming requirements-dev.txt.
        with (
            mock.patch.dict(sys.modules, {"pysat": None, "pysat.solvers": None}),
            self.assertRaisesRegex(ComparisonError, "python-sat.*requirements-dev\\.txt"),
        ):
            compare_solvers.reference_solver_versions()


if __name__ == "__main__":
    unittest.main()
