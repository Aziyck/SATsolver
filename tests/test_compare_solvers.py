"""scripts/compare_solvers.py: the comparison set, its download and the shuffle (SOLT-1, #879)."""

import contextlib
import io
import re
import tarfile
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from sat_core.models import STATUS_SAT, STATUS_UNSAT
from scripts import compare_solvers
from scripts.compare_solvers import FormulaError, cnf_sha256, download, load_formula, shuffled
from scripts.comparison_set import MAIN_SET, SMALL_SET, Encoded, Entry, Satlib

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


if __name__ == "__main__":
    unittest.main()
