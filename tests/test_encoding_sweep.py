"""ENC-7: an encoding field, or a field that adds or leaves out clauses, sweeps and exports like any other parameter.

A benchmark segment that lists two values makes one case per value, the
CSV export has a column for the field, and the limit rules see the helper
variables of each encoding (docs/guide/benchmarking.md).
"""

import csv
import io
import unittest

from sat_core.benchmark import parse_request, run_benchmark
from sat_core.export import rows_to_csv
from sat_core.models import STATUS_SAT, STATUS_SKIPPED

# A 5-node path graph: small enough to solve at once, large enough that the
# sequential encoding needs helper variables (groups of 5 literals).
GRAPH = {"graph_mode": "manual", "nodes": 5, "edges": "1-2, 2-3, 3-4, 4-5"}
# Independent Set and Clique: k = 2 on the same path, SAT for both.
SET_K2 = {"graph_mode": "manual", "nodes": 5, "edges": "1-2, 2-3, 3-4, 4-5", "target": 2}

SWEEPS = [
    ("sudoku", "implied_clauses", "off, on", {"source": "generated", "size": 4, "seed": 1}),
    ("n_queens", "implied_clauses", "off, on", {"size": 4}),
    ("n_queens", "symmetry_breaking", "off, on", {"size": 4}),
    ("hamiltonian_path", "symmetry_breaking", "off, on", GRAPH),
    ("hamiltonian_path", "amo_encoding", "pairwise, sequential", GRAPH),
    ("independent_set", "set_encoding", "slots, counter", SET_K2),
    ("clique", "set_encoding", "slots, counter", SET_K2),
    ("independent_set", "symmetry_breaking", "off, on", SET_K2),
    ("clique", "symmetry_breaking", "off, on", SET_K2),
    ("graph_coloring", "symmetry_breaking", "off, on", {"graph_mode": "gnm", "nodes": 6, "edge_count": 8, "seed": 1}),
    ("graph_coloring", "node_colors", "exactly_one, at_least_one", {"graph_mode": "gnm", "nodes": 6, "edge_count": 8, "seed": 1}),
]


def request(problem: str, segment: dict, **overrides) -> dict:
    return {
        "problems": [problem],
        "segments": [segment],
        "solvers": [{"solver": "cdcl"}],
        "repeats": 1,
        "seed": 1,
        "timeout": 30,
        **overrides,
    }


def csv_rows(rows) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(rows_to_csv(rows))))


class EncodingSweepTests(unittest.TestCase):
    def test_an_encoding_field_makes_one_case_per_value_and_a_csv_column(self):
        for problem, field, sweep, segment in SWEEPS:
            values = [value.strip() for value in sweep.split(",")]
            with self.subTest(problem=problem, field=field):
                plan = parse_request(request(problem, {**segment, field: sweep}))
                self.assertEqual([case.params[field] for case in plan.cases], values)
                # Each value gets its own label, so the cases stay apart in tables and charts.
                self.assertEqual(len({case.label for case in plan.cases}), len(values))

                rows = run_benchmark(plan)
                self.assertEqual([row.status for row in rows], [STATUS_SAT] * len(values))
                exported = csv_rows(rows)
                self.assertEqual([line[field] for line in exported], values)

    def test_symmetry_breaking_is_swept_only_for_the_slots(self):
        for problem in ("independent_set", "clique"):
            with self.subTest(problem=problem):
                plan = parse_request(request(problem, {**SET_K2, "set_encoding": "slots, counter", "symmetry_breaking": "off, on"}))
                self.assertEqual(
                    [(case.params["set_encoding"], case.params["symmetry_breaking"]) for case in plan.cases],
                    [("slots", "off"), ("slots", "on"), ("counter", "off")],
                )
                # The counter has no slots to order, so its cell is empty.
                self.assertEqual([line["symmetry_breaking"] for line in csv_rows(run_benchmark(plan))], ["off", "on", ""])

    def test_a_row_without_the_field_gives_an_empty_cell(self):
        plan = parse_request(request("hamiltonian_path", {**GRAPH, "amo_encoding": "sequential"}))
        new_row = run_benchmark(plan)[0].to_dict()
        # A row stored before ENC-3 has no amo_encoding in its params.
        old_row = {**new_row, "params": {name: value for name, value in new_row["params"].items() if name != "amo_encoding"}}
        exported = csv_rows([old_row, new_row])
        self.assertEqual([line["amo_encoding"] for line in exported], ["", "sequential"])

    def test_size_variables_counts_helper_variables(self):
        plan = parse_request(request("hamiltonian_path", {**GRAPH, "amo_encoding": "pairwise, sequential"}))
        pairwise, sequential = run_benchmark(plan)
        # Pairwise uses only the 5 x 5 position variables; sequential adds its helpers.
        self.assertEqual(pairwise.size_variables, 25)
        self.assertGreater(sequential.size_variables, 25)
        self.assertEqual(sequential.size_variables, sequential.variables)

    def test_a_limit_rule_can_skip_one_encoding_of_a_case_and_not_another(self):
        rules = [{"solver": "cdcl", "action": "skip", "min_variables": 26}]
        plan = parse_request(request("hamiltonian_path", {**GRAPH, "amo_encoding": "pairwise, sequential"}, rules=rules))
        pairwise, sequential = run_benchmark(plan)
        self.assertEqual(pairwise.status, STATUS_SAT)
        self.assertEqual(sequential.status, STATUS_SKIPPED)


if __name__ == "__main__":
    unittest.main()
