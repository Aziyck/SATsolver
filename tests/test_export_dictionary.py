"""The data dictionary and README of the extended export (plan benchmark-export, EXP-2).

Every column of runs.csv and instances.csv must have an entry, and each entry
must come from the catalogue that owns the column (the stat specs, the problems'
parameter fields, the CNF feature catalogue). The tests compare the entries with
those sources and with the headers the CSV writers really produce.
"""

import csv
import io
import json
import re
import unittest
from pathlib import Path

from problems import all_problems
from problems.base import ProblemSpec
from sat_core.cnf_features import CNF_FEATURE_SPECS
from sat_core.export import (
    EXPORT_FILES,
    EXPORT_FORMAT_VERSION,
    FORMAT_CHANGES,
    UNKNOWN_PARAMETER,
    dictionary,
    dictionary_json,
    readme_text,
    write_instances_csv,
    write_runs_csv,
)
from sat_core.params import ParamField
from sat_core.solver_registry import STAT_SPECS

TYPES = {"text", "integer", "number", "boolean"}


def one_row_per_problem() -> list[dict]:
    """A stored row of every problem with every field of it set (hidden ones too), as the CSV writers read it."""

    rows = []
    for index, spec in enumerate(all_problems()):
        params = {field.name: field.default for field in spec.fields}
        rows.append(
            {
                "benchmark_label": "J1",
                "case_index": index,
                "problem": spec.key,
                "case_label": spec.key,
                "params": params,
                "repeat": 1,
                "solver": "cdcl",
                "solver_label": "CDCL",
                "status": "SAT",
                "elapsed": 0.1,
                "variables": 3,
                "clauses": 3,
                "cnf_sha256": None,
            }
        )
    return rows


def header_of(write, rows) -> list[str]:
    out = io.StringIO()
    write(out, rows, {})
    return next(csv.reader(io.StringIO(out.getvalue())))


def names_of(entries: list[dict]) -> list[str]:
    return [entry["name"] for entry in entries]


class DictionaryColumnTests(unittest.TestCase):
    def test_every_column_of_runs_csv_and_instances_csv_has_an_entry_and_no_entry_is_extra(self):
        rows = one_row_per_problem()
        columns = dictionary()["columns"]

        self.assertEqual(names_of(columns["runs.csv"]), header_of(write_runs_csv, rows))
        self.assertEqual(names_of(columns["instances.csv"]), header_of(write_instances_csv, rows))

    def test_the_dictionary_of_one_problem_is_a_superset_of_its_headers(self):
        # A real export has the parameters of its own problems only; all of them must still be described.
        rows = [row for row in one_row_per_problem() if row["problem"] == "random_3sat"]
        columns = dictionary()["columns"]

        self.assertLess(set(header_of(write_runs_csv, rows)), set(names_of(columns["runs.csv"])))
        self.assertLess(set(header_of(write_instances_csv, rows)), set(names_of(columns["instances.csv"])))

    def test_a_parameter_only_stored_rows_have_is_described_when_the_rows_are_given(self):
        # A benchmark stored before a parameter was renamed still writes the old name as a column.
        rows = [row | {"params": {**row["params"], "old_param": 3}} for row in one_row_per_problem()]
        runs = dictionary(rows=rows)["columns"]["runs.csv"]
        old = next(entry for entry in runs if entry["name"] == "old_param")

        # The same names; the order differs, as the CSV puts a parameter where a row first has it.
        self.assertEqual(set(names_of(runs)), set(header_of(write_runs_csv, rows)))
        instances = dictionary(rows=rows)["columns"]["instances.csv"]
        self.assertEqual(set(names_of(instances)), set(header_of(write_instances_csv, rows)))
        self.assertEqual(old["meaning"], UNKNOWN_PARAMETER)
        self.assertNotIn("old_param", names_of(dictionary()["columns"]["runs.csv"]))

    def test_every_entry_has_all_five_parts_and_a_known_type(self):
        for file, entries in dictionary()["columns"].items():
            for entry in entries:
                with self.subTest(file=file, column=entry["name"]):
                    self.assertEqual(set(entry), {"name", "type", "unit", "group", "meaning"})
                    self.assertIn(entry["type"], TYPES)
                    self.assertTrue(entry["group"])
                    self.assertTrue(entry["meaning"].strip())
                    self.assertIsInstance(entry["unit"], str)

    def test_no_column_name_repeats_inside_a_file(self):
        for file, entries in dictionary()["columns"].items():
            self.assertEqual(len(set(names_of(entries))), len(entries), file)


