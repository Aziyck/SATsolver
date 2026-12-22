"""runs.csv and instances.csv of the extended export (plan benchmark-export, EXP-1).

Pure code: rows and features table entries in, CSV text out. The entries are
real ones, computed by cnf_features, so a renamed feature key fails here.
"""

import csv
import io
import unittest

from sat_core.cnf_features import CNF_FEATURE_SPECS, cnf_features
from sat_core.export import (
    BASE_COLUMNS,
    NO_STORED_FEATURES,
    csv_columns,
    dictionary,
    rows_to_csv,
    write_instances_csv,
    write_runs_csv,
)
from sat_core.models import ProblemInstance

FEATURE_KEYS = [spec.key for spec in CNF_FEATURE_SPECS]


def entry_of(clauses: list[list[int]]) -> dict:
    return cnf_features(ProblemInstance(name="t", problem_type="random_3sat", clauses=clauses))


SMALL = entry_of([[1, 2], [-1, 3], [-2, -3]])
OTHER = entry_of([[1], [-1, 2], [2, 3, 4]])
FEATURES = {
    (SMALL["cnf_sha256"], 1): SMALL,
    (OTHER["cnf_sha256"], 1): OTHER,
}


def run_row(entry, benchmark="J1", solver="cdcl", case=0, params=None, version=1, **extra) -> dict:
    """A stored row as the export reads it: it holds the hash, never the features."""

    return {
        "benchmark_label": benchmark,
        "case_index": case,
        "problem": "random_3sat",
        "case_label": f"case {case + 1}",
        "params": {"variables": 3, "seed": 7} if params is None else params,
        "repeat": 1,
        "solver": solver,
        "solver_label": solver.upper(),
        "status": "SAT",
        "elapsed": 0.5,
        "variables": 3,
        "clauses": 3,
        "cnf_sha256": entry["cnf_sha256"] if isinstance(entry, dict) else entry,
        "cnf_features_version": version,
        **extra,
    }


def runs_text(rows, features=FEATURES) -> str:
    out = io.StringIO()
    write_runs_csv(out, rows, features)
    return out.getvalue()


def instances_text(rows, features=FEATURES) -> str:
    out = io.StringIO()
    write_instances_csv(out, rows, features)
    return out.getvalue()


