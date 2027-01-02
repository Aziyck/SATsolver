"""The zip writer of the extended export (plan benchmark-export, EXP-3).

Each test runs a small real benchmark, so the rows hold real hashes, and then
exports its rows with a request that rebuilds the same cases.
"""

import copy
import csv
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from sat_core.benchmark import parse_cases, parse_request, run_benchmark
from sat_core.cnf_features import cnf_features
from sat_core.dimacs import canonical_dimacs, clauses_to_dimacs, load_dimacs
from sat_core.export import ExportSource, write_export_zip
from sat_core.runtime import RunToken
from problems import get_problem
from solvers.preprocess import simplify

REQUEST = {
    "problems": ["random_3sat"],
    "segments": [{"variables": "6, 8", "ratio": "3.0", "mode": "planted", "seed": "1..2"}],
    "solvers": [{"solver": "cdcl"}, {"solver": "dpll"}],
    "seed": 1,
}
PLAN = parse_request(REQUEST)
STORED_REQUEST = PLAN.normalized
ROWS = [row.to_dict() for row in run_benchmark(PLAN)]
CASES = len(PLAN.cases)  # 4 cases, 2 solvers: 8 rows


def features_of_cases() -> dict:
    table = {}
    for case in parse_cases(STORED_REQUEST):
        entry = cnf_features(get_problem(case.problem).build(case.params))
        table[(entry["cnf_sha256"], entry["version"])] = entry
    return table


FEATURES = features_of_cases()


def source(label="J1", job_id=1, rows=None, request=None, version=1) -> ExportSource:
    return ExportSource(
        label=label,
        id=job_id,
        request=copy.deepcopy(request or STORED_REQUEST),
        cnf_features_version=version,
        rows=copy.deepcopy(ROWS if rows is None else rows),
    )


class ZipCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "export.zip"

    def export(self, sources=None, files=("instances", "dictionary", "cnf"), **options):
        options.setdefault("commit", "abc1234")
        options.setdefault("fingerprint", "f" * 64)
        return write_export_zip(self.path, sources or [source()], FEATURES, files, **options)

    def names(self) -> list[str]:
        with zipfile.ZipFile(self.path) as archive:
            return archive.namelist()

    def read(self, name: str) -> bytes:
        with zipfile.ZipFile(self.path) as archive:
            return archive.read(name)

    def runs(self) -> list[dict]:
        return list(csv.DictReader(io.StringIO(self.read("runs.csv").decode("utf-8"))))

    def manifest(self) -> dict:
        return json.loads(self.read("manifest.json"))

    def cnf_names(self) -> set[str]:
        return {name for name in self.names() if name.startswith("cnf/")}