class DictionarySourceTests(unittest.TestCase):
    """An entry is read from the catalogue that owns the column, so a change there shows up here."""

    def entry(self, file: str, name: str) -> dict:
        return next(entry for entry in dictionary()["columns"][file] if entry["name"] == name)

    def test_a_feature_column_takes_unit_group_and_meaning_from_the_feature_catalogue(self):
        for spec in CNF_FEATURE_SPECS:
            entry = self.entry("instances.csv", spec.key)
            with self.subTest(key=spec.key):
                self.assertEqual((entry["unit"], entry["group"], entry["meaning"]), (spec.unit, spec.group, spec.meaning))

    def test_the_match_column_and_the_manifest_name_both_reasons_of_a_mismatch(self):
        holds = {file.name: file.holds for file in EXPORT_FILES}
        for text in (self.entry("runs.csv", "cnf_match")["meaning"], holds["manifest.json"]):
            self.assertRegex(text, "another hash|did not match")
            self.assertIn("could not be rebuilt", text)

    def test_feature_types_are_the_types_of_the_catalogue(self):
        types = {entry["name"]: entry["type"] for entry in dictionary()["columns"]["instances.csv"]}

        for spec in CNF_FEATURE_SPECS:
            self.assertEqual(types[spec.key], spec.type, spec.key)

        self.assertEqual(types["cnf_sha256"], "text")
        self.assertEqual(types["cnf_clauses"], "integer")
        self.assertEqual(types["cnf_clause_length_mean"], "number")
        self.assertEqual(types["cnf_unit_share"], "number")
        self.assertEqual(types["cnf_root_conflict"], "boolean")
        self.assertEqual(types["cnf_features_version"], "integer")

    def test_runs_csv_describes_every_feature_as_the_catalogue_does_the_two_size_columns_included(self):
        # A row's own variable and clause counts are the numbers of cnf_variables and cnf_clauses.
        runs = {entry["name"]: entry for entry in dictionary()["columns"]["runs.csv"]}

        for spec in CNF_FEATURE_SPECS:
            self.assertEqual(runs[spec.key]["meaning"], spec.meaning, spec.key)

    def test_every_csv_statistic_has_an_entry_with_the_catalogues_help_and_unit(self):
        runs = {entry["name"]: entry for entry in dictionary()["columns"]["runs.csv"]}
        csv_stats = [spec for spec in STAT_SPECS if spec.csv]

        self.assertTrue(csv_stats)
        for spec in csv_stats:
            with self.subTest(key=spec.key):
                self.assertEqual(runs[spec.key]["meaning"], spec.help)
                self.assertEqual(runs[spec.key]["unit"], spec.unit)
        # A statistic the CSV leaves out is not described: it is not a column.
        self.assertNotIn("avg_lbd", runs)
        # Pinned for every column: the type is not in the catalogue, so a new CSV statistic must be added here.
        self.assertEqual(
            {spec.key: runs[spec.key]["type"] for spec in csv_stats},
            {
                "decisions": "integer",
                "conflicts": "integer",
                "propagations": "integer",
                "learned_clauses": "integer",
                "restarts": "integer",
                "tries": "integer",
                "flips": "integer",
                "best_unsatisfied": "integer",
                "final_noise": "number",
                "cb": "number",
                "final_cb": "number",
                "peak_stored_literals": "integer",
                "simplified_variables": "integer",
                "simplified_clauses": "integer",
                "simplify_seconds": "number",
                "peak_memory_mb": "number",
                "baseline_memory_mb": "number",
            },
        )

    def test_a_parameter_entry_takes_its_meaning_unit_and_type_from_the_field(self):
        runs = {entry["name"]: entry for entry in dictionary()["columns"]["runs.csv"]}
        by_name = {field.name: field for spec in all_problems() for field in spec.fields}

        self.assertIn(by_name["ratio"].help, runs["ratio"]["meaning"])
        self.assertEqual(runs["ratio"]["type"], "number")
        self.assertEqual(runs["variables"]["type"], "integer")
        self.assertEqual(runs["seed"]["type"], "integer")
        self.assertEqual(runs["graph_mode"]["type"], "text")
        # A choice lists its values, and a problem that uses the parameter is named.
        for choice in by_name["graph_mode"].choice_values():
            self.assertIn(choice, runs["graph_mode"]["meaning"])
        self.assertIn("random_3sat", runs["ratio"]["meaning"])
        self.assertEqual({entry["group"] for entry in dictionary()["columns"]["runs.csv"] if entry["name"] == "ratio"}, {"Case parameters"})

    def test_a_parameter_two_problems_describe_differently_names_the_problem_of_each_description(self):
        # sudoku's size takes four values, n_queens' any: the values must not be read as n_queens' too.
        size = next(entry for entry in dictionary()["columns"]["runs.csv"] if entry["name"] == "size")

        self.assertIn("For sudoku: Size. Values: 4, 9, 16, 25.", size["meaning"])
        self.assertIn("For n_queens: Board size n.", size["meaning"])
        self.assertNotIn("Used by", size["meaning"])

    def test_a_parameter_named_like_another_column_is_listed_under_its_prefixed_name(self):
        class Odd(ProblemSpec):
            key = "odd"
            fields = (
                ParamField("status", "Status", "text", default="x", help="A parameter that clashes with a base column."),
                ParamField("cnf_literals", "Literals", "int", default=1, help="One that clashes with a feature."),
                ParamField("error", "Error", "int", default=1, help="One that clashes with the error column."),
            )

        columns = dictionary([Odd()])["columns"]
        for file in ("runs.csv", "instances.csv"):
            names = names_of(columns[file])
            with self.subTest(file=file):
                self.assertEqual(len(set(names)), len(names))
                self.assertIn("param_status", names)
                self.assertIn("param_cnf_literals", names)
                self.assertIn("param_error", names)
        # The entry of the base column is still its own.
        status = next(entry for entry in columns["runs.csv"] if entry["name"] == "status")
        self.assertNotIn("clashes", status["meaning"])

        row = one_row_per_problem()[0] | {"params": {"status": "x", "cnf_literals": 1, "error": 1}}
        self.assertEqual(names_of(columns["runs.csv"]), header_of(write_runs_csv, [row]))
        self.assertEqual(names_of(columns["instances.csv"]), header_of(write_instances_csv, [row]))