def table_of(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


class RunsCsvTests(unittest.TestCase):
    def test_todays_columns_come_first_in_todays_order_then_the_feature_columns(self):
        rows = [run_row(SMALL)]
        header = next(csv.reader(io.StringIO(runs_text(rows))))
        _, today = csv_columns(rows)

        self.assertEqual(header[: len(today)], today)
        added = [key for key in FEATURE_KEYS if key not in BASE_COLUMNS]
        self.assertEqual(header[len(today) :], added + ["cnf_features_version", "cnf_features_error", "cnf_match"])

    def test_runs_csv_has_the_solver_seed_after_the_repeat_and_empty_when_the_row_has_none(self):
        rows = [run_row(SMALL, solver_seed=0), run_row(SMALL, solver="dpll", solver_seed=None), run_row(SMALL)]
        text = runs_text(rows)
        header = next(csv.reader(io.StringIO(text)))

        self.assertEqual(header[header.index("repeat") + 1], "solver_seed")
        self.assertEqual([row["solver_seed"] for row in table_of(text)], ["0", "", ""])

    def test_no_column_name_repeats_and_a_feature_key_that_is_a_column_stays_in_its_place(self):
        # A parameter named like a feature key must not make a second column of that name.
        rows = [run_row(SMALL, params={"cnf_literals": 9, "cnf_match": 1, "seed": 7})]
        header = next(csv.reader(io.StringIO(runs_text(rows))))

        self.assertEqual(len(header), len(set(header)))
        self.assertEqual(header.count("cnf_variables"), 1)
        self.assertEqual(header.count("cnf_clauses"), 1)
        self.assertIn("param_cnf_literals", header)
        self.assertIn("param_cnf_match", header)
        # Those two are still in the position rows_to_csv gives them.
        self.assertEqual(header.index("cnf_variables"), BASE_COLUMNS.index("cnf_variables") + 3)  # three parameter columns

    def test_two_runs_of_one_formula_in_two_benchmarks_get_the_same_feature_cells_from_one_entry(self):
        rows = [run_row(SMALL, benchmark="J1"), run_row(SMALL, benchmark="J2", solver="dpll")]
        first, second = table_of(runs_text(rows))
        added = [key for key in FEATURE_KEYS if key not in BASE_COLUMNS]

        self.assertEqual([first[key] for key in added], [second[key] for key in added])
        self.assertEqual(first["cnf_literals"], str(SMALL["cnf_literals"]))
        self.assertEqual(first["cnf_clause_length_mean"], str(SMALL["cnf_clause_length_mean"]))
        self.assertEqual(first["cnf_sha256"], SMALL["cnf_sha256"])
        self.assertEqual((first["benchmark"], second["benchmark"]), ("J1", "J2"))
        self.assertEqual((first["cnf_features_version"], first["cnf_features_error"]), ("1", ""))

    def test_a_row_of_another_formula_gets_that_formulas_cells(self):
        small, other = table_of(runs_text([run_row(SMALL), run_row(OTHER)]))

        self.assertEqual(small["cnf_literals"], str(SMALL["cnf_literals"]))
        self.assertEqual(other["cnf_literals"], str(OTHER["cnf_literals"]))
        self.assertNotEqual(small["cnf_sha256"], other["cnf_sha256"])

    def test_the_size_columns_stay_the_rows_own_numbers(self):
        # The existing cnf_variables and cnf_clauses cells come from the row, as in the plain CSV.
        row = run_row(SMALL, variables=99, clauses=98)
        cells = table_of(runs_text([row]))[0]

        self.assertEqual((cells["cnf_variables"], cells["cnf_clauses"]), ("99", "98"))

    def test_the_columns_of_the_plain_csv_have_the_same_cells(self):
        rows = [run_row(SMALL), run_row(OTHER, solver="dpll", case=1)]
        plain = table_of(rows_to_csv(rows))
        extended = table_of(runs_text(rows))

        for before, after in zip(plain, extended):
            self.assertEqual({key: after[key] for key in before}, before)

    def test_an_entry_with_an_error_leaves_the_feature_cells_empty_and_the_export_goes_on(self):
        failed = {**SMALL, **dict.fromkeys(FEATURE_KEYS), "error": "MemoryError: out of memory"}
        features = {(SMALL["cnf_sha256"], 1): failed, (OTHER["cnf_sha256"], 1): OTHER}
        bad, good = table_of(runs_text([run_row(SMALL), run_row(OTHER)], features))
        added = [key for key in FEATURE_KEYS if key not in BASE_COLUMNS and key != "cnf_sha256"]

        self.assertEqual(bad["cnf_features_error"], "MemoryError: out of memory")
        self.assertEqual({bad[key] for key in added}, {""})
        self.assertEqual(good["cnf_features_error"], "")
        self.assertEqual(good["cnf_literals"], str(OTHER["cnf_literals"]))

    def test_a_hash_without_an_entry_says_no_stored_features(self):
        cells = table_of(runs_text([run_row(SMALL)], features={}))[0]

        self.assertEqual(cells["cnf_features_error"], NO_STORED_FEATURES)
        self.assertEqual(NO_STORED_FEATURES, "no stored features")
        self.assertEqual(cells["cnf_literals"], "")
        # The hash is on the row itself, so it stays: it names the formula's CNF file.
        self.assertEqual(cells["cnf_sha256"], SMALL["cnf_sha256"])

    def test_a_row_without_a_hash_also_says_no_stored_features(self):
        # A case whose encoding failed has no formula and no hash.
        row = run_row(SMALL, cnf_sha256=None, status="ERROR")
        cells = table_of(runs_text([row]))[0]

        self.assertEqual((cells["cnf_sha256"], cells["cnf_features_error"]), ("", NO_STORED_FEATURES))

    def test_the_entry_is_looked_up_at_the_benchmarks_features_version(self):
        # The same hash at version 2 has no entry here, so that benchmark's row has none.
        old, new = table_of(runs_text([run_row(SMALL, version=1), run_row(SMALL, version=2)]))

        self.assertEqual((old["cnf_features_version"], old["cnf_features_error"]), ("1", ""))
        self.assertEqual((new["cnf_features_version"], new["cnf_features_error"]), ("2", NO_STORED_FEATURES))

    def test_cnf_match_is_true_false_or_empty_as_the_row_says(self):
        rows = [run_row(SMALL, cnf_match=True), run_row(SMALL, cnf_match=False), run_row(SMALL)]

        self.assertEqual([row["cnf_match"] for row in table_of(runs_text(rows))], ["True", "False", ""])

    def test_a_benchmark_label_and_version_apply_to_rows_without_their_own(self):
        row = {key: value for key, value in run_row(SMALL).items() if key not in ("benchmark_label", "cnf_features_version")}
        out = io.StringIO()
        write_runs_csv(out, [row], FEATURES, benchmark_label="J9", cnf_features_version=1)
        cells = table_of(out.getvalue())[0]

        self.assertEqual((cells["benchmark"], cells["cnf_features_version"], cells["cnf_features_error"]), ("J9", "1", ""))

    def test_a_version_key_of_none_takes_the_benchmarks_version(self):
        row = run_row(SMALL, version=None)
        out = io.StringIO()
        write_runs_csv(out, [row], FEATURES, cnf_features_version=1)
        cells = table_of(out.getvalue())[0]

        self.assertEqual((cells["cnf_features_version"], cells["cnf_features_error"]), ("1", ""))

    def test_rows_given_as_a_generator_are_all_written(self):
        out = io.StringIO()
        write_runs_csv(out, (row for row in [run_row(SMALL), run_row(OTHER)]), FEATURES)

        self.assertEqual(len(table_of(out.getvalue())), 2)


class PrefixedParameterTests(unittest.TestCase):
    # A parameter `status` is written as `param_status`; a parameter that is called `param_status`
    # must not take that header too (issue 345).
    ROWS = [run_row(SMALL, params={"status": 1, "param_status": 2})]

    def test_no_header_repeats_in_any_writer(self):
        headers = {
            "rows_to_csv": next(csv.reader(io.StringIO(rows_to_csv(self.ROWS)))),
            "runs.csv": next(csv.reader(io.StringIO(runs_text(self.ROWS)))),
            "instances.csv": next(csv.reader(io.StringIO(instances_text(self.ROWS)))),
        }
        for name, header in headers.items():
            with self.subTest(name):
                self.assertEqual(len(header), len(set(header)))

    def test_every_parameter_keeps_its_own_value(self):
        for write in (rows_to_csv, runs_text):
            with self.subTest(write.__name__):
                row = table_of(write(self.ROWS))[0]
                self.assertEqual((row["param_status"], row["param_param_status"]), ("1", "2"))

    def test_a_name_with_several_prefixes_does_not_take_a_prefixed_header(self):
        rows = [run_row(SMALL, params={"status": 1, "param_status": 2, "param_param_status": 3})]
        header = next(csv.reader(io.StringIO(rows_to_csv(rows))))

        self.assertEqual(len(header), len(set(header)))
        self.assertEqual(
            [table_of(rows_to_csv(rows))[0][name] for name in ("param_status", "param_param_status", "param_param_param_status")],
            ["1", "2", "3"],
        )

    def test_the_headers_do_not_depend_on_the_order_of_the_parameters(self):
        flipped = [run_row(SMALL, params={"param_status": 2, "status": 1})]

        self.assertEqual(sorted(csv_columns(self.ROWS)[1]), sorted(csv_columns(flipped)[1]))
        row = table_of(rows_to_csv(flipped))[0]
        self.assertEqual((row["param_status"], row["param_param_status"]), ("1", "2"))

    def test_the_dictionary_describes_each_header_once(self):
        for file, entries in dictionary(rows=self.ROWS)["columns"].items():
            names = [entry["name"] for entry in entries]
            with self.subTest(file):
                self.assertEqual(len(names), len(set(names)))
                self.assertIn("param_param_status", names)


class InstancesCsvTests(unittest.TestCase):
    def test_one_row_per_distinct_hash_and_version_and_as_many_as_runs_csv_has_pairs(self):
        rows = [
            run_row(SMALL, benchmark="J1", solver="cdcl"),
            run_row(SMALL, benchmark="J1", solver="dpll"),
            run_row(SMALL, benchmark="J2", solver="cdcl"),
            run_row(OTHER, benchmark="J2", case=1),
        ]
        runs = table_of(runs_text(rows))
        instances = table_of(instances_text(rows))
        pairs = {(row["cnf_sha256"], row["cnf_features_version"]) for row in runs}

        self.assertEqual(len(runs), 4)
        self.assertEqual(len(instances), len(pairs))
        self.assertEqual(len(instances), 2)
        self.assertEqual({(row["cnf_sha256"], row["cnf_features_version"]) for row in instances}, pairs)

    def test_a_formula_at_two_features_versions_is_two_rows(self):
        newer = {**SMALL, "version": 2}
        features = {**FEATURES, (SMALL["cnf_sha256"], 2): newer}
        rows = [run_row(SMALL, version=1), run_row(SMALL, version=2)]

        self.assertEqual([row["cnf_features_version"] for row in table_of(instances_text(rows, features))], ["1", "2"])

    def test_the_columns_are_the_hash_the_version_the_problem_the_parameters_and_every_feature(self):
        rows = [run_row(SMALL, params={"variables": 3, "seed": 7})]
        header = next(csv.reader(io.StringIO(instances_text(rows))))

        self.assertEqual(header[:5], ["cnf_sha256", "cnf_features_version", "problem", "variables", "seed"])
        self.assertEqual(len(header), len(set(header)))
        self.assertEqual(set(FEATURE_KEYS) - set(header), set())
        # No solver result, and no per-run column, in a file about formulas.
        for name in ("solver", "status", "elapsed", "repeat", "solver_seed", "case", "benchmark", "cnf_match"):
            self.assertNotIn(name, header)

    def test_the_cells_are_the_entrys_and_the_first_runs_problem_and_parameters(self):
        rows = [
            run_row(SMALL, benchmark="J1", params={"variables": 3, "seed": 7}),
            run_row(SMALL, benchmark="J2", params={"variables": 3, "seed": 8}),
        ]
        (cells,) = table_of(instances_text(rows))

        self.assertEqual((cells["problem"], cells["variables"], cells["seed"]), ("random_3sat", "3", "7"))
        self.assertEqual(cells["cnf_literals"], str(SMALL["cnf_literals"]))
        self.assertEqual(cells["cnf_variables"], str(SMALL["cnf_variables"]))
        self.assertEqual(cells["cnf_features_error"], "")

    def test_the_cells_match_those_of_runs_csv_for_the_same_formula(self):
        rows = [run_row(OTHER)]
        (run,), (instance,) = table_of(runs_text(rows)), table_of(instances_text(rows))

        for key in FEATURE_KEYS:
            if key in ("cnf_variables", "cnf_clauses"):
                continue  # runs.csv keeps the row's own number there
            self.assertEqual(instance[key], run[key], key)

    def test_a_formula_without_usable_features_keeps_its_row_with_an_error_and_empty_cells(self):
        failed = {**SMALL, **dict.fromkeys(FEATURE_KEYS), "error": "Stopped before the features were computed"}
        features = {(SMALL["cnf_sha256"], 1): failed}
        rows = [run_row(SMALL), run_row(OTHER, case=1)]
        bad, missing = table_of(instances_text(rows, features))

        self.assertEqual(bad["cnf_features_error"], "Stopped before the features were computed")
        self.assertEqual(bad["cnf_literals"], "")
        self.assertEqual(missing["cnf_features_error"], NO_STORED_FEATURES)
        self.assertEqual(missing["cnf_sha256"], OTHER["cnf_sha256"])

    def test_a_case_whose_encoding_failed_is_one_row_that_says_so(self):
        # The owner wants a failed case visible in instances.csv: one row per case, not per run.
        failed = {"cnf_sha256": None, "status": "ERROR", "error": "Encoding failed: ValueError: bad size"}
        rows = [
            run_row(SMALL),
            run_row(SMALL, case=1, solver="cdcl", params={"variables": 0, "seed": 1}, **failed),
            run_row(SMALL, case=1, solver="dpll", params={"variables": 0, "seed": 1}, **failed),
        ]
        good, bad = table_of(instances_text(rows))

        self.assertEqual(good["cnf_sha256"], SMALL["cnf_sha256"])
        self.assertEqual((bad["cnf_sha256"], bad["cnf_features_version"]), ("", "1"))
        self.assertEqual((bad["problem"], bad["variables"], bad["seed"]), ("random_3sat", "0", "1"))
        self.assertEqual(bad["cnf_features_error"], "Encoding failed: ValueError: bad size")
        self.assertEqual({bad[key] for key in FEATURE_KEYS if key != "cnf_features_version"}, {""})

    def test_failed_cases_of_two_benchmarks_are_two_rows(self):
        failed = {"cnf_sha256": None, "status": "ERROR", "error": "Encoding failed: x"}
        rows = [run_row(SMALL, benchmark="J1", **failed), run_row(SMALL, benchmark="J2", **failed)]

        self.assertEqual(len(table_of(instances_text(rows))), 2)

    def test_a_row_without_a_hash_and_without_an_encoding_error_says_no_stored_features(self):
        # The features failed, so no hash was computed; the case's runs went on.
        rows = [run_row(SMALL, cnf_sha256=None)]

        self.assertEqual(table_of(instances_text(rows))[0]["cnf_features_error"], NO_STORED_FEATURES)

    def test_a_parameter_of_a_failed_case_is_a_column(self):
        rows = [run_row(SMALL), run_row(SMALL, case=1, cnf_sha256=None, status="ERROR", params={"only_failed": 1})]
        header = next(csv.reader(io.StringIO(instances_text(rows))))

        self.assertIn("only_failed", header)

    def test_rows_given_as_a_generator_are_all_read(self):
        out = io.StringIO()
        write_instances_csv(out, (row for row in [run_row(SMALL), run_row(OTHER)]), FEATURES)

        self.assertEqual(len(table_of(out.getvalue())), 2)


if __name__ == "__main__":
    unittest.main()