class CnfFileTests(ZipCase):
    def test_one_file_per_distinct_hash_and_sha256sum_of_each_file_is_its_name(self):
        self.export()
        hashes = {row["cnf_sha256"] for row in ROWS}
        self.assertEqual(len(hashes), CASES)  # the fixture has one formula per case
        self.assertEqual(self.cnf_names(), {f"cnf/{sha}.cnf" for sha in hashes})
        for name in self.cnf_names():
            self.assertEqual(hashlib.sha256(self.read(name)).hexdigest(), name[len("cnf/") : -len(".cnf")])

    def test_a_file_holds_the_canonical_dimacs_text_of_its_case(self):
        self.export()
        case = parse_cases(STORED_REQUEST)[0]
        clauses = get_problem(case.problem).build(case.params).clauses
        sha = ROWS[0]["cnf_sha256"]
        self.assertEqual(self.read(f"cnf/{sha}.cnf").decode("ascii"), canonical_dimacs(clauses))

    def test_a_formula_two_benchmarks_share_is_one_file_and_both_benchmarks_match(self):
        self.export([source("J1", 1), source("J2", 2)])
        self.assertEqual(len(self.cnf_names()), CASES)
        self.assertEqual(len(self.names()), len(set(self.names())))  # no name twice
        self.assertEqual({row["cnf_match"] for row in self.runs()}, {"True"})
        self.assertEqual(len(self.runs()), 2 * len(ROWS))

    def test_the_files_are_not_written_unless_chosen_and_nothing_is_rebuilt_then(self):
        built = []
        self.export(files=("instances", "dictionary"), build_case=lambda case: built.append(case) or [])
        self.assertEqual(self.cnf_names(), set())
        self.assertEqual(built, [])
        self.assertEqual({row["cnf_match"] for row in self.runs()}, {""})
        self.assertEqual(self.manifest()["mismatched_cases"], [])

    def test_simplified_rows_export_the_three_columns_and_keep_only_original_formulas(self):
        # PRE-7 (#906): runs.csv and dictionary.json have the three simplify columns,
        # instances.csv and cnf/ hold only the original formulas, and README.md explains how to rebuild.
        plan = parse_request(
            {
                "problems": ["sudoku"],
                "segments": [{"source": "generated", "size": 4, "givens": 40, "seed": 1}],
                "simplify": ["off", "basic", "all"],
                "solvers": [{"solver": "cdcl"}],
                "seed": 1,
            }
        )
        rows = [row.to_dict() for row in run_benchmark(plan)]
        case = plan.cases[0]
        original_clauses = get_problem(case.problem).build(case.params).clauses
        entry = cnf_features(get_problem(case.problem).build(case.params))
        features = {(entry["cnf_sha256"], entry["version"]): entry}
        original_sha = entry["cnf_sha256"]

        write_export_zip(
            self.path,
            [ExportSource(label="J1", id=1, request=plan.normalized, cnf_features_version=entry["version"], rows=rows)],
            features,
            ("instances", "dictionary", "cnf"),
            commit="abc1234",
            fingerprint="f" * 64,
        )

        # cnf/ holds only the one original formula, never a simplified one.
        self.assertEqual(self.cnf_names(), {f"cnf/{original_sha}.cnf"})
        self.assertEqual(self.read(f"cnf/{original_sha}.cnf").decode("ascii"), canonical_dimacs(original_clauses))
        self.assertEqual(self.manifest()["mismatched_cases"], [])

        # instances.csv has one row, for the original formula.
        instances = list(csv.DictReader(io.StringIO(self.read("instances.csv").decode("utf-8"))))
        self.assertEqual(len(instances), 1)
        self.assertEqual(instances[0]["cnf_sha256"], original_sha)
        self.assertEqual(int(instances[0]["cnf_clauses"]), len(original_clauses))

        # runs.csv has the three simplify columns: empty for off, populated for basic and all.
        runs = self.runs()
        self.assertEqual(len(runs), 3)
        self.assertEqual({row["cnf_match"] for row in runs}, {"True"})
        off, basic, all_steps = runs
        for col in ("simplified_variables", "simplified_clauses", "simplify_seconds"):
            self.assertEqual(off[col], "")
            self.assertNotEqual(basic[col], "")
            self.assertNotEqual(all_steps[col], "")
        self.assertLess(int(basic["simplified_clauses"]), len(original_clauses))
        self.assertLess(int(all_steps["simplified_clauses"]), len(original_clauses))

        # dictionary.json describes the three columns, and README.md documents original-only formulas and rebuilding.
        data = json.loads(self.read("dictionary.json"))
        run_cols = {col["name"] for col in data["columns"]["runs.csv"]}
        self.assertLessEqual({"simplified_variables", "simplified_clauses", "simplify_seconds"}, run_cols)
        readme = self.read("README.md").decode("utf-8")
        self.assertIn("original formulas only", readme)
        self.assertIn("solvers.preprocess", readme)

        # Following the README's Python steps rebuilds the simplified formula that ran.
        extracted = self.path.parent / f"{original_sha}.cnf"
        extracted.write_bytes(self.read(f"cnf/{original_sha}.cnf"))
        rebuilt = simplify(load_dimacs(extracted), probing=False, elimination=False)
        self.assertEqual(rebuilt.variables_left, int(basic["simplified_variables"]))
        self.assertEqual(len(rebuilt.clauses), int(basic["simplified_clauses"]))
        self.assertTrue(clauses_to_dimacs(rebuilt.clauses).startswith("p cnf "))


