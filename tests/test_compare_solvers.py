"""scripts/compare_solvers.py: the comparison set, its download and the shuffle (SOLT-1, #879), and the runner (SOLT-2, #880)."""

import contextlib
import io
import json
import os
import re
import tarfile
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from problems import build_problem
from sat_core.models import STATUS_ERROR, STATUS_SAT, STATUS_TIMEOUT, STATUS_UNSAT
from sat_core.solver_registry import SOLVER_PYTHON_ENV, run_solver
from sat_web.data_lock import holding
from scripts import compare_solvers
from scripts.compare_solvers import ComparisonError, FormulaError, Run, cnf_sha256, compare, download, load_formula, shuffled
from scripts.comparison_set import MAIN_SET, SMALL_SET, Encoded, Entry, Satlib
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
        entries = {entry.name: entry for family in (*MAIN_SET.values(), *SMALL_SET.values()) for entry in family}
        for families in (MAIN_SET, SMALL_SET):
            listed = [entry for family in families.values() for entry in family]
            self.assertEqual(len({entry.name for entry in listed}), len(listed))
        self.assertEqual(len({entry.cnf_sha256 for entry in entries.values()}), len(entries))
        for entry in entries.values():
            self.assertIn(entry.status, (STATUS_SAT, STATUS_UNSAT), entry.name)
            self.assertRegex(entry.cnf_sha256, re.compile(r"\A[0-9a-f]{64}\Z"), entry.name)

    def test_the_main_set_has_eight_families(self):
        self.assertEqual(len(MAIN_SET), 8)

    def test_our_encoders_still_build_the_listed_formulas_without_any_satlib_file(self):
        # One entry of each family, because a 25x25 Sudoku takes a second: load_formula checks the others when they are used.
        with tempfile.TemporaryDirectory() as folder:
            for family in (*MAIN_SET.values(), *SMALL_SET.values()):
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
        environment = mock.patch.dict(os.environ)  # the runner sets the interpreter of the solver child
        environment.start()
        self.addCleanup(environment.stop)
        self.calls = []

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
        self.assertEqual(header["reference_solvers"], {})
        for fact in ("git_commit", "os", "cpu_model", "ram_total_gb", "python_implementation", "python_version"):
            self.assertIn(fact, header)
        self.assertEqual([row["status"] for row in rows], [STATUS_SAT, STATUS_UNSAT, STATUS_SAT])
        self.assertEqual(rows[1]["run"], {"formula": "queens3", "shuffle_seed": 1, "solver": "cdcl", "options": {"branching": "dlis"}})
        self.assertGreater(rows[0]["elapsed"], 0)
        self.assertIn("conflicts", rows[0]["stats"])
        self.assertIn("peak_memory_mb", rows[0]["stats"])  # only a solver child reports it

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
        runs = [Run(missing, 1, "cdcl"), Run(QUEENS4, 1, "dpll")]
        with mock.patch.object(compare_solvers, "SATLIB_FOLDER", self.folder):
            with self.assertRaisesRegex(ComparisonError, "first.cnf"):
                self.compare(runs)
            self.assertEqual(self.calls, ["dpll"])
            output = self.output.getvalue()  # named at once, not only after a long night
            self.assertLess(output.index("first.cnf"), output.index("dpll"))
            (self.folder / "first.cnf").mkdir()  # there, but it cannot be read
            with self.assertRaisesRegex(ComparisonError, "first.cnf"):
                self.compare([runs[0], Run(QUEENS4, 2, "dpll")])
            self.assertEqual(self.calls, ["dpll"])
            (self.folder / "first.cnf").rmdir()
            (self.folder / "first.cnf").write_bytes(cnf(clauses))
            self.compare(runs)
        self.assertEqual(self.calls, ["cdcl"])

    def test_the_command_runs_cdcl_on_the_main_set_and_ends_with_the_error(self):
        with mock.patch.object(compare_solvers, "compare", side_effect=ComparisonError("queens4 is wrong")) as runner:
            with self.assertRaisesRegex(SystemExit, "queens4 is wrong"):
                compare_solvers.main(["--limit", "30"])
        runs, limit, path = runner.call_args.args
        self.assertEqual([run.entry for run in runs], [entry for family in MAIN_SET.values() for entry in family])
        self.assertEqual(limit, 30)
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


if __name__ == "__main__":
    unittest.main()