class FilesAndReadmeTests(unittest.TestCase):
    def test_the_file_list_is_the_one_of_the_plan_and_each_file_says_what_it_holds(self):
        self.assertEqual(
            [(file.name, file.choice, file.in_zip) for file in EXPORT_FILES],
            [
                ("runs.csv", None, "always"),
                ("manifest.json", None, "always"),
                ("instances.csv", "instances", "default"),
                ("dictionary.json", "dictionary", "default"),
                ("README.md", "dictionary", "default"),
                ("cnf/<cnf_sha256>.cnf", "cnf", "optional"),
            ],
        )
        for file in EXPORT_FILES:
            self.assertTrue(file.holds.strip(), file.name)

    def test_the_json_carries_the_file_descriptions_so_a_dialog_can_read_them_from_one_place(self):
        data = json.loads(dictionary_json())

        self.assertEqual(data["format_version"], EXPORT_FORMAT_VERSION)
        self.assertEqual(
            [(file["name"], file["holds"], file["choice"], file["in_zip"]) for file in data["files"]],
            [(file.name, file.holds, file.choice, file.in_zip) for file in EXPORT_FILES],
        )
        self.assertEqual(data["columns"], dictionary()["columns"])
        self.assertEqual(data["changes"], [{"format_version": v, "change": text} for v, text in FORMAT_CHANGES])

    def test_the_readme_shows_every_entry_every_file_and_every_format_change(self):
        text = readme_text()
        columns = dictionary()["columns"]

        for file in EXPORT_FILES:
            self.assertIn(f"`{file.name}`", text)
            self.assertIn(file.holds, text)
        for file, entries in columns.items():
            head = text.index(f"## {file}")
            section = text[head : text.find("\n## ", head + 1) if "\n## " in text[head + 1 :] else len(text)]
            for entry in entries:
                row = f"| `{entry['name']}` | {entry['type']} | {entry['unit']} | {entry['group']} | "
                self.assertIn(row, section)
        for version, change in FORMAT_CHANGES:
            self.assertIn(f"Version {version}", text)
            self.assertIn(change, text)

    def test_the_newest_format_change_is_the_current_version_and_version_2_names_the_solver_seed_column(self):
        self.assertEqual(FORMAT_CHANGES[-1][0], EXPORT_FORMAT_VERSION)
        self.assertIn("solver_seed", dict(FORMAT_CHANGES)[2])

    def test_a_pipe_in_a_meaning_does_not_break_the_readme_table(self):
        class Pipe(ProblemSpec):
            key = "pipe"
            fields = (ParamField("pipe", "Pipe", "text", default="x", help="Either a|b or c."),)

        text = readme_text([Pipe()])
        line = next(line for line in text.splitlines() if line.startswith("| `pipe` |"))

        self.assertEqual(line.replace("\\|", "").count("|"), 6)  # five cells, so six borders

    def test_the_readme_has_no_line_the_dictionary_does_not_back(self):
        # The same content twice: every table row of the README names a dictionary entry.
        text = readme_text()
        names = {entry["name"] for entries in dictionary()["columns"].values() for entry in entries}
        file_names = {file.name for file in EXPORT_FILES}
        rows = [line for line in text.splitlines() if line.startswith("| `")]

        self.assertTrue(rows)
        for line in rows:
            name = line.split("`")[1]
            self.assertIn(name, names | file_names, line)

    def test_the_readme_and_file_list_say_formulas_are_originals_and_give_steps_to_rebuild_simplified(self):
        holds = {file.name: file.holds for file in EXPORT_FILES}
        self.assertIn("original formula", holds["instances.csv"].lower())
        self.assertIn("original formula", holds["cnf/<cnf_sha256>.cnf"].lower())

        text = readme_text()
        self.assertIn("## Simplified formulas", text)
        head = text.index("## Simplified formulas")
        end = text.find("\n## ", head + 1)
        section = text[head : end if end != -1 else len(text)]
        self.assertIn("original formulas only", section)
        self.assertIn("Encode only", section)
        self.assertIn("Simplify first", section)
        self.assertIn("solvers.preprocess", section)
        self.assertIn("simplify(", section)
        self.assertIn("load_dimacs", section)
        self.assertIn("clauses_to_dimacs", section)


class BuilderManifestVersionTests(unittest.TestCase):
    """"Save as manifest" in the builder (BIM-7) stamps its own copy of the format version."""

    def test_the_builder_writes_the_format_version_the_export_writes(self):
        # A builder file stamped with an old version would be read in the old shape after a format change.
        source = (Path(__file__).resolve().parents[1] / "frontend" / "src" / "lib" / "benchmark.ts").read_text(encoding="utf-8")
        match = re.search(r"export const MANIFEST_FORMAT_VERSION = (\d+);", source)
        self.assertIsNotNone(match, "MANIFEST_FORMAT_VERSION not found in frontend/src/lib/benchmark.ts")
        self.assertEqual(int(match.group(1)), EXPORT_FORMAT_VERSION)


if __name__ == "__main__":
    unittest.main()