class MismatchTests(ZipCase):
    def test_a_suite_whose_cases_moved_keeps_its_files(self):
        # Before ISC-9 (#837) Independent Set had no symmetry_breaking, so its row with "on" did not exist.
        plan = parse_request(
            {
                "problems": ["independent_set", "graph_coloring"],
                "segments": [{"graph_mode": "gnm", "nodes": 6, "edge_count": 5, "seed": 1, "symmetry_breaking": "on, off"}],
                "solvers": [{"solver": "cdcl"}],
                "seed": 1,
            }
        )
        rows = [row.to_dict() for row in run_benchmark(plan)][1:]
        for index, row in enumerate(rows):
            row["index"] = row["case_index"] = index
        del rows[0]["params"]["symmetry_breaking"]
        only_on = {**plan.normalized, "segments": [{**plan.normalized["segments"][0], "symmetry_breaking": "on"}]}
        for request, stored in ((plan.normalized, rows), (only_on, rows[:2])):
            with self.subTest(segments=request["segments"]):
                self.export([source(rows=stored, request=request)], files=("cnf",))
                self.assertEqual(self.manifest()["mismatched_cases"], [])
                self.assertEqual(self.cnf_names(), {f"cnf/{row['cnf_sha256']}.cnf" for row in stored})

    def test_a_changed_stored_hash_writes_no_file_marks_its_runs_false_and_is_listed(self):
        rows = copy.deepcopy(ROWS)
        original = rows[0]["cnf_sha256"]
        for row in rows:
            if row["case_index"] == 0:
                row["cnf_sha256"] = "0" * 64
        self.export([source(rows=rows)])

        self.assertNotIn(f"cnf/{'0' * 64}.cnf", self.names())
        self.assertNotIn(f"cnf/{original}.cnf", self.names())
        self.assertEqual(len(self.cnf_names()), CASES - 1)
        by_case = {}
        for run in self.runs():
            by_case.setdefault(run["case"], set()).add(run["cnf_match"])
        self.assertEqual(by_case, {"1": {"False"}, "2": {"True"}, "3": {"True"}, "4": {"True"}})
        [listed] = self.manifest()["mismatched_cases"]
        self.assertEqual((listed["benchmark"], listed["benchmark_id"], listed["case"]), ("J1", 1, 1))
        self.assertEqual(listed["stored_sha256"], ["0" * 64])
        self.assertEqual(listed["rebuilt_sha256"], original)
        self.assertIsNone(listed["error"])

    def test_one_changed_row_of_a_case_is_enough_for_a_mismatch(self):
        rows = copy.deepcopy(ROWS)
        rows[0]["cnf_sha256"] = "1" * 64  # the other solver's row of case 0 keeps the true hash
        self.export([source(rows=rows)])
        self.assertEqual(len(self.manifest()["mismatched_cases"]), 1)
        self.assertEqual(len(self.cnf_names()), CASES - 1)

    def test_a_request_that_builds_other_formulas_mismatches_every_case(self):
        request = copy.deepcopy(STORED_REQUEST)
        request["segments"][0]["seed"] = "5..6"
        self.export([source(request=request)])
        self.assertEqual(len(self.manifest()["mismatched_cases"]), CASES)
        self.assertEqual(self.cnf_names(), set())

    def test_a_case_that_fails_to_encode_is_a_mismatch_with_the_error_and_the_export_goes_on(self):
        real = lambda case: get_problem(case.problem).build(case.params).clauses  # noqa: E731

        def build(case):
            if case.index == 1:
                raise ValueError("generator changed")
            return real(case)

        self.export(build_case=build)
        [listed] = self.manifest()["mismatched_cases"]
        self.assertEqual(listed["case"], 2)
        self.assertIn("generator changed", listed["error"])
        self.assertIsNone(listed["rebuilt_sha256"])
        self.assertEqual(len(self.cnf_names()), CASES - 1)
        self.assertEqual({r["cnf_match"] for r in self.runs() if r["case"] == "2"}, {"False"})
        self.assertIn("manifest.json", self.names())

    def test_a_row_made_under_the_old_repeat_rule_is_a_mismatch_and_its_case_is_not_built(self):
        # RPT-5 (#602). Case 0: repeat 2 without the key. Case 1: repeat 1 without it. Case 2: repeat 2 with null.
        rows = copy.deepcopy(ROWS)
        for row in rows:
            if row["case_index"] in (0, 2):
                row["repeat"] = 2
            if row["case_index"] in (0, 1):
                del row["solver_seed"]
            if row["case_index"] == 2:
                row["solver_seed"] = None
        built = []

        def build(case):
            built.append(case.index)
            return get_problem(case.problem).build(case.params).clauses

        self.export([source(rows=rows)], build_case=build)
        self.assertEqual(built, [1, 2, 3])
        [listed] = self.manifest()["mismatched_cases"]
        self.assertEqual((listed["case"], listed["rebuilt_sha256"]), (1, None))
        self.assertEqual(listed["stored_sha256"], [ROWS[0]["cnf_sha256"]])
        self.assertIn("made under the old repeat rule", listed["error"])
        self.assertEqual({run["case"] for run in self.runs() if run["cnf_match"] == "False"}, {"1"})
        self.assertEqual(len(self.cnf_names()), CASES - 1)

    def test_a_request_that_cannot_be_read_any_more_mismatches_all_its_cases_and_not_the_others(self):
        broken = copy.deepcopy(STORED_REQUEST)
        broken["segments"][0]["no_such_field"] = 1
        self.export([source("J1", 1, request=broken), source("J2", 2)])
        listed = self.manifest()["mismatched_cases"]
        self.assertEqual({entry["benchmark"] for entry in listed}, {"J1"})
        self.assertEqual(len(listed), CASES)
        self.assertIn("no_such_field", listed[0]["error"])
        self.assertEqual(len(self.cnf_names()), CASES)  # the formulas of J2

    def test_a_row_whose_case_the_request_does_not_have_says_which_case(self):
        rows = copy.deepcopy(ROWS)
        for row in rows:
            if row["case_index"] == CASES - 1:
                row["case_index"] = CASES
        self.export([source(rows=rows)], files=("cnf",))
        [entry] = self.manifest()["mismatched_cases"]
        self.assertEqual((entry["case"], entry["error"]), (CASES + 1, f"the request has no case {CASES + 1}"))
        self.assertEqual(len(self.cnf_names()), CASES - 1)


