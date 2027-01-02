"""scripts/compare_solvers.py: the comparison set, its download and the shuffle (SOLT-1, #879), the runner (SOLT-2, #880),
the two interpreters with the peak memory (SOLT-3, #881), the pilot (SOLT-4, #882), the pass mark run
(SOLT-5, #883), the reference solvers (SOLT-10, #888), the version simplified by CaDiCaL (SOLT-11, #889), and the
pass mark run of the simplify settings (PRE-8, #907)."""

import contextlib
import io
import json
import multiprocessing
import os
import re
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from problems import build_problem
from sat_core import solver_process
from sat_core.models import STATUS_ERROR, STATUS_SAT, STATUS_TIMEOUT, STATUS_UNKNOWN, STATUS_UNSAT, SolveResult
from sat_core.solver_registry import SOLVER_PYTHON_ENV, all_solvers, run_solver, simplify_switches
from sat_web.data_lock import holding
from scripts import compare_solvers, mark_reports
from scripts.compare_solvers import MARK_RULES, SIMPLIFY_SETTINGS, ComparisonError, FormulaError, Run, cnf_sha256, compare, download, load_formula, mark_runs, mark_seeds, pilot_runs, screen, screen_runs, screen_seeds, shuffled, simplify_runs
from scripts.mark_reports import mark_report, pilot_report, simplify_report
from scripts.comparison_set import LIMIT_SECONDS, MAIN_SET, OTHER_SIZES, SHUFFLES, QUEENS_SET, SMALL_SET, Encoded, Entry, Satlib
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
        self.assertEqual(header["reference_solvers"], {})  # none of them runs here
        # The options of a row hold only what it changes, so the header names the setting of each other option.
        self.assertEqual(sorted(header["solver_defaults"]), ["cdcl", "dpll", "probsat", "walksat"])
        # Not the whole dict: a new option must not break this test.
        self.assertLessEqual({"max_tries": 5, "max_flips": 1_000_000, "noise": 0.567, "adaptive_noise": True}.items(), header["solver_defaults"]["walksat"].items())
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
        # The solver child sleeps instead of solving, so on a busy machine it cannot
        # answer before the parent ends it (#949).
        real_popen = subprocess.Popen
        def popen(args, **kwargs):
            if isinstance(args, list) and "sat_core.solver_process" in args:
                args = [sys.executable, "-c", "import time; time.sleep(60)"]
            return real_popen(args, **kwargs)

        with mock.patch("subprocess.Popen", side_effect=popen):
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

    def test_the_code_hash_changes_with_a_solver_or_an_encoder_and_not_with_a_guide(self):
        for folder in ("solvers", "problems", "sat_core", "scripts", "docs"):
            (self.folder / folder).mkdir()
        (self.folder / "solvers" / "cdcl.py").write_text("a")
        (self.folder / "docs" / "guide.md").write_text("a")
        with mock.patch.object(compare_solvers, "ROOT", self.folder):
            first = compare_solvers.code_sha256()
            (self.folder / "docs" / "guide.md").write_text("b")
            self.assertEqual(compare_solvers.code_sha256(), first)
            (self.folder / "solvers" / "cdcl.py").write_text("b")
            self.assertNotEqual(second := compare_solvers.code_sha256(), first)
            # An encoder can change the order of a formula, which its CNF hash does not show.
            (self.folder / "problems" / "n_queens.py").write_text("a")
            self.assertNotEqual(compare_solvers.code_sha256(), second)

    def test_the_reports_live_outside_the_hashed_code(self):
        # #971: code_sha256() hashes scripts/compar*.py, and _check_header refuses to continue a result
        # file when the hash changes. A report only formats rows that are already written, so its functions
        # and its thresholds live in scripts/mark_reports.py, which the hash does not take.
        names = (
            "pilot_report", "mark_report", "simplify_report", "screen_report",
            "_shown", "_shown_pct", "_timed_out", "_weighted_change", "_propagation_changes",
            "ESTIMATE_LIMITS", "FORMULA_VERSIONS", "MOST_FORMULAS", "TRIVIAL_SECONDS",
            "TIME_PER_CONFLICT_LIMIT", "CLEARLY_SLOWER", "CLEARLY_SLOWER_SECONDS", "SIMPLIFY_RULE",
        )
        for name in names:
            with self.subTest(name):
                self.assertFalse(hasattr(compare_solvers, name), f"{name} stays in the hashed scripts/compare_solvers.py (#971)")
        from scripts import mark_reports
        for name in names:
            with self.subTest(name):
                self.assertTrue(hasattr(mark_reports, name), name)

    def test_the_code_hash_ignores_a_report_edit_and_takes_a_runner_edit(self):
        # #971: a change of a report function or of a report threshold leaves code_sha256() unchanged,
        # and a change of the code that runs a solver still changes it.
        (self.folder / "scripts").mkdir()
        (self.folder / "scripts" / "compare_solvers.py").write_text("a")
        (self.folder / "scripts" / "mark_reports.py").write_text("a")
        with mock.patch.object(compare_solvers, "ROOT", self.folder):
            first = compare_solvers.code_sha256()
            (self.folder / "scripts" / "mark_reports.py").write_text("b")  # a report function or a report threshold
            self.assertEqual(compare_solvers.code_sha256(), first)
            (self.folder / "scripts" / "compare_solvers.py").write_text("b")  # the code that runs a solver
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

    def full_run(self, *argv):
        """The runs, the limit and the path that the command hands to compare()."""
        with mock.patch.object(compare_solvers, "compare", return_value=[]) as runner, contextlib.redirect_stdout(io.StringIO()):
            compare_solvers.main(list(argv))
        return runner.call_args.args

    def test_the_full_run_has_all_rows_on_both_versions_three_times(self):
        runs, limit, path = self.full_run()
        copies = [(entry, seed) for family, entries in MAIN_SET.items() for entry in entries for seed in range(1, 13 if family == "Logistics planning" else 2)]
        before = {"target_phases": False, "minimise_learned": False}
        expected = []
        for number in (1, 2, 3):  # a whole pass before the next one, so that the first night gives a whole table
            for entry, seed in copies:
                rows = [("cdcl", before, "python"), ("cdcl", before, "pypy"), ("cdcl", {}, "python"), ("cdcl", {}, "pypy")]
                if entry.status == STATUS_SAT:
                    rows += [(solver, {"random_seed": number}, name) for solver in ("walksat", "probsat") for name in ("python", "pypy")]
                rows += [("minisat22", {}, "c++"), ("cadical195", {}, "c++"), ("cadical195", compare_solvers.cadical_like_cdcl(), "c++")]
                expected += [(entry.name, seed, *row, version, number) for version in ("original", "cadical") for row in rows]
            # The table of DPLL, with CDCL on the same formulas. Both sets hold Clique, so its CDCL runs are there already.
            for family, entries in SMALL_SET.items():
                for entry in entries:
                    solvers = ("dpll",) if entry in MAIN_SET.get(family, ()) else ("dpll", "cdcl")
                    rows = [(solver, {}, name) for solver in solvers for name in ("python", "pypy")]
                    expected += [(entry.name, 1, *row, version, number) for version in ("original", "cadical") for row in rows]
        self.assertEqual([(run.entry.name, run.shuffle_seed, run.solver, run.options, run.interpreter, run.version, run.repeat) for run in runs], expected)
        self.assertEqual((limit, path), (LIMIT_SECONDS, compare_solvers.ROOT / "output" / "comparison" / "full.jsonl"))
        self.assertEqual(self.full_run("--limit", "30")[1], 30)

    def test_without_a_technique_that_is_on_there_is_one_cdcl_row(self):
        with mock.patch.object(compare_solvers, "MARK_RULES", {"bump_reasons": MARK_RULES["bump_reasons"]}):  # off by default
            runs = self.full_run("--one-each")[0]
        first = [run for run in runs if run.entry == runs[0].entry and run.version == "original" and run.repeat == 1 and run.solver == "cdcl"]
        self.assertEqual([(run.interpreter, run.options) for run in first], [("python", {}), ("pypy", {})])

    def test_the_run_with_one_formula_of_each_family_is_the_full_run_in_another_file(self):
        runs, limit, path = self.full_run("--one-each")
        self.assertEqual(path.name, "one-each.jsonl")
        names = {run.entry.name for run in runs}
        small = [entry for family, entries in SMALL_SET.items() for entry in entries if entry.name in names]
        self.assertEqual([entry.name for entry in small], list(dict.fromkeys(run.entry.name for run in runs if run.solver == "dpll")))
        self.assertEqual(len(small), len(SMALL_SET))
        self.assertEqual(len(names), len(MAIN_SET) + len(SMALL_SET) - 1)  # Clique, in both sets
        for family, entries in MAIN_SET.items():
            entry = next(entry for entry in entries if entry.name in names)
            # A family with a satisfiable formula gives one, so that WalkSAT and ProbSAT have their cells too.
            solvable = any(entry.status == STATUS_SAT for entry in entries)
            self.assertEqual(entry.status == STATUS_SAT, solvable, family)
            self.assertEqual(any(run.solver == "probsat" and run.entry.name == entry.name for run in runs), solvable, family)
        self.assertEqual(runs, [run for run in self.full_run()[0] if run.shuffle_seed == 1 and run.entry.name in names])
        for argv in (["--one-each", "--pilot"], ["--one-each", "--option", "target_phases"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                compare_solvers.main(argv)

    def test_the_command_ends_with_the_error_of_the_run(self):
        with mock.patch.object(compare_solvers, "compare", side_effect=ComparisonError("queens4 is wrong")):
            with self.assertRaisesRegex(SystemExit, "queens4 is wrong"):
                compare_solvers.main([])

    def test_a_run_is_measured_again_only_when_its_first_pass_finished(self):
        statuses = {"dpll": STATUS_TIMEOUT, "walksat": STATUS_ERROR, "probsat": STATUS_UNKNOWN}

        def solver(clauses, name, *args, **kwargs):
            if name == "cdcl":
                return run_solver(clauses, name, *args, **kwargs)
            return SolveResult(solver=name, status=statuses[name], elapsed=1.0, solution=None, clauses=len(clauses))

        runs = [Run(QUEENS4, 1, name, repeat=number) for number in (1, 2, 3) for name in ("cdcl", "dpll", "walksat", "probsat")]
        self.compare(runs, solver=solver)
        # A local search that gave up (UNKNOWN) finished, so another seed tries again.
        self.assertEqual(self.calls, ["cdcl", "dpll", "walksat", "probsat", "cdcl", "probsat", "cdcl", "probsat"])
        self.assertEqual([row["run"].get("pass") for row in self.rows()], [None] * 4 + [2, 2, 3, 3])
        self.assertIn("queens4 probsat on python pass 3 UNKNOWN", self.output.getvalue())
        self.path.unlink()
        self.compare([Run(QUEENS4, 1, "cdcl", {"target_phases": False})])  # "CDCL before" does not look like "after"
        self.assertIn("queens4 cdcl target_phases=False on python SAT", self.output.getvalue())
        self.path.unlink()
        self.compare(runs, solver=solver)
        self.compare(runs, solver=solver)  # also from the file alone
        self.assertEqual(self.calls, [])

    def test_a_later_pass_that_did_not_finish_does_not_end_the_measuring(self):
        def solver(*args, **kwargs):
            result = run_solver(*args, **kwargs)
            if len(self.calls) == 2:
                result.status, result.solution = STATUS_TIMEOUT, None
            return result

        self.compare([Run(QUEENS4, 1, "cdcl", repeat=number) for number in (1, 2, 3)], solver=solver)
        self.assertEqual(len(self.calls), 3)

    def test_the_kept_row_of_a_run_is_the_one_with_the_median_time(self):
        def row(number, elapsed, status=STATUS_SAT, solver="walksat", **run):
            options = {"random_seed": number} if solver == "walksat" else {}
            identity = {"formula": "f", "shuffle_seed": 1, "solver": solver, "options": options, "interpreter": "python", **run}
            return {"run": {**identity, "pass": number} if number > 1 else identity, "status": status, "elapsed": elapsed}

        rows = [
            row(1, 5.0), row(1, 9.0, solver="cdcl"), row(1, 4.0, interpreter="pypy"), row(1, None, solver="minisat22", version="cadical"),
            row(2, 2.0, STATUS_UNKNOWN), row(2, 3.0, solver="cdcl"),
            row(3, 7.0), row(3, 4.0, solver="cdcl"),
        ]
        kept = compare_solvers.median_rows(rows)
        # A run that gave up is slower than each one with an answer: 5, 7, then UNKNOWN.
        self.assertEqual(kept, [rows[6], rows[7], rows[2], rows[3]])
        # Without an answer in any pass, the times still decide.
        gave_up = [row(number, elapsed, STATUS_UNKNOWN) for number, elapsed in ((1, 9.0), (2, 1.0), (3, 5.0))]
        self.assertEqual(compare_solvers.median_rows(gave_up), [gave_up[2]])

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
            mock.patch.object(mark_reports, "pilot_report", return_value="the report") as report,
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
        report = self.report("bump_reasons", on=lambda family, check, number, _: (201 if number % 2 else 49.5, 1.0))
        self.assertIn("+0.0% [-16.5%, +19.8%]", report)

    def test_a_gain_that_only_one_check_shows_does_not_count(self):
        report = self.report("target_phases", on=lambda family, check, *_: (70, 0.7) if "200" in family and check == 0 else (100, 1.0))
        self.assertIn("FAIL", self.verdict(report))

    def test_target_phases_counts_only_satisfiable_random_3sat_and_bump_reasons_any_family(self):
        gain = lambda family, *_: (70, 0.7) if "150" in family else (100, 1.0)  # noqa: E731
        self.assertIn("FAIL", self.verdict(self.report("target_phases", on=gain)))
        self.assertIn("PASS", self.verdict(self.report("bump_reasons", on=gain)))

    def test_bump_reasons_needs_the_whole_interval_below_zero_and_target_phases_does_not(self):
        # Half of the formulas need 2 conflicts and half 2001 against 101 before: a big gain that could be luck.
        def noisy(family, check, number, interpreter):
            conflicts = (1 if number < 5 else 2000) if "200" in family else 100
            return conflicts, (conflicts + 1) / 101  # the same time per conflict

        self.assertIn("PASS", self.verdict(self.report("target_phases", on=noisy)))
        report = self.report("bump_reasons", on=noisy)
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
        report = self.report("bump_reasons", on=lambda *_: (100, 1.0), off=lambda family, number: (100, 240 if number < 5 and "200" in family else 1.0))
        # The conflicts did not change, so the verdict must not say that they did.
        self.assertIn("less PAR-2", self.verdict(report))
        self.assertNotIn("fewer conflicts", self.verdict(report))

    def test_a_fixed_start_up_time_is_not_a_cost_per_conflict(self):
        # 20 ms to start and 0.4 ms for each conflict, with and without the option. A tiny family needs half the conflicts.
        def seconds(conflicts, start):
            return conflicts, start + conflicts * 0.0004

        report = self.report("bump_reasons", on=lambda family, *_: seconds(15, 0.02) if "200" in family else seconds(5000, 0.02), off=lambda family, _: seconds(30, 0.02) if "200" in family else seconds(5000, 0.02))
        self.assertIn("PASS", self.verdict(report))

    def test_a_run_that_died_counts_as_unfinished(self):
        # A formula has 6 copies in a check: with all of them dead, 6 of 60 runs do not finish.
        def on(family, check, number, interpreter):
            if "150" in family and number == 0 and interpreter == "python":
                return 100, None
            return (70, 0.7) if "200" in family else (100, 1.0)

        report = self.report("bump_reasons", on=on)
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
        for option in ("target_phases", "bump_reasons"):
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

        report = self.report("bump_reasons", on=on, off=off)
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
        report = self.report("bump_reasons", on=lambda *_: (0, 1.0, 0), off=lambda *_: (0, 1.0, 0))
        cells = self.row_cells(report, "CPython", "Random 3-SAT, 200 variables", 1)
        self.assertEqual(cells[12:14], ["-", "-"])
        self.assertIn("Propagations per conflict: -; time per propagation: -.", report)

        # Mixed rows: first formula has propagations (20% slower per prop), others omit it.
        report_mixed = self.report(
            "bump_reasons",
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
                mock.patch.object(mark_reports, "mark_report", return_value="the verdict") as report,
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
            mock.patch.object(compare_solvers, "_option_fields", return_value={"bump_reasons"}),
            mock.patch.object(compare_solvers, "compare", side_effect=AssertionError("ran")),
            self.assertRaisesRegex(SystemExit, "sudoku-1"),
        ):
            compare_solvers.main(["--option", "bump_reasons"])

    def test_an_option_that_cdcl_does_not_have_is_refused_before_any_run(self):
        with mock.patch.object(compare_solvers, "compare", side_effect=AssertionError("ran")):
            with mock.patch.object(compare_solvers, "_option_fields", return_value=set()), self.assertRaisesRegex(SystemExit, "CDCL has no option target_phases"):
                compare_solvers.main(["--option", "target_phases"])
            for argv in (["--option", "restarts"], ["--option", "target_phases", "--pilot"]):
                with self.subTest(argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    compare_solvers.main(argv)


class SimplifyMarkTests(unittest.TestCase):
    """The pass mark run of the simplify settings for one solver (PRE-8, #907)."""

    SETS = {name: tuple(Entry(f"{name}-{i}", Encoded("n_queens", {}), STATUS_SAT if name == "Easy" else STATUS_UNSAT, "") for i in range(12)) for name in ("Easy", "Hard")}
    QUEENS = {"cdcl": {"N-Queens 40": (Entry("Queens-40", Encoded("n_queens", {}), STATUS_SAT, ""),)}}

    def setting(self, run):
        switches = {name: run.options[name] for name in simplify_switches("off")}
        return next(value for value in ("off", *SIMPLIFY_SETTINGS) if simplify_switches(value) == switches)

    def report(self, seconds, solver="cdcl", keep=lambda run: True, sets=None):
        """The report of made-up rows: `seconds(family, setting, check, number, interpreter)` of a run; "gave up" is an UNKNOWN after 1 s."""

        def row(run):
            family, number = run.entry.name.rsplit("-", 1)
            check = next((check for check, seeds in enumerate(mark_seeds(family)) if run.shuffle_seed in seeds), 0)
            found = seconds(family, self.setting(run), check, int(number), run.interpreter)
            status, elapsed = (STATUS_UNKNOWN, 1.0) if found == "gave up" else (STATUS_TIMEOUT if found >= 120 else run.entry.status, found)
            return {"run": run.identity, "status": status, "elapsed": elapsed, "wall": elapsed, "stats": {}, "error": None, "wrong": None}

        with mock.patch.multiple(compare_solvers, MAIN_SET=sets or self.SETS, QUEENS_SET=self.QUEENS):
            return simplify_report(solver, [row(run) for run in simplify_runs(solver) if keep(run)], 120)

    def line(self, report, start):
        return next(line for line in report.splitlines() if line.startswith(start))

    def test_each_copy_runs_with_every_setting_in_turn_and_queens_has_its_original_order(self):
        for solver in ("cdcl", "dpll", "walksat", "probsat"):
            runs = simplify_runs(solver)
            turns = [runs[index : index + 5] for index in range(0, len(runs), 5)]
            with self.subTest(solver):
                for turn in turns:
                    self.assertEqual([self.setting(run) for run in turn], ["off", *SIMPLIFY_SETTINGS])
                    self.assertEqual(len({(run.entry.name, run.shuffle_seed, run.solver, run.interpreter) for run in turn}), 1)
                self.assertEqual([run.interpreter for run in runs], ["python"] * (len(runs) // 2) + ["pypy"] * (len(runs) // 2))
                self.assertEqual(len({json.dumps(run.identity, sort_keys=True) for run in runs}), len(runs))
                copies = [(turn[0].entry.name, turn[0].shuffle_seed) for turn in turns if turn[0].interpreter == "python"]
                families = SMALL_SET if solver == "dpll" else MAIN_SET
                for family, entries in families.items():
                    names = {entry.name for entry in entries}
                    found = [(name, seed) for name, seed in copies if name in names]
                    wanted = [entry.name for entry in entries if solver in ("cdcl", "dpll") or entry.status == STATUS_SAT][:10]
                    self.assertEqual(set(found), {(name, seed) for name in wanted for seeds in mark_seeds(family) for seed in seeds})
                queens = {entry.name: {seed for name, seed in copies if name == entry.name} for entries in QUEENS_SET[solver].values() for entry in entries}
                self.assertEqual(len(queens), 2)
                self.assertEqual(set(map(frozenset, queens.values())), {frozenset(range(5))})

    def test_seed_0_is_the_original_formula(self):
        copy, renamed = shuffled(FIRST, 0)
        self.assertEqual((copy, renamed), (FIRST, {1: 1, 2: 2, 3: 3}))

    def test_the_listed_queens_are_the_formulas_of_our_encoder(self):
        for entry in {entry.name: entry for families in QUEENS_SET.values() for entries in families.values() for entry in entries}.values():
            with self.subTest(entry.name):
                load_formula(entry)

    def test_a_setting_that_gains_without_a_slower_family_becomes_the_default(self):
        times = {"off": 10.0, "basic": 8.0, "probing": 5.0, "elimination": 9.5, "all": 6.0}
        report = self.report(lambda family, setting, *_: times[setting] if family == "Hard" else 1.0)
        self.assertEqual(self.line(report, "Default"), "Default for CDCL: Simplify first on, with Probing on and Elimination off.")
        for start, text in (("- Basic:", "gains on Hard"), ("- Basic + Probing:", "gains on Hard"), ("- Basic + Elimination:", "no gain")):
            self.assertIn(text, self.line(report, start))

    def test_a_gain_needs_10_percent_in_both_checks_with_the_whole_interval_below_zero(self):
        for seconds in (
            lambda family, setting, check, number, _: 10.0 if setting == "off" else 9.1,
            lambda family, setting, check, number, _: 10.0 if setting == "off" or check == 1 else 5.0,
            lambda family, setting, check, number, _: 10.0 if setting == "off" else 1.0 if number < 3 else 20.0,
            lambda family, setting, check, number, interpreter: 10.0 if setting == "off" or interpreter == "python" else 5.0,
        ):
            self.assertIn("Simplify first off", self.line(self.report(seconds), "Default"))

    def test_a_family_that_is_clearly_slower_in_both_checks_keeps_it_off(self):
        def seconds(slower, checks):
            return lambda family, setting, check, *_: 10.0 if setting == "off" else 5.0 if family == "Hard" else slower if check in checks else 10.0

        self.assertIn("Simplify first off", self.line(self.report(seconds(10.6, (0, 1))), "Default"))
        self.assertIn("clearly slower on Easy", self.line(self.report(seconds(10.6, (0, 1))), "- Basic:"))
        for slower, checks in ((10.4, (0, 1)), (18.0, (0,))):  # below 5%, and in one check only
            self.assertIn("Simplify first on", self.line(self.report(seconds(slower, checks)), "Default"))

    def test_a_slowdown_below_a_tenth_of_a_second_is_reported_and_does_not_count(self):
        def seconds(easy, queens=0.2):
            return lambda family, setting, *_: (0.2 if setting == "off" else easy) if family == "Easy" else (0.2 if setting == "off" else queens) if family == "Queens" else 10.0 if setting == "off" else 5.0

        report = self.report(seconds(0.29, queens=0.29))  # 45% slower, but 0.09 s
        self.assertEqual(self.line(report, "Default"), "Default for CDCL: Simplify first on, with Probing off and Elimination off.")
        self.assertNotIn("clearly slower", self.line(report, "- Basic:"))
        self.assertIn("slower by less than 0.1 s per run in a check on Easy, N-Queens 40", self.line(report, "- Basic:"))
        self.assertIn("Simplify first off", self.line(self.report(seconds(0.31)), "Default"))
        # On both sides of the limit in the two checks: it does not count, and the report still names it.
        mixed = self.report(lambda family, setting, check, *_: 1.0 if setting == "off" else 0.5 if family != "Easy" else 1.09 if check else 1.11)
        self.assertIn("Simplify first on", self.line(mixed, "Default"))
        self.assertIn("slower by less than 0.1 s per run in a check on Easy", self.line(mixed, "- Basic:"))
        # Lost runs count whatever the time of the others.
        lost = self.report(lambda family, setting, check, number, _: 0.2 if setting == "off" else 120 if number == 0 and family == "Easy" else 0.1)
        self.assertIn("clearly slower on Easy", self.line(lost, "- Basic:"))

    def test_fewer_solved_runs_are_clearly_slower_also_when_local_search_gives_up_early(self):
        for lost in (120, "gave up"):
            report = self.report(lambda family, setting, check, number, _, lost=lost: 10.0 if setting == "off" else lost if number == 0 else 5.0)
            with self.subTest(lost):
                self.assertIn("54/60", report)
                self.assertIn("clearly slower on Easy, Hard", self.line(report, "- Basic:"))

    def test_an_unsolved_run_costs_twice_the_limit_and_each_family_counts_the_same(self):
        # Basic does not finish one formula of ten of Hard: 240 s. Every other run takes 5 s.
        report = self.report(lambda family, setting, check, number, _: "gave up" if setting == "basic" and number == 0 and family == "Hard" else 5.0)
        self.assertIn("| Hard | 5.00 | 28.50 | 5.00 | 5.00 | 5.00 |", report)
        self.assertIn("| All families | 5.00 | 16.75 | 5.00 | 5.00 | 5.00 |", report)

        # Fewer runs of one family do not make it count less.
        few = {**self.SETS, "Hard": self.SETS["Hard"][:2]}
        report = self.report(lambda family, setting, *_: 5.0 if setting == "off" else 1.0 if family == "Hard" else 4.0, sets=few)
        self.assertIn("| All families | 5.00 | 2.50 | 2.50 | 2.50 | 2.50 |", report)

    def test_the_default_is_the_best_setting_that_passes_the_marks_and_beats_off(self):
        # All three steps have the lowest PAR-2, and are clearly slower on one family. Basic passes.
        def seconds(family, setting, *_):
            return {"off": 10.0, "all": 1.0 if family == "Hard" else 11.0}.get(setting, 8.0)

        self.assertEqual(self.line(self.report(seconds), "Default"), "Default for CDCL: Simplify first on, with Probing off and Elimination off.")
        # A gain on one family, and a few very slow runs on the other: too uneven for "clearly slower", but Off has the lower PAR-2.
        slow = self.report(lambda family, setting, check, number, _: 10.0 if setting == "off" else 8.0 if family != "Hard" else 110.0 if number == 9 else 9.0)
        self.assertIn("Simplify first off", self.line(slow, "Default"))

    def test_an_unfinished_turn_is_left_out_of_the_mean_par_2(self):
        runs = [run for run in simplify_runs("cdcl") if run.entry.name == MAIN_SET["Logistics planning"][0].name]
        # One whole turn, and the first run of the next one: a timeout with Off.
        rows = [{"run": run.identity, "status": STATUS_SAT, "elapsed": 1.0, "wall": 1.0, "stats": {}, "error": None, "wrong": None} for run in runs[:6]]
        rows[5].update(status=STATUS_TIMEOUT, elapsed=120.0)
        self.assertEqual(self.line(simplify_report("cdcl", rows, 120), "| Logistics planning"), "| Logistics planning | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 |")

    def test_queens_is_reported_apart_and_asks_for_the_owner(self):
        report = self.report(lambda family, setting, *_: 10.0 if setting == "off" else 30.0 if "Queens" in family else 5.0)
        default = self.line(report, "Default")
        self.assertIn("Simplify first on", default)
        self.assertIn("needs the owner's yes: clearly slower on N-Queens 40", default)

    def test_the_gain_of_a_step_over_basic_is_reported_too(self):
        report = self.report(lambda family, setting, *_: 10.0 if setting == "off" else 5.0)
        self.assertIn("| Hard | 1 | 60/60 | 60/60 | 60/60 | 600.0 | 300.0 | -50.0% [-50.0%, -50.0%] |", report)
        self.assertIn("gains on Easy, Hard", self.line(report, "- Basic + Probing:"))
        self.assertIn("over Basic alone: no gain", self.line(report, "- Basic + Probing:"))

    def test_local_search_has_no_family_without_a_solution(self):
        with mock.patch.multiple(compare_solvers, MAIN_SET=self.SETS, QUEENS_SET={"walksat": {}}):
            runs = simplify_runs("walksat")
        self.assertEqual({run.entry.name.split("-")[0] for run in runs}, {"Easy"})
        self.assertEqual({run.options["random_seed"] for run in runs}, {1})

    def test_a_partial_report_gives_no_default(self):
        report = self.report(lambda family, setting, *_: 10.0 if setting == "off" else 5.0, keep=lambda run: run.shuffle_seed < 7)
        self.assertIn("Not final", report)
        self.assertIn("not yet", self.line(report, "Default"))

    def test_the_command_writes_a_file_for_each_solver_and_progress_reads_it(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(compare_solvers, "RESULTS_FOLDER", Path(folder)), contextlib.redirect_stdout(io.StringIO()) as output:
            with (
                mock.patch.object(compare_solvers, "compare", return_value=[]) as runner,
                mock.patch.object(compare_solvers, "load_formula"),
            ):
                compare_solvers.main(["--simplify", "dpll"])
            runs, limit, path = runner.call_args.args
            self.assertEqual((runs, limit, path.name), (simplify_runs("dpll"), LIMIT_SECONDS, "simplify-dpll.jsonl"))
            self.assertIn("Default for DPLL", (Path(folder) / "simplify-dpll.md").read_text())
            output.truncate(0)
            path.write_text('{"limit_seconds": 7}\n')
            compare_solvers.main(["--simplify", "dpll", "--progress"])
            self.assertIn("limit 7 s", output.getvalue())
        for argv in (["--simplify", "dpll", "--option", "bump_reasons"], ["--simplify", "dpll", "--screen"], ["--simplify", "dpll", "--run-all"], ["--simplify", "dpll", "--pilot"]):
            with self.subTest(argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                compare_solvers.main(argv)


def crash_or_solve(connection, solver, options, give_up_after):
    """A reference child that crashes, as C++ code does, in the MiniSat run alone."""
    if solver == "minisat22":
        connection.recv()
        connection.send(None)  # the solving starts
        os._exit(139)
    compare_solvers._reference_child(connection, solver, options, give_up_after)


def crash_at_once(*args):
    """A reference child that dies before it has read its clauses, as when the memory is full."""
    os._exit(139)


def crash_in_the_answer(connection, *args):
    """A reference child that dies after the first bytes of a message."""
    connection.recv()
    connection.send(None)
    os.write(connection.fileno(), struct.pack("!i", 1000) + b"half")
    os._exit(139)


class ReferenceTests(unittest.TestCase):
    """MiniSat and CaDiCaL, each run in a process of its own (SOLT-10, #888)."""

    HARD = {"variables": 550, "ratio": 4.3, "mode": "random", "seed": 1}  # CaDiCaL needs far more than a minute

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "full.jsonl"
        pypy = mock.patch.object(compare_solvers, "find_pypy", return_value={"path": sys.executable, "version": "3.10.14"})
        pypy.start()
        self.addCleanup(pypy.stop)

    def compare(self, runs, limit=60):
        self.output = io.StringIO()
        with contextlib.redirect_stdout(self.output):
            return compare(runs, limit, self.path)

    def test_the_app_does_not_know_the_reference_solvers(self):
        root = compare_solvers.ROOT
        self.assertRegex((root / "requirements-dev.txt").read_text(encoding="utf-8"), r"(?m)^python-sat==\S+$")
        self.assertNotIn("python-sat", (root / "requirements.txt").read_text(encoding="utf-8"))
        self.assertFalse(set(compare_solvers.REFERENCE_SOLVERS) & {spec.key for spec in all_solvers()})
        for package in ("sat_core", "sat_web", "problems", "solvers"):
            for path in (root / package).rglob("*.py"):
                self.assertNotIn("pysat", path.read_text(encoding="utf-8"), path)

    def test_each_reference_row_answers_sat_and_unsat_with_its_counts_and_memory(self):
        rows = self.compare([run for entry in (QUEENS4, QUEENS3) for run in compare_solvers.reference_runs(entry, 1)])
        header = json.loads(self.path.read_text(encoding="ascii").splitlines()[0])
        self.assertEqual(header["reference_solvers"], {"minisat22": "2.2", "cadical195": "1.9.5", "python-sat": "1.9.dev28"})
        self.assertIn("queens4 cadical195 on c++ SAT", self.output.getvalue())
        self.assertIn("queens4 cadical195 like CDCL on c++ SAT", self.output.getvalue())
        self.assertEqual([row["status"] for row in rows], [STATUS_SAT] * 3 + [STATUS_UNSAT] * 3)
        self.assertEqual([row["run"]["solver"] for row in rows], ["minisat22", "cadical195", "cadical195"] * 2)
        for row in rows:
            self.assertEqual((row["run"]["interpreter"], row["error"], row["wrong"]), ("c++", None, None))
            self.assertLess(0, row["stats"]["load_seconds"])
            self.assertLess(row["stats"]["load_seconds"], row["elapsed"])
            self.assertLess(row["elapsed"], row["wall"])
            self.assertLessEqual({"conflicts", "decisions", "propagations", "restarts"}, row["stats"].keys())
            self.assertLess(0, row["stats"]["baseline_memory_mb"])
            self.assertLessEqual(row["stats"]["baseline_memory_mb"], row["stats"]["peak_memory_mb"])

    def test_the_peak_memory_is_read_before_and_after_the_solving_in_the_process_of_the_run(self):
        clauses = build_problem("random_3sat", {**self.HARD, "variables": 60_000, "ratio": 3.0}).clauses
        here = compare_solvers.peak_memory_mb()  # with the formula
        small = compare_solvers._run_reference(FIRST, "minisat22", {}, 60).stats
        large = compare_solvers._run_reference(clauses, "minisat22", {}, 60).stats
        self.assertLess(small["peak_memory_mb"] - small["baseline_memory_mb"], 5)
        self.assertGreater(large["peak_memory_mb"] - large["baseline_memory_mb"], 5)  # what the solver added to the formula
        self.assertGreater(large["baseline_memory_mb"], small["baseline_memory_mb"])  # the formula is in the first reading
        self.assertLess(small["peak_memory_mb"], here)  # a process of its own, without the formula of this one

    def test_a_wrong_answer_of_a_reference_solver_stops_the_script(self):
        wrong = Entry("queens4", QUEENS4.source, STATUS_UNSAT, QUEENS4.cnf_sha256)
        with self.assertRaisesRegex(ComparisonError, "the answer is SAT, but the known status is UNSAT"):
            self.compare([Run(wrong, 1, "cadical195", {}, "c++")])

    def test_cadical_set_up_like_cdcl_follows_the_defaults_of_cdcl(self):
        options = compare_solvers.cadical_like_cdcl()
        self.assertEqual((options["reluctant"], options["target"], options["minimize"], options["bumpreason"]), (100, 1, 1, 0))
        later = mock.Mock(key="cdcl", default_options=lambda: {"restart_interval": 50, "target_phases": False, "minimise_learned": False, "bump_reasons": True})
        with mock.patch.object(compare_solvers, "all_solvers", return_value=[later]):
            options = compare_solvers.cadical_like_cdcl()
        self.assertEqual((options["reluctant"], options["target"], options["minimize"], options["bumpreason"]), (50, 0, 0, 1))

    def test_each_setting_of_cadical_set_up_like_cdcl_changes_its_search(self):
        # PySAT ignores an option name that CaDiCaL does not know, so a typo would change nothing without an error.
        clauses = build_problem("random_3sat", {**self.HARD, "variables": 200, "seed": 1}).clauses

        def counts(options):
            stats = compare_solvers._run_reference(clauses, "cadical195", options, 60).stats
            return [stats[name] for name in ("conflicts", "decisions", "propagations", "restarts")]

        options = compare_solvers.cadical_like_cdcl()
        alike = counts(options)
        self.assertEqual(counts({**options, "no such option": 1}), alike)  # the same search twice, so a difference below is the setting's
        for name, value in options.items():
            with self.subTest(name):
                self.assertNotEqual(counts({**options, name: 1 - value if value in (0, 1) else 2 * value}), alike)

    def test_a_run_that_reaches_the_limit_is_ended_and_has_empty_counts(self):
        hard = Entry("hard", Encoded("random_3sat", self.HARD), STATUS_UNSAT, cnf_sha256(build_problem("random_3sat", self.HARD).clauses))
        rows = self.compare(compare_solvers.reference_runs(hard, 1), limit=0.2)
        for row in rows:
            self.assertEqual((row["status"], row["error"], row["stats"]), (STATUS_TIMEOUT, None, {"baseline_memory_mb": None, "peak_memory_mb": None}))
            self.assertGreater(row["elapsed"], 0.1)
            self.assertLess(row["elapsed"], 5)
        self.assertEqual(multiprocessing.active_children(), [])

    def test_a_crash_or_an_error_of_a_reference_solver_gives_one_error_row_and_the_other_runs_go_on(self):
        unknown = Run(QUEENS4, 1, "no such solver", {}, "c++")  # PySAT raises for it, as Python does when the memory is full
        with mock.patch.object(compare_solvers, "_reference_child", crash_or_solve):
            rows = self.compare([*compare_solvers.reference_runs(QUEENS4, 1)[:2], unknown, Run(QUEENS4, 1, "cdcl")])
        self.assertEqual([row["status"] for row in rows], [STATUS_ERROR, STATUS_SAT, STATUS_ERROR, STATUS_SAT])
        self.assertIn("exit code 139", rows[0]["error"])
        self.assertIn("NoSuchSolverError", rows[2]["error"])
        for row in (rows[0], rows[2]):
            self.assertEqual(row["stats"], {"baseline_memory_mb": None, "peak_memory_mb": None})
        self.assertIn("2 runs ended as ERROR", self.output.getvalue())

    def test_a_crash_at_any_moment_gives_an_error_and_not_an_exception(self):
        large = [[1, 2, 3]] * 300_000  # more than a pipe holds
        for child in (crash_at_once, *([] if os.name == "nt" else [crash_in_the_answer])):  # Windows sends whole messages
            with self.subTest(child.__name__), mock.patch.object(compare_solvers, "_reference_child", child):
                result = compare_solvers._run_reference(large, "minisat22", {}, 20)
                self.assertEqual((result.status, result.solution, result.stats), (STATUS_ERROR, None, {}))
                self.assertIn("exit code 139", result.error)

    def test_a_child_that_nobody_ends_stops_by_itself(self):
        # As after a kill of the script. CaDiCaL never lets another Python thread run, so no thread can watch for that.
        clauses = build_problem("random_3sat", self.HARD).clauses
        connection, other_end = multiprocessing.Pipe()
        child = multiprocessing.get_context("spawn").Process(target=compare_solvers._reference_child, args=(other_end, "cadical195", {}, 3))
        child.start()
        self.addCleanup(child.kill)
        other_end.close()
        connection.send(clauses)
        self.assertIsNone(connection.recv())  # the solving starts
        child.join(30)
        self.assertEqual(child.exitcode, 1)

    def test_without_python_sat_only_the_reference_solvers_are_missing(self):
        for module in ("pysat", "pysolvers"):  # not installed, and a C++ part that cannot be loaded
            with self.subTest(module), mock.patch.dict(sys.modules, {module: None}):
                sys.modules.pop("pysat.solvers", None)
                with self.assertRaisesRegex(ComparisonError, f"{module}.*requirements-dev.txt"):
                    self.compare(compare_solvers.reference_runs(QUEENS4, 1))
                self.assertFalse(self.path.exists())
        with mock.patch.dict(sys.modules, {"pysat": None}):
            self.assertEqual(self.compare([Run(QUEENS4, 1, "cdcl")])[0]["status"], STATUS_SAT)


QUEENS8 = queens(8, STATUS_SAT)  # CaDiCaL removes 8 of its 64 variables and leaves the search to do


class SimplifiedTests(unittest.TestCase):
    """The formula after CaDiCaL simplified it (SOLT-11, #889)."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "full.jsonl"
        pypy = mock.patch.object(compare_solvers, "find_pypy", return_value={"path": sys.executable, "version": "3.10.14"})
        pypy.start()
        self.addCleanup(pypy.stop)
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)

    def compare(self, runs):
        self.output = io.StringIO()
        with contextlib.redirect_stdout(self.output):
            return compare(runs, 60, self.path)

    def both(self, entry, solver="cdcl", interpreter="python"):
        return [Run(entry, 1, solver, {}, interpreter, version) for version in ("original", "cadical")]

    def test_the_solver_gets_the_simplified_formula_and_its_answer_is_checked_against_the_original(self):
        seen = []

        def spy(clauses, *args, **kwargs):
            seen.append({abs(lit) for clause in clauses for lit in clause})
            return run_solver(clauses, *args, **kwargs)

        with mock.patch.object(compare_solvers, "run_solver", spy):
            original, simplified = self.compare(self.both(QUEENS8))
        self.assertEqual([len(variables) for variables in seen], [64, 56])
        self.assertEqual(original["run"], {"formula": "queens8", "shuffle_seed": 1, "solver": "cdcl", "options": {}, "interpreter": "python"})
        # Every row has the two columns, and they are empty on the original.
        self.assertEqual((original["simplify_seconds"], original["solved_by_simplifying"]), (None, False))
        self.assertEqual(simplified["run"], {**original["run"], "version": "cadical"})
        # SAT and not wrong: the removed variables got their values back before the check.
        self.assertEqual((simplified["status"], simplified["wrong"], simplified["solved_by_simplifying"]), (STATUS_SAT, None, False))
        self.assertGreater(simplified["simplify_seconds"], 0)
        header = json.loads(self.path.read_text(encoding="ascii").splitlines()[0])
        self.assertIn("cadical195", header["reference_solvers"])  # it made the formulas, also in a file without its rows
        self.assertIn("queens8 simplified cdcl on python SAT", self.output.getvalue())

    def test_the_time_to_simplify_is_not_in_any_other_time_of_the_row(self):
        from pysat.process import Processor

        process = Processor.process

        def slow(*args, **kwargs):
            time.sleep(3)
            return process(*args, **kwargs)

        with mock.patch.object(Processor, "process", slow):
            rows = self.compare([Run(QUEENS8, seed, "minisat22", {}, "c++", "cadical") for seed in (1, 2)])
        self.assertGreaterEqual(rows[0]["simplify_seconds"], 3)
        self.assertEqual(rows[1]["simplify_seconds"], rows[0]["simplify_seconds"])  # one formula is simplified once
        for row in rows:
            self.assertLess(row["elapsed"], 3)
            self.assertLess(row["wall"], 3)

    def test_the_order_of_the_clauses_does_not_change_the_simplified_formula(self):
        # An encoder that only changes its order keeps the CNF hash, so a continued run must get the same formula.
        clauses = build_problem("n_queens", {"size": 8}).clauses
        reordered = [clause[::-1] for clause in clauses[::-1]]
        self.assertEqual(compare_solvers.simplify(reordered).clauses, compare_solvers.simplify(clauses).clauses)

    def test_a_continued_run_keeps_the_time_to_simplify_of_the_finished_rows(self):
        runs = [Run(QUEENS8, seed, "minisat22", {}, "c++", "cadical") for seed in (1, 2)]
        first = self.compare(runs[:1])[0]
        rows = self.compare(runs)
        self.assertEqual(rows[1]["simplify_seconds"], first["simplify_seconds"])

    def test_ctrl_c_while_simplifying_stops_as_in_a_run(self):
        from pysat.process import Processor
        from pysolvers import error  # what PySAT raises for a SIGINT during process()

        with (
            mock.patch.object(Processor, "process", side_effect=error("Caught keyboard interrupt")),
            self.assertRaises(KeyboardInterrupt),
        ):
            compare_solvers.simplify(FIRST)
        with mock.patch.object(Processor, "process", side_effect=error("another")), self.assertRaises(error):
            compare_solvers.simplify(FIRST)

    def test_a_formula_that_simplifying_solves_says_so_and_starts_no_solver(self):
        runs = [run for entry in (QUEENS4, QUEENS3) for run in (*self.both(entry)[1:], *self.both(entry, "minisat22", "c++")[1:])]
        never = AssertionError("a solver started")
        with mock.patch.object(compare_solvers, "run_solver", side_effect=never), mock.patch.object(compare_solvers, "_run_reference", side_effect=never):
            rows = self.compare(runs)
        self.assertEqual([row["status"] for row in rows], [STATUS_SAT] * 2 + [STATUS_UNSAT] * 2)
        for row in rows:
            self.assertEqual((row["solved_by_simplifying"], row["elapsed"], row["error"], row["wrong"]), (True, None, None, None))
            self.assertEqual(row["stats"], {"baseline_memory_mb": None, "peak_memory_mb": None})
            self.assertGreater(row["simplify_seconds"], 0)
        self.assertIn("queens4 simplified cdcl on python SAT by simplifying", self.output.getvalue())
        # A run without a solver has no time, so nothing is measured again.
        again = [Run(entry.entry, 1, entry.solver, {}, entry.interpreter, "cadical", 2) for entry in runs]
        self.assertEqual(len(self.compare([*runs, *again])), len(rows))

    def test_a_wrong_answer_on_the_simplified_formula_stops_the_script(self):
        from pysat.process import Processor

        wrong_status = Entry("queens4", QUEENS4.source, STATUS_UNSAT, QUEENS4.cnf_sha256)
        with self.assertRaisesRegex(ComparisonError, "the answer is SAT, but the known status is UNSAT"):
            self.compare(self.both(wrong_status)[1:])
        # A model that the rebuilding spoils is caught against the original formula.
        self.path.unlink()
        with mock.patch.object(Processor, "restore", return_value=[]), self.assertRaisesRegex(ComparisonError, "does not satisfy the original formula"):
            self.compare(self.both(QUEENS8)[1:])
        # The rebuilding can repair a bad model, so the answer is checked against the simplified formula first.
        self.path.unlink()
        bad = mock.Mock(return_value=SolveResult(solver="cdcl", status=STATUS_SAT, elapsed=0.1, solution={}, clauses=0))
        with mock.patch.object(compare_solvers, "run_solver", bad), self.assertRaisesRegex(ComparisonError, "does not satisfy the simplified formula"):
            self.compare(self.both(QUEENS8)[1:])


def dying_screen_run(task):
    """A screen run whose worker process dies, as after an out-of-memory kill."""
    os._exit(1)


def failing_screen_run(task):
    return {"run": task[0].identity, "status": STATUS_ERROR, "stats": {}, "error": "the solver broke", "wrong": None}


class ScreenTests(unittest.TestCase):
    """The screen of one CDCL option by its conflicts, and the mark run that stops early (#952)."""

    FAMILY = "Random 3-SAT, 200 variables"
    # All eight clauses of three variables: UNSAT, and CDCL needs more than one conflict for it.
    EIGHT = [[a, 2 * b, 3 * c] for a in (1, -1) for b in (1, -1) for c in (1, -1)]

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        (self.folder / "eight.cnf").write_bytes(cnf(self.EIGHT))
        entry = Entry("eight", Satlib("RND3SAT/tiny.tar.gz", "eight.cnf"), STATUS_UNSAT, cnf_sha256(self.EIGHT))
        for name, value in (("MAIN_SET", {self.FAMILY: (entry,)}), ("SATLIB_FOLDER", self.folder), ("RESULTS_FOLDER", self.folder / "results")):
            patch = mock.patch.object(compare_solvers, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def screen(self, option="target_phases", workers=1, limit=300_000):
        with contextlib.redirect_stdout(io.StringIO()):
            return screen(option, workers, limit)

    def row(self, report):
        return [cell.strip() for cell in next(line for line in report.splitlines() if line.startswith(f"| {self.FAMILY} |")).split("|")[1:-1]]

    def test_no_seed_of_a_screen_is_a_seed_of_a_mark_run(self):
        for family in ("Logistics planning", "Sudoku 25x25, 40% givens", self.FAMILY):
            with self.subTest(family):
                self.assertFalse(set(screen_seeds(family)) & {seed for seeds in mark_seeds(family) for seed in seeds})
                self.assertEqual(screen_seeds(family)[0], 9000)
        self.assertEqual([len(screen_seeds(family)) for family in ("Logistics planning", "Sudoku 25x25, 40% givens", self.FAMILY)], [15, 6, 6])
        off, on = screen_runs("target_phases")[:2]
        self.assertEqual((off.shuffle_seed, off.options, on.options), (on.shuffle_seed, {"target_phases": False}, {"target_phases": True}))

    def test_the_table_does_not_depend_on_the_number_of_workers_and_no_result_file_appears(self):
        report = self.screen(workers=1)
        self.assertEqual(report, self.screen(workers=3))
        self.assertEqual(self.row(report)[1:4], ["6", "0", "0"])
        self.assertRegex(self.row(report)[4], r"% \[")
        self.assertNotIn("PASS", report)
        self.assertNotIn("cannot decide", report)
        self.assertFalse(list((self.folder / "results").glob("*.json*")))

    def test_a_run_that_reaches_the_conflict_limit_is_counted_apart(self):
        # The setting of the app must not move the solver out of the worker, which holds the limit.
        with mock.patch.dict(os.environ, {SOLVER_PYTHON_ENV: sys.executable}):
            report = self.screen(limit=1)
        self.assertEqual(self.row(report)[1:5], ["0", "6", "6", "-"])
        self.assertIn("left out of the change", report)

    def test_a_worker_that_dies_ends_the_screen_with_an_error(self):
        with mock.patch.object(compare_solvers, "_screen_row", dying_screen_run), self.assertRaisesRegex(ComparisonError, "worker process"):
            self.screen(workers=2)

    def test_the_workers_end_when_the_screen_is_killed(self):
        # Workers that go on keep the lock, and then no mark run can start.
        code = (
            "import time\n"
            "from concurrent.futures import ProcessPoolExecutor\n"
            "from scripts.compare_solvers import _screen_worker\n"
            "if __name__ == '__main__':\n"
            "    pool = ProcessPoolExecutor(2, initializer=_screen_worker, initargs=(1,))\n"
            "    tasks = pool.map(time.sleep, [600, 600])\n"
            "    time.sleep(2)\n"
            "    print('ready', flush=True)\n"
            "    list(tasks)\n"
        )
        screen_process = subprocess.Popen([sys.executable, "-c", code], cwd=compare_solvers.ROOT, stdout=subprocess.PIPE)
        self.addCleanup(screen_process.stdout.close)
        self.assertEqual(screen_process.stdout.readline().strip(), b"ready")
        screen_process.kill()
        screen_process.communicate(timeout=30)  # the workers share this pipe, so it ends only when they do

    def test_the_screen_prints_the_message_of_a_run_that_failed(self):
        output = io.StringIO()
        with mock.patch.object(compare_solvers, "_screen_row", failing_screen_run), contextlib.redirect_stdout(output):
            screen("target_phases", 1)
        self.assertIn("eight, shuffle 9000: the solver broke", output.getvalue())

    def test_conflicts_cannot_decide_an_option_whose_mark_is_in_time(self):
        with mock.patch.object(compare_solvers, "screen_runs", return_value=[]):
            self.assertIn("Conflicts cannot decide minimise_learned", self.screen("minimise_learned"))

    def test_a_wrong_answer_ends_the_screen(self):
        wrong = Entry("eight", Satlib("RND3SAT/tiny.tar.gz", "eight.cnf"), STATUS_SAT, cnf_sha256(self.EIGHT))
        with mock.patch.object(compare_solvers, "MAIN_SET", {self.FAMILY: (wrong,)}), self.assertRaisesRegex(ComparisonError, "Wrong answer on eight"):
            self.screen(workers=2)

    def test_the_command_runs_the_screen_on_pypy(self):
        command = ["/some/pypy3", compare_solvers.__file__, "--option", "target_phases", "--screen", "--workers", "2"]
        for system, patched in (("posix", "os.execv"), ("nt", "subprocess.run")):
            with (
                self.subTest(system),
                mock.patch.object(compare_solvers, "find_pypy", return_value={"path": "/some/pypy3"}),
                mock.patch.object(compare_solvers, "_option_fields", return_value={"target_phases"}),
                mock.patch.object(compare_solvers, "_system", system),
                # execv does not return; the stand-ins end the command in its place.
                mock.patch(f"scripts.compare_solvers.{patched}", side_effect=SystemExit(1) if system == "posix" else None,
                           return_value=mock.Mock(returncode=1)) as run,
                self.assertRaises(SystemExit) as ended,
            ):
                compare_solvers.main(["--option", "target_phases", "--screen", "--workers", "2"])
            self.assertEqual(ended.exception.code, 1)
            self.assertEqual(run.call_args.args, ("/some/pypy3", command) if system == "posix" else (command,))
        for argv in (["--screen"], ["--option", "target_phases", "--screen", "--progress"], ["--option", "target_phases", "--screen", "--limit", "5"],
                     ["--option", "target_phases", "--screen", "--run-all"], ["--option", "target_phases", "--workers", "2"], ["--run-all"],
                     ["--option", "target_phases", "--progress", "--run-all"]):
            with self.subTest(argv), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ended:
                compare_solvers.main(argv)
            self.assertEqual(ended.exception.code, 2)

    def mark(self, conflicts_on, *flags):
        """Run the mark run of target_phases with made-up runs. conflicts_on(check) is the count with the option on; off is 100."""

        def run_row(run, clauses, limit, python, simplified):
            check = next(check for check, seeds in enumerate(mark_seeds(self.FAMILY)) if run.shuffle_seed in seeds)
            conflicts = conflicts_on(check) if run.options["target_phases"] else 100
            return {"run": run.identity, "status": STATUS_UNSAT, "elapsed": conflicts / 100, "stats": {"conflicts": conflicts}, "error": None, "wrong": None}

        with (
            mock.patch.object(compare_solvers, "_run_row", run_row),
            mock.patch.object(compare_solvers, "find_pypy", return_value={"path": sys.executable}),
            mock.patch.object(compare_solvers, "_option_fields", return_value={"target_phases"}),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            compare_solvers.main(["--option", "target_phases", *flags])
        rows = len((self.folder / "results" / "target_phases.jsonl").read_text().splitlines()) - 1
        return rows, (self.folder / "results" / "target_phases.md").read_text()

    def test_a_mark_run_without_a_gain_in_the_first_check_stops_there_with_fail(self):
        for _ in range(2):  # the same command again does nothing more
            rows, report = self.mark(lambda check: 100)
            self.assertEqual(rows, 12)
            self.assertIn("Verdict: FAIL: " + self.FAMILY + " does not show at least 20% fewer conflicts in check 1", report)
            self.assertIn("--option target_phases --run-all", report)
        self.assertIn("already decided after check 1", report)
        rows, report = self.mark(lambda check: 100, "--run-all")
        self.assertEqual(rows, 48)
        self.assertNotIn("--run-all", report)

    def test_the_command_for_the_rest_keeps_the_limit_of_the_run(self):
        _, report = self.mark(lambda check: 100, "--limit", "60")
        self.assertIn("--run-all --limit 60", report)

    def test_a_verdict_decided_early_gives_no_reason_from_a_check_that_is_not_done(self):
        family = self.FAMILY
        sets, rows = MarkTests().make_rows("bump_reasons", on=lambda *_: (200, 1.0))
        per_check = sum(len(seeds[0]) for seeds in map(mark_seeds, sets)) * 10 * 2
        with mock.patch.object(compare_solvers, "MAIN_SET", sets):
            report = mark_report("bump_reasons", rows[: per_check + 4], 120)
        verdict = next(line for line in report.splitlines() if line.startswith("Verdict"))
        self.assertIn("in check 1", verdict)
        self.assertNotIn("clearly worse", verdict)
        self.assertNotIn(family + " is", verdict)

    def test_a_mark_run_with_a_gain_goes_on(self):
        rows, report = self.mark(lambda check: 50)
        self.assertEqual(rows, 48)
        self.assertIn("Verdict: PASS", report)

    def test_a_gain_that_the_second_check_does_not_show_stops_before_pypy(self):
        rows, report = self.mark(lambda check: 50 if check == 0 else 100)
        self.assertEqual(rows, 24)
        self.assertIn("Verdict: FAIL", report)
        self.assertIn("--option target_phases --run-all", report)


class TablesTests(unittest.TestCase):
    """--tables: the Markdown tables of a result file (SOLT-13, #891)."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "full.jsonl"

    def row(self, formula, solver, elapsed, status=STATUS_SAT, interpreter="python", count=None, baseline=None, peak=None, simplify=None, options=None, wrong=None, **run):
        identity = {"formula": formula, "shuffle_seed": 1, "solver": solver, "options": options or {}, "interpreter": interpreter, **run}
        stats = {"baseline_memory_mb": baseline, "peak_memory_mb": peak}
        if count is not None:
            stats["flips" if solver in ("walksat", "probsat") else "conflicts"] = count
        return {"run": identity, "status": status, "elapsed": elapsed, "stats": stats, "error": None, "wrong": wrong,
                "simplify_seconds": simplify, "solved_by_simplifying": elapsed is None}

    def tables(self, rows, *argv, **header):
        lines = [{"limit_seconds": 20, **header}, *rows]
        self.path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="ascii")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            compare_solvers.main(["--tables", str(self.path), *argv])
        return output.getvalue()

    def section(self, text, title):
        """The lines of the table under the heading `title`, without its head."""
        after = text.split(f"## {title}\n", 1)[1].split("##", 1)[0]
        return [line for line in after.splitlines() if line.startswith("|")][2:]

    def rows(self):
        walksat = [self.row("uf200-01", "walksat", seconds, count=flips, options={"random_seed": number}, **({"pass": number} if number > 1 else {}))
                   for number, seconds, flips in ((1, 5.0, 500), (2, 1.0, 100), (3, 3.0, 300))]
        return [
            self.row("uf200-01", "cdcl", 1.0, count=10, baseline=30.0, peak=40.0),
            self.row("uf200-02", "cdcl", 3.0, count=30, baseline=30.0, peak=60.0),
            self.row("uf200-03", "cdcl", 20.0, STATUS_TIMEOUT, count=999),
            *walksat,
            self.row("uf200-01", "minisat22", 20.0, STATUS_TIMEOUT, "c++"),
            self.row("uf200-01", "dpll", 1.0),
            self.row("uf200-01", "cdcl", None, simplify=0.5, version="cadical"),
            self.row("uf200-02", "cdcl", 2.0, count=0, peak=70.0, simplify=1.5, version="cadical"),
            self.row("uf200-02", "minisat22", 0.004, interpreter="c++", count=7, simplify=1.5, version="cadical"),
            self.row("uuf150-01", "cdcl", 4.0, STATUS_UNSAT, count=5),
        ]

    def test_the_main_table_counts_each_cell_and_leaves_out_dpll(self):
        text = self.tables(self.rows())
        self.assertEqual(self.section(text, "Random 3-SAT, 200 variables"), [
            "| CDCL, the defaults, CPython | original | 2/3 | - | 2.000 | 14.667 | 20 |",
            "| WalkSAT, CPython | original | 1/1 | - | 3.000 | 3.000 | 300 |",
            "| MiniSat 2.2 (written in C or C++) | original | 0/1 | - |  | 40.000 |  |",
            "| CDCL, the defaults, CPython | simplified by CaDiCaL | 1/1 | 1 | 2.000 | 2.000 | 0 |",
            "| MiniSat 2.2 (written in C or C++) | simplified by CaDiCaL | 1/1 | 0 | 0.004 | 0.004 | 7 |",
        ])
        # Local search has no answer to give on a formula without a solution.
        self.assertIn("| WalkSAT, CPython | original | - | - | - | - | - |", self.section(text, "Random 3-SAT, 150 variables"))
        self.assertNotIn("DPLL", text)
        self.assertNotIn("Flat graph colouring", text)  # no row of it in the file

    def test_memory_and_the_time_to_simplify_have_their_own_tables(self):
        text = self.tables(self.rows())
        self.assertEqual(self.section(text, "Memory: Random 3-SAT, 200 variables"), [
            "| CDCL, the defaults, CPython | original | 2/3 | 50.0 | 20.0 |",
            "| WalkSAT, CPython | original | 0/1 |  |  |",
            "| MiniSat 2.2 (written in C or C++) | original | 0/1 |  |  |",
            "| CDCL, the defaults, CPython | simplified by CaDiCaL | 1/1 | 70.0 |  |",
            "| MiniSat 2.2 (written in C or C++) | simplified by CaDiCaL | 0/1 |  |  |",
        ])
        # Once for each formula, whatever the number of its runs.
        self.assertEqual(self.section(text, "Time to simplify"), ["| Random 3-SAT, 200 variables | 2 | 1.000 |"])
        self.assertIn("written in C or C++", text.split("## Time to simplify", 1)[1])

    def test_the_rows_of_cdcl_and_cadical_name_their_settings(self):
        text = self.tables([
            self.row("uf200-01", "cdcl", 1.0),
            self.row("uf200-01", "cdcl", 1.0, interpreter="pypy", options={"target_phases": False, "minimise_learned": False}),
            self.row("uf200-01", "cadical195", 1.0, interpreter="c++", options={"rephase": 0}),
            self.row("uf200-01", "cadical195", 1.0, interpreter="c++"),
        ])
        self.assertEqual([line.split(" | ")[0].removeprefix("| ") for line in self.section(text, "Random 3-SAT, 200 variables")], [
            "CDCL, minimise_learned off, target_phases off, PyPy",
            "CDCL, the defaults, CPython",
            "CaDiCaL 1.9.5, as shipped (written in C or C++)",
            "CaDiCaL 1.9.5, set up like CDCL (written in C or C++)",
        ])

    def test_dpll_has_a_table_apart_with_cdcl_and_its_defaults(self):
        text = self.tables([
            self.row("uf100-01", "cdcl", 1.0, count=10),
            self.row("uf100-01", "dpll", 4.0, count=80, baseline=30.0, peak=32.0),
            self.row("uf100-02", "dpll", 20.0, STATUS_TIMEOUT),
            self.row("uf100-01", "dpll", 2.0, count=40, simplify=0.25, version="cadical"),
            self.row("clique-1", "cdcl", 3.0, STATUS_UNSAT, count=7),
            self.row("clique-1", "cdcl", 9.0, STATUS_UNSAT, options={"target_phases": False}),
            self.row("clique-1", "dpll", 5.0, STATUS_UNSAT, count=9),
        ])
        main, apart = text.split("## DPLL on the small set\n")
        self.assertNotIn("DPLL", main)
        self.assertEqual(self.section(apart, "Small set: Random 3-SAT, 100 variables, SAT"), [
            "| DPLL, CPython | original | 1/2 | - | 4.000 | 22.000 | 80 |",
            "| CDCL, the defaults, CPython | original | 1/1 | - | 1.000 | 1.000 | 10 |",
            "| DPLL, CPython | simplified by CaDiCaL | 1/1 | 0 | 2.000 | 2.000 | 40 |",
        ])
        # Clique is in both sets: the main table keeps every CDCL row, the table of DPLL only the defaults.
        self.assertEqual(self.section(main, "Clique of 6, 40 nodes, degree 12"), [
            "| CDCL, target_phases off, CPython | original | 1/1 | - | 9.000 | 9.000 |  |",
            "| CDCL, the defaults, CPython | original | 1/1 | - | 3.000 | 3.000 | 7 |",
        ])
        self.assertEqual(self.section(apart, "Small set: Clique of 6, 40 nodes, degree 12"), [
            "| DPLL, CPython | original | 1/1 | - | 5.000 | 5.000 | 9 |",
            "| CDCL, the defaults, CPython | original | 1/1 | - | 3.000 | 3.000 | 7 |",
        ])
        self.assertEqual(self.section(apart, "Memory: Small set: Random 3-SAT, 100 variables, SAT")[0], "| DPLL, CPython | original | 1/2 | 32.0 | 2.0 |")
        self.assertEqual(self.section(apart, "Time to simplify the small set"), ["| Random 3-SAT, 100 variables, SAT | 1 | 0.250 |"])

    def test_the_table_of_dpll_takes_cdcl_only_where_dpll_ran_and_counts_each_error_once(self):
        # A run that stopped in its first pass: CDCL ran on Clique for the main table, DPLL only on the family before.
        text = self.tables([self.row("uf100-01", "dpll", 1.0), self.row("clique-1", "cdcl", 1.0)])
        self.assertIn("Small set: Random 3-SAT, 100 variables, SAT", text)
        self.assertNotIn("Small set: Clique", text)
        # The CDCL run of Clique stands in both tables, and is one ERROR.
        text = self.tables([self.row("clique-1", "cdcl", 0.0, STATUS_ERROR), self.row("clique-1", "dpll", 0.0, STATUS_ERROR)])
        self.assertIn("2 runs ended as ERROR.", text)

    def test_a_file_without_all_runs_of_the_full_run_says_that_it_is_not_final(self):
        entries = {name: (Entry(name, Encoded("n_queens", {"size": 4}), STATUS_SAT, "0" * 64),) for name in ("one", "two")}
        small = {"three": (Entry("three", Encoded("n_queens", {"size": 4}), STATUS_SAT, "0" * 64),)}
        with mock.patch.multiple(compare_solvers, MAIN_SET=entries, SMALL_SET=small, SHUFFLES={"one": 2}):
            runs = compare_solvers.full_runs(one_each=False)
            # As compare() leaves a whole file: no later pass after a timeout.
            rows = [
                self.row(run.entry.name, run.solver, 20.0 if run.solver == "minisat22" else 1.0, STATUS_TIMEOUT if run.solver == "minisat22" else STATUS_SAT,
                         **{name: value for name, value in run.identity.items() if name not in ("formula", "solver")})
                for run in runs
                if not (run.solver == "minisat22" and run.repeat > 1)
            ]
            self.assertNotIn("Not final", self.tables(rows))
            self.assertIn("Not final: 1 run of the full run is missing.", self.tables(rows[:-1]))
            # A file of --one-each has one shuffle of one formula of each family.
            one_each = [row for row in rows if row["run"]["shuffle_seed"] == 1]
            self.assertNotIn("Not final", self.tables(one_each))
            self.assertRegex(self.tables(one_each[:-2]), "Not final: 2 runs of the one-each run are missing.")

    def test_crashes_tiny_times_and_half_counts_are_not_hidden(self):
        text = self.tables(
            [
                self.row("uf200-01", "cdcl", 0.0, STATUS_ERROR),
                self.row("uf200-01", "minisat22", 0.0003, interpreter="c++", count=10),
                self.row("uf200-02", "minisat22", 0.0003, interpreter="c++", count=11),
            ],
            reference_solvers={"minisat22": "2.3"},
        )
        self.assertIn("1 run ended as ERROR. Such a run counts as unsolved.", text)
        # The version is the one that made the numbers, and a measured time is never zero.
        self.assertIn("| MiniSat 2.3 (written in C or C++) | original | 2/2 | - | <0.001 | <0.001 | 10.5 |", text)
        self.assertIn("compare solvers within one version", text)

    def test_a_file_that_cannot_give_tables_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "Wrong answer"):
            self.tables([self.row("uf200-01", "cdcl", 1.0, wrong="no model")])
        with self.assertRaisesRegex(SystemExit, "there is no table"):
            self.tables([self.row("uf200-01", "dpll", 1.0)])
        with self.assertRaisesRegex(SystemExit, "does not exist"):
            compare_solvers.main(["--tables", str(self.path.with_name("none.jsonl"))])
        with contextlib.redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit):
            self.tables(self.rows(), "--limit", "5")
        self.assertIn("--tables runs alone", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