class SourceIdentityTests(ZipCase):
    def test_two_sources_with_one_label_keep_their_own_match_marks(self):
        rows = copy.deepcopy(ROWS)
        for row in rows:
            if row["case_index"] == 0:
                row["cnf_sha256"] = "0" * 64
        self.export([source("J1", 1), source("J1", 2, rows=rows)])
        marks = [run["cnf_match"] for run in self.runs() if run["case"] == "1"]
        self.assertEqual(marks, ["True", "True", "False", "False"])

    def test_each_case_is_checked_once_when_it_is_built_not_again_when_the_cases_are_listed(self):
        # A checked listing would parse every pasted formula before the first case is built (#260).
        from unittest import mock

        from problems.random_3sat import Random3SAT

        with mock.patch.object(Random3SAT, "validate", autospec=True, side_effect=Random3SAT.validate) as check:
            self.export()
        self.assertEqual(check.call_count, CASES)
        self.assertEqual(self.manifest()["mismatched_cases"], [])


class ManifestTests(ZipCase):
    def test_it_holds_the_fields_of_the_plan(self):
        self.export([source("J1", 1), source("J2", 2, version=2)], fingerprint="a" * 64, commit="deadbee")
        manifest = self.manifest()
        self.assertEqual(manifest["format_version"], 4)
        self.assertEqual(manifest["wizsat_commit"], "deadbee")
        self.assertEqual(manifest["fingerprint"], "a" * 64)
        self.assertRegex(manifest["exported_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d")
        self.assertEqual(
            manifest["files"],
            ["runs.csv", "manifest.json", "instances.csv", "dictionary.json", "README.md", "cnf/<cnf_sha256>.cnf"],
        )
        first, second = manifest["benchmarks"]
        self.assertEqual((first["label"], first["id"], first["cnf_features_version"]), ("J1", 1, 1))
        self.assertEqual(second["cnf_features_version"], 2)
        self.assertEqual(first["request"], STORED_REQUEST)  # enough to run it again

    def test_it_has_one_entry_per_run_that_maps_its_row_to_its_hash(self):
        self.export([source("J1", 1), source("J2", 2)])
        runs = self.manifest()["runs"]
        self.assertEqual(len(runs), 2 * len(ROWS))
        self.assertEqual(
            runs[: len(ROWS)],
            [{"benchmark": "J1", "benchmark_id": 1, "row": row["index"], "cnf_sha256": row["cnf_sha256"]} for row in ROWS],
        )
        self.assertEqual(runs[len(ROWS)]["benchmark"], "J2")

    def test_the_files_list_names_only_what_is_in_the_zip(self):
        self.export(files=())
        self.assertEqual(self.manifest()["files"], ["runs.csv", "manifest.json"])
        self.assertEqual(sorted(self.names()), ["manifest.json", "runs.csv"])

    def test_the_request_is_stored_whole_even_when_its_cases_do_not_rebuild(self):
        broken = copy.deepcopy(STORED_REQUEST)
        broken["segments"][0]["no_such_field"] = 1
        self.export([source(request=broken)])
        self.assertEqual(self.manifest()["benchmarks"][0]["request"], broken)


class FilesTests(ZipCase):
    def test_every_file_of_the_plan_is_in_the_zip_when_chosen(self):
        self.export()
        self.assertEqual(
            {name for name in self.names() if not name.startswith("cnf/")},
            {"runs.csv", "manifest.json", "instances.csv", "dictionary.json", "README.md"},
        )

    def test_runs_csv_and_manifest_are_always_in_and_the_others_follow_the_choices(self):
        self.export(files=("dictionary",))
        self.assertEqual(sorted(self.names()), ["README.md", "dictionary.json", "manifest.json", "runs.csv"])

    def test_instances_csv_has_one_row_per_distinct_formula(self):
        self.export([source("J1", 1), source("J2", 2)])
        table = list(csv.DictReader(io.StringIO(self.read("instances.csv").decode("utf-8"))))
        self.assertEqual(len(table), CASES)
        self.assertEqual({row["cnf_sha256"] for row in table}, {row["cnf_sha256"] for row in ROWS})

    def test_a_row_of_the_source_keeps_its_label_and_machine(self):
        machine = {"python_implementation": "CPython", "python_version": "3.11.1", "os": "TestOS"}
        item = source()
        item.environment = machine
        self.export([item])
        run = self.runs()[0]
        self.assertEqual((run["benchmark"], run["python"], run["os"]), ("J1", "CPython 3.11.1", "TestOS"))


class StreamingTests(ZipCase):
    def test_progress_counts_cases_when_cnf_files_are_chosen(self):
        seen = []
        self.export(progress=lambda done, total: seen.append((done, total)))
        self.assertEqual(seen, [(n, CASES) for n in range(1, CASES + 1)])

    def test_a_stop_deletes_the_partial_zip_and_returns_none(self):
        token = RunToken()
        result = self.export(token=token, progress=lambda done, total: token.cancel() if done == 2 else None)
        self.assertIsNone(result)
        self.assertFalse(self.path.exists())

    def test_a_stop_before_the_start_writes_nothing(self):
        token = RunToken()
        token.cancel()
        self.assertIsNone(self.export(token=token))
        self.assertFalse(self.path.exists())

    def test_a_failed_write_deletes_the_partial_zip_and_raises(self):
        def full_disk(done, total):
            raise OSError("No space left on device")

        with self.assertRaises(OSError):
            self.export(progress=full_disk)
        self.assertFalse(self.path.exists())

    def test_one_case_is_built_at_a_time_and_dropped_before_the_next(self):
        live = []

        class Formula(list):
            pass

        real = lambda case: get_problem(case.problem).build(case.params).clauses  # noqa: E731

        def build(case):
            import gc

            gc.collect()
            live.append(sum(1 for obj in gc.get_objects() if type(obj) is Formula))
            return Formula(real(case))

        self.export(build_case=build)
        self.assertEqual(live, [0] * CASES)

    def test_the_zip_is_a_valid_archive_and_replaces_an_older_file_at_the_path(self):
        self.path.write_bytes(b"old")
        self.export()
        with zipfile.ZipFile(self.path) as archive:
            self.assertIsNone(archive.testzip())


if __name__ == "__main__":
    unittest.main()
