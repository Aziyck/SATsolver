"""
CNF-1 and CNF-2: the catalogue, the canonical hash, and every field, checked
against values worked out by hand and against brute-force references.
"""

import copy
import hashlib
import math
from pathlib import Path
import random
import re
import unittest
import zlib
from unittest import mock

import problems  # noqa: F401  (registers every problem)
from problems.base import all_problems
from problems.random_3sat import Random3SAT
from sat_core.cnf_features import CNF_FEATURE_SPECS, CNF_FEATURES_VERSION, cnf_features
from sat_core.dimacs import canonical_dimacs
from sat_core.models import ProblemInstance
from sat_core.runtime import EVENT_LOG, RunToken

KEYS = [spec.key for spec in CNF_FEATURE_SPECS]
NULL = None
# The groups CNF-1 added; the hand-built tests of that task name every key of these.
CNF1_KEYS = {
    spec.key for spec in CNF_FEATURE_SPECS
    if spec.group in {"Identity", "Size", "Clause lengths", "Polarity", "Bookkeeping"}
} - {"cnf_sha256", "cnf_seconds"}
CNF2_KEYS = [
    "cnf_degree_mean", "cnf_degree_std", "cnf_degree_max", "cnf_degree_gini",
    "cnf_components", "cnf_largest_component_share", "cnf_root_units", "cnf_root_conflict",
    "cnf_implication_sccs", "cnf_equivalent_variables",
    "cnf_threshold_ratio", "cnf_compression_ratio",
]


def instance(clauses, problem_type="test"):
    return ProblemInstance(name="t", problem_type=problem_type, clauses=clauses)


def sha(text):
    return hashlib.sha256(text.encode("ascii")).hexdigest()


class CountdownToken(RunToken):
    """Reports a cancel from its n-th check on, so a test can stop the run between two passes."""

    def __init__(self, cancel_on_check):
        super().__init__()
        self.checks = 0
        self.cancel_on_check = cancel_on_check

    def is_cancelled(self):
        self.checks += 1
        return self.checks >= self.cancel_on_check


class CatalogueTests(unittest.TestCase):
    def test_every_key_starts_with_cnf_and_every_spec_is_described(self):
        self.assertEqual(len(KEYS), len(set(KEYS)))
        for spec in CNF_FEATURE_SPECS:
            self.assertTrue(spec.key.startswith("cnf_"), spec.key)
            self.assertTrue(spec.label and spec.group and spec.meaning, spec.key)
            self.assertIsInstance(spec.unit, str, spec.key)
        self.assertNotIn("version", KEYS)
        self.assertNotIn("error", KEYS)

    def test_every_spec_has_one_of_the_four_types_of_the_data_dictionary(self):
        for spec in CNF_FEATURE_SPECS:
            self.assertIn(spec.type, {"text", "integer", "number", "boolean"}, spec.key)

    def test_a_spec_with_an_unknown_type_fails_when_it_is_declared(self):
        from sat_core.cnf_features import _spec

        with self.assertRaisesRegex(ValueError, "cnf_x: unknown feature type 'float'"):
            _spec("cnf_x", "X", "", "float", "Size", "A misspelt type.")

    def test_every_computed_value_has_the_type_of_its_spec(self):
        # A type is what a consumer formats by, so a value of another type (a float where the
        # spec says integer, a bool where it says integer) must fail here.
        python_type = {"text": str, "integer": int, "number": float, "boolean": bool}
        formulas = [(problem.key, problem.build(problem.parse({}))) for problem in all_problems() if problem.key != "dimacs"]
        formulas.append(("empty", instance([])))
        formulas.append(("conflict", instance([[1], [-1], []], problem_type=Random3SAT.key)))
        formulas.append(("random_3sat", instance([[a, b, c] for a in (1, -1) for b in (2, -2) for c in (3, -3)], problem_type=Random3SAT.key)))
        self.assertGreater(len(formulas), 5)  # the problems differ in shape, so their values differ in type
        for name, built in formulas:
            values = cnf_features(built)
            for spec in CNF_FEATURE_SPECS:
                value = values[spec.key]
                if value is None:
                    continue
                with self.subTest(formula=name, key=spec.key):
                    self.assertIs(type(value), python_type[spec.type])

    def test_the_doc_page_has_one_entry_per_catalogue_key(self):
        # MUST 9: each key is a "### `cnf_...`" heading, and no heading names a key the catalogue lost.
        page = Path(__file__).resolve().parents[1] / "docs" / "algorithms" / "cnf-features.md"
        headings = re.findall(r"^### `(cnf_[a-z0-9_]+)`", page.read_text(encoding="utf-8"), re.MULTILINE)
        self.assertEqual(len(headings), len(set(headings)), "a key has two entries")
        self.assertEqual(set(headings), set(KEYS))

    def test_result_has_version_then_every_catalogue_key_then_error(self):
        result = cnf_features(instance([[1, 2], [-1]]))

        self.assertEqual(list(result), ["version", *KEYS, "error"])

    def test_this_task_covers_identity_size_lengths_polarity_and_bookkeeping(self):
        groups = {spec.group for spec in CNF_FEATURE_SPECS}

        self.assertTrue({"Identity", "Size", "Clause lengths", "Polarity", "Bookkeeping"} <= groups)

    def test_version_is_the_integer_one_and_seconds_are_the_time_spent(self):
        result = cnf_features(instance([[1]]))

        self.assertEqual(CNF_FEATURES_VERSION, 1)
        self.assertEqual(result["version"], 1)
        self.assertIs(type(result["version"]), int)
        self.assertIsNone(result["error"])
        self.assertIsInstance(result["cnf_seconds"], float)
        self.assertGreaterEqual(result["cnf_seconds"], 0.0)

    def test_seconds_come_from_the_clock(self):
        with mock.patch("sat_core.cnf_features.perf_counter", side_effect=[10.0, 10.25]):
            result = cnf_features(instance([[1]]))

        self.assertEqual(result["cnf_seconds"], 0.25)


class IdentityTests(unittest.TestCase):
    def test_hash_is_sha256_of_the_canonical_text(self):
        clauses = [[2, -1], [3], [-1, 2], [4, -3, 1]]

        expected = sha("p cnf 4 4\n-1 2 0\n-1 2 0\n1 -3 4 0\n3 0\n")
        self.assertEqual(canonical_dimacs(clauses), "p cnf 4 4\n-1 2 0\n-1 2 0\n1 -3 4 0\n3 0\n")
        self.assertEqual(cnf_features(instance(clauses))["cnf_sha256"], expected)
        self.assertEqual(expected, sha(canonical_dimacs(clauses)))

    def test_same_clauses_in_any_order_give_the_same_hash(self):
        rng = random.Random(7)
        clauses = [[1, -2, 3], [-1, 2], [4, -3], [2], [5, 1, -4]]
        reference = cnf_features(instance(clauses))["cnf_sha256"]

        for _ in range(20):
            shuffled = [rng.sample(clause, len(clause)) for clause in clauses]
            rng.shuffle(shuffled)
            self.assertEqual(cnf_features(instance(shuffled))["cnf_sha256"], reference)

    def test_changing_one_literal_changes_the_hash(self):
        base = cnf_features(instance([[1, -2, 3], [-1, 2]]))["cnf_sha256"]

        self.assertNotEqual(cnf_features(instance([[1, -2, -3], [-1, 2]]))["cnf_sha256"], base)
        self.assertNotEqual(cnf_features(instance([[1, -2, 3], [-1, 2], [2]]))["cnf_sha256"], base)

    def test_clauses_of_the_instance_and_their_order_are_unchanged(self):
        clauses = [[3, -1], [2, 1, -3], [], [2]]
        before = copy.deepcopy(clauses)
        inners = [id(clause) for clause in clauses]
        subject = instance(clauses)

        cnf_features(subject)

        self.assertEqual(subject.clauses, before)
        self.assertIs(subject.clauses, clauses)
        self.assertEqual([id(clause) for clause in subject.clauses], inners)


class HandBuiltFormulaTests(unittest.TestCase):
    def check(self, clauses, expected):
        result = cnf_features(instance(clauses))
        for key, value in expected.items():
            if isinstance(value, float):
                self.assertAlmostEqual(result[key], value, msg=key)
            else:
                self.assertEqual(result[key], value, key)
        # Every CNF-1 field is named in the expectation, so none goes unchecked.
        self.assertEqual(set(expected), CNF1_KEYS)
        self.assertEqual(result["cnf_sha256"], sha(canonical_dimacs(clauses)))

    def test_empty_formula(self):
        self.check([], {
            "cnf_variables": 0, "cnf_max_variable": 0, "cnf_clauses": 0, "cnf_literals": 0,
            "cnf_clause_variable_ratio": NULL,
            "cnf_clause_length_min": NULL, "cnf_clause_length_mean": NULL, "cnf_clause_length_max": NULL,
            "cnf_unit_share": NULL, "cnf_binary_share": NULL, "cnf_ternary_share": NULL, "cnf_horn_share": NULL,
            "cnf_positive_share": NULL, "cnf_pure_variables": 0, "cnf_pure_fixpoint_variables": 0,
            "cnf_polarity_balance_mean": NULL, "cnf_polarity_balance_std": NULL,
            "cnf_polarity_balance_min": NULL, "cnf_polarity_balance_max": NULL,
        })

    def test_formula_with_an_empty_clause(self):
        # The empty clause has length 0 and no positive literal, so it is Horn.
        self.check([[]], {
            "cnf_variables": 0, "cnf_max_variable": 0, "cnf_clauses": 1, "cnf_literals": 0,
            "cnf_clause_variable_ratio": NULL,
            "cnf_clause_length_min": 0, "cnf_clause_length_mean": 0.0, "cnf_clause_length_max": 0,
            "cnf_unit_share": 0.0, "cnf_binary_share": 0.0, "cnf_ternary_share": 0.0, "cnf_horn_share": 1.0,
            "cnf_positive_share": NULL, "cnf_pure_variables": 0, "cnf_pure_fixpoint_variables": 0,
            "cnf_polarity_balance_mean": NULL, "cnf_polarity_balance_std": NULL,
            "cnf_polarity_balance_min": NULL, "cnf_polarity_balance_max": NULL,
        })

    def test_tautology_is_kept_and_counted(self):
        self.check([[1, -1]], {
            "cnf_variables": 1, "cnf_max_variable": 1, "cnf_clauses": 1, "cnf_literals": 2,
            "cnf_clause_variable_ratio": 1.0,
            "cnf_clause_length_min": 2, "cnf_clause_length_mean": 2.0, "cnf_clause_length_max": 2,
            "cnf_unit_share": 0.0, "cnf_binary_share": 1.0, "cnf_ternary_share": 0.0, "cnf_horn_share": 1.0,
            "cnf_positive_share": 0.5, "cnf_pure_variables": 0, "cnf_pure_fixpoint_variables": 0,
            "cnf_polarity_balance_mean": 1.0, "cnf_polarity_balance_std": 0.0,
            "cnf_polarity_balance_min": 1.0, "cnf_polarity_balance_max": 1.0,
        })

    def test_duplicate_literals_count_as_occurrences(self):
        # (1 1 -2) has length 3 and two positive literals, so it is not Horn;
        # variable 1 is pure, and removing its clause leaves (2), so 2 becomes pure.
        self.check([[1, 1, -2], [2]], {
            "cnf_variables": 2, "cnf_max_variable": 2, "cnf_clauses": 2, "cnf_literals": 4,
            "cnf_clause_variable_ratio": 1.0,
            "cnf_clause_length_min": 1, "cnf_clause_length_mean": 2.0, "cnf_clause_length_max": 3,
            "cnf_unit_share": 0.5, "cnf_binary_share": 0.0, "cnf_ternary_share": 0.5, "cnf_horn_share": 0.5,
            "cnf_positive_share": 0.75, "cnf_pure_variables": 1, "cnf_pure_fixpoint_variables": 2,
            "cnf_polarity_balance_mean": 0.5, "cnf_polarity_balance_std": 0.5,
            "cnf_polarity_balance_min": 0.0, "cnf_polarity_balance_max": 1.0,
        })

    def test_mixed_formula_with_gaps_in_the_numbering(self):
        # Variables 1..5 and 7: the max variable (7) differs from the variable count (6).
        # Balances min/max per variable: x1 1/1, x2 1/2, x3 1/2, x4 0, x5 0, x7 0.
        self.check([[1, 2, 3], [-1, -2], [-3], [2, 3, -4, 5], [7]], {
            "cnf_variables": 6, "cnf_max_variable": 7, "cnf_clauses": 5, "cnf_literals": 11,
            "cnf_clause_variable_ratio": 5 / 6,
            "cnf_clause_length_min": 1, "cnf_clause_length_mean": 11 / 5, "cnf_clause_length_max": 4,
            "cnf_unit_share": 0.4, "cnf_binary_share": 0.2, "cnf_ternary_share": 0.2, "cnf_horn_share": 0.6,
            "cnf_positive_share": 7 / 11, "cnf_pure_variables": 3,
            # 4 false and 5, 7 true remove (2 3 -4 5) and (7); (1 2 3), (-1 -2), (-3) stay with both signs.
            "cnf_pure_fixpoint_variables": 3,
            "cnf_polarity_balance_mean": 2.0 / 6,
            "cnf_polarity_balance_std": math.sqrt((1 + 0.25 + 0.25) / 6 - (2.0 / 6) ** 2),
            "cnf_polarity_balance_min": 0.0, "cnf_polarity_balance_max": 1.0,
        })

    def test_pure_literal_elimination_cascades(self):
        # Only x1 is pure at first; removing (1 2) makes -2 pure, then removing (-2 3) makes -3 pure.
        self.check([[1, 2], [-2, 3], [-3]], {
            "cnf_variables": 3, "cnf_max_variable": 3, "cnf_clauses": 3, "cnf_literals": 5,
            "cnf_clause_variable_ratio": 1.0,
            "cnf_clause_length_min": 1, "cnf_clause_length_mean": 5 / 3, "cnf_clause_length_max": 2,
            "cnf_unit_share": 1 / 3, "cnf_binary_share": 2 / 3, "cnf_ternary_share": 0.0, "cnf_horn_share": 2 / 3,
            "cnf_positive_share": 3 / 5, "cnf_pure_variables": 1, "cnf_pure_fixpoint_variables": 3,
            "cnf_polarity_balance_mean": 2 / 3, "cnf_polarity_balance_std": math.sqrt(2) / 3,
            "cnf_polarity_balance_min": 0.0, "cnf_polarity_balance_max": 1.0,
        })

    def test_elimination_stops_when_no_literal_is_pure(self):
        # x1 and x2 each occur with both signs and nothing else is removable.
        result = cnf_features(instance([[1, 2], [-1, 2], [1, -2], [-1, -2]]))

        self.assertEqual(result["cnf_pure_variables"], 0)
        self.assertEqual(result["cnf_pure_fixpoint_variables"], 0)
        self.assertEqual(result["cnf_polarity_balance_min"], 1.0)

    def test_shares_of_the_three_clause_lengths(self):
        result = cnf_features(instance([[1], [1, 2], [1, 2, 3], [1, 2, 3, 4], [-1, -2, -3, -4, -5]]))

        self.assertEqual(result["cnf_unit_share"], 0.2)
        self.assertEqual(result["cnf_binary_share"], 0.2)
        self.assertEqual(result["cnf_ternary_share"], 0.2)
        self.assertEqual(result["cnf_clause_length_max"], 5)
        self.assertEqual(result["cnf_horn_share"], 0.4)


class CatalogueCoversCnf2Tests(unittest.TestCase):
    def test_returned_keys_equal_the_catalogue_keys(self):
        for clauses in ([], [[]], [[1, 2], [-1]]):
            result = cnf_features(instance(clauses))

            self.assertEqual(set(result) - {"version", "error"}, set(KEYS))

    def test_the_new_fields_are_in_the_catalogue_with_their_groups(self):
        groups = {spec.key: spec.group for spec in CNF_FEATURE_SPECS}

        for key in CNF2_KEYS:
            self.assertIn(key, groups)
        self.assertEqual({groups[key] for key in CNF2_KEYS}, {"Variable degree", "Structure", "Random 3-SAT", "Regularity"})
        self.assertEqual(
            {key for key in groups if key.startswith("cnf_degree_")},
            {"cnf_degree_mean", "cnf_degree_std", "cnf_degree_max", "cnf_degree_gini"},
        )


class Cnf2HandBuiltTests(unittest.TestCase):
    def check(self, clauses, expected):
        """Every CNF-2 field except the threshold (None here) and the compression ratio (zlib, worked out in the test)."""
        text = canonical_dimacs(clauses).encode("ascii")
        full = {"cnf_threshold_ratio": NULL, "cnf_compression_ratio": len(zlib.compress(text, 1)) / len(text), **expected}
        result = cnf_features(instance(clauses))

        self.assertEqual(set(full), set(CNF2_KEYS))
        for key, value in full.items():
            if isinstance(value, float):
                self.assertAlmostEqual(result[key], value, msg=key)
            else:
                self.assertEqual(result[key], value, key)
                self.assertIs(type(result[key]), type(value), key)

    def keys(self, clauses, expected):
        result = cnf_features(instance(clauses))
        for key, value in expected.items():
            self.assertEqual(result[key], value, f"{key} of {clauses}")

    def test_empty_formula(self):
        self.check([], {
            "cnf_degree_mean": NULL, "cnf_degree_std": NULL, "cnf_degree_max": NULL, "cnf_degree_gini": NULL,
            "cnf_components": 0, "cnf_largest_component_share": NULL,
            "cnf_root_units": 0, "cnf_root_conflict": False,
            "cnf_implication_sccs": 0, "cnf_equivalent_variables": 0,
        })

    def test_an_empty_clause_is_a_root_conflict(self):
        self.check([[]], {
            "cnf_degree_mean": NULL, "cnf_degree_std": NULL, "cnf_degree_max": NULL, "cnf_degree_gini": NULL,
            "cnf_components": 0, "cnf_largest_component_share": NULL,
            "cnf_root_units": NULL, "cnf_root_conflict": True,
            "cnf_implication_sccs": 0, "cnf_equivalent_variables": 0,
        })

    def test_two_disconnected_parts_and_an_isolated_unit(self):
        # Components {1,2,3,4}, {5,6,7,8}, {9}. Degrees 1 (seven times) and 2 (variables 3 and 6).
        self.check([[1, 2, 3], [-3, 4], [5, 6], [-6, 7, 8], [9]], {
            "cnf_degree_mean": 11 / 9, "cnf_degree_std": math.sqrt(14) / 9, "cnf_degree_max": 2,
            "cnf_degree_gini": 14 / 99,
            "cnf_components": 3, "cnf_largest_component_share": 4 / 9,
            "cnf_root_units": 1, "cnf_root_conflict": False,
            "cnf_implication_sccs": 0, "cnf_equivalent_variables": 0,
        })

    def test_unsat_by_unit_propagation_alone(self):
        # 1 forces 2, 2 forces 3, and the unit (-3) is then falsified.
        self.check([[1], [-1, 2], [-2, 3], [-3]], {
            "cnf_degree_mean": 2.0, "cnf_degree_std": 0.0, "cnf_degree_max": 2, "cnf_degree_gini": 0.0,
            "cnf_components": 1, "cnf_largest_component_share": 1.0,
            "cnf_root_units": NULL, "cnf_root_conflict": True,
            "cnf_implication_sccs": 0, "cnf_equivalent_variables": 0,
        })

    def test_propagation_that_ends_without_a_conflict(self):
        # 1 forces 2 forces 3; (3 4) is then satisfied and (-4 5 6) stays open.
        self.check([[1], [-1, 2], [-2, 3], [3, 4], [-4, 5, 6]], {
            "cnf_degree_mean": 10 / 6, "cnf_degree_std": math.sqrt(2) / 3, "cnf_degree_max": 2,
            "cnf_degree_gini": 2 / 15,
            "cnf_components": 1, "cnf_largest_component_share": 1.0,
            "cnf_root_units": 3, "cnf_root_conflict": False,
            "cnf_implication_sccs": 0, "cnf_equivalent_variables": 0,
        })

    def test_a_clause_falsified_by_two_units_is_a_conflict(self):
        self.check([[1], [2], [-1, -2]], {
            "cnf_degree_mean": 2.0, "cnf_degree_std": 0.0, "cnf_degree_max": 2, "cnf_degree_gini": 0.0,
            "cnf_components": 1, "cnf_largest_component_share": 1.0,
            "cnf_root_units": NULL, "cnf_root_conflict": True,
            "cnf_implication_sccs": 0, "cnf_equivalent_variables": 0,
        })

    def test_contradictory_units(self):
        self.check([[1], [-1]], {
            "cnf_degree_mean": 2.0, "cnf_degree_std": 0.0, "cnf_degree_max": 2, "cnf_degree_gini": 0.0,
            "cnf_components": 1, "cnf_largest_component_share": 1.0,
            "cnf_root_units": NULL, "cnf_root_conflict": True,
            "cnf_implication_sccs": 0, "cnf_equivalent_variables": 0,
        })

    def test_equivalence_cycle_a_implies_b_implies_a(self):
        # (-1 2) and (-2 1): 1 -> 2 -> 1, and the mirror -1 -> -2 -> -1: one class of two variables.
        self.check([[-1, 2], [-2, 1]], {
            "cnf_degree_mean": 2.0, "cnf_degree_std": 0.0, "cnf_degree_max": 2, "cnf_degree_gini": 0.0,
            "cnf_components": 1, "cnf_largest_component_share": 1.0,
            "cnf_root_units": 0, "cnf_root_conflict": False,
            "cnf_implication_sccs": 1, "cnf_equivalent_variables": 2,
        })

    def test_three_cycle_next_to_a_separate_ternary_clause(self):
        self.check([[-1, 2], [-2, 3], [-3, 1], [4, 5, 6]], {
            "cnf_degree_mean": 1.5, "cnf_degree_std": 0.5, "cnf_degree_max": 2, "cnf_degree_gini": 1 / 6,
            "cnf_components": 2, "cnf_largest_component_share": 0.5,
            "cnf_root_units": 0, "cnf_root_conflict": False,
            "cnf_implication_sccs": 1, "cnf_equivalent_variables": 3,
        })

    def test_two_variables_equal_to_each_others_negation(self):
        # (-4 -5) and (4 5): 4 <-> -5 and 5 <-> -4.
        self.keys([[-4, -5], [4, 5]], {"cnf_implication_sccs": 1, "cnf_equivalent_variables": 2})

    def test_repeated_literal_clauses_are_units_not_implication_edges(self):
        # (1 1) and (-1 -1) are the units 1 and -1: a root conflict, and no binary clause at all.
        self.keys([[1, 1], [-1, -1]], {
            "cnf_implication_sccs": 0, "cnf_equivalent_variables": 0, "cnf_root_conflict": True, "cnf_root_units": NULL,
        })

    def test_a_binary_clause_with_a_repeated_literal_counts_as_binary(self):
        # (1 1 2) and (-1 -2) read as (1 2) and (-1 -2): 1 <-> -2.
        self.keys([[1, 1, 2], [-1, -2]], {"cnf_implication_sccs": 1, "cnf_equivalent_variables": 2})

    def test_all_four_binary_clauses_over_two_variables_make_one_class_of_four_literals(self):
        self.keys([[1, 2], [1, -2], [-1, 2], [-1, -2]], {
            "cnf_implication_sccs": 1, "cnf_equivalent_variables": 2,
            "cnf_root_units": 0, "cnf_root_conflict": False,
        })

    def test_a_tautology_is_no_cycle_and_no_conflict(self):
        self.keys([[1, -1]], {
            "cnf_implication_sccs": 0, "cnf_equivalent_variables": 0, "cnf_root_units": 0, "cnf_root_conflict": False,
        })

    def test_a_clause_of_one_repeated_literal_is_a_unit(self):
        # (1 1) forces 1, which forces 2 through (-1 2).
        self.keys([[1, 1], [-1, 2]], {"cnf_root_units": 2, "cnf_root_conflict": False})

    def test_a_satisfied_clause_is_not_unit_and_late_units_cascade(self):
        self.keys([[1], [1, 2], [-1, 3, 4]], {"cnf_root_units": 1, "cnf_root_conflict": False})
        # Units 1 and 2 shrink (-1 -2 3) to the unit 3.
        self.keys([[1], [-1, -2, 3], [2]], {"cnf_root_units": 3, "cnf_root_conflict": False})

    def test_degree_counts_occurrences_with_duplicates(self):
        # Variable 1 occurs three times (1, 1, -1), variable 2 once.
        result = cnf_features(instance([[1, 1, 2], [-1]]))

        self.assertEqual(result["cnf_degree_max"], 3)
        self.assertAlmostEqual(result["cnf_degree_mean"], 2.0)
        self.assertAlmostEqual(result["cnf_degree_std"], 1.0)

    def test_gini_of_one_variable_is_zero(self):
        self.assertEqual(cnf_features(instance([[1, -1, 1]]))["cnf_degree_gini"], 0.0)


class PureFixpointTests(unittest.TestCase):
    """Pure literal elimination, whose first rounds scan the clauses and whose later rounds use an occurrence table."""

    def reference(self, clauses):
        remaining = [list(clause) for clause in clauses]
        while True:
            literals = {lit for clause in remaining for lit in clause}
            pure = {lit for lit in literals if -lit not in literals}
            if not pure:
                break
            remaining = [clause for clause in remaining if not pure & set(clause)]
        variables = {abs(lit) for clause in clauses for lit in clause}
        return len(variables) - len({abs(lit) for clause in remaining for lit in clause})

    def test_a_long_chain_is_eliminated_to_the_end(self):
        # 1 is pure; removing (1 2) makes -2 pure, and so on down a chain far deeper than the scanning rounds.
        depth = 60
        clauses = [[1, 2]] + [[-v, v + 1] for v in range(2, depth)] + [[-depth]]

        result = cnf_features(instance(clauses))

        self.assertEqual(result["cnf_pure_fixpoint_variables"], depth)
        self.assertEqual(result["cnf_pure_variables"], 1)

    def test_a_chain_that_stops_halfway_leaves_the_rest(self):
        # The chain runs 1..5, then (-5 6) and (-5 -6) keep 5 and 6 in both signs.
        clauses = [[1, 2], [-2, 3], [-3, 4], [-4, 5], [-5, 6], [-5, -6], [5, 6]]

        self.assertEqual(cnf_features(instance(clauses))["cnf_pure_fixpoint_variables"], self.reference(clauses))
        self.assertEqual(self.reference(clauses), 4)

    def test_matches_a_plain_reference_on_random_formulas(self):
        rng = random.Random(99)
        for _ in range(500):
            variables = rng.randint(1, 9)
            clauses = [
                [rng.choice((-1, 1)) * rng.randint(1, variables) for _ in range(rng.choice((1, 2, 2, 3, 3)))]
                for _ in range(rng.randint(0, 14))
            ]

            self.assertEqual(cnf_features(instance(clauses))["cnf_pure_fixpoint_variables"], self.reference(clauses), clauses)


class OccurrenceTableLifetimeTests(unittest.TestCase):
    def test_the_occurrence_table_is_freed_before_the_implication_and_hash_passes(self):
        # A unit clause makes propagation build the table; it must not add to the memory peak of later passes.
        import sat_core.cnf_features as module

        seen = []
        real = module._implication_classes

        def spy(clauses, formula):
            seen.append("occurs" in formula.__dict__)
            return real(clauses, formula)

        with mock.patch.object(module, "_implication_classes", spy):
            result = cnf_features(instance([[1], [-1, 2], [2, 3]]))

        self.assertEqual(seen, [False])
        self.assertEqual(result["cnf_root_units"], 2)


class Cnf2ThresholdAndCompressionTests(unittest.TestCase):
    def test_threshold_is_the_clause_variable_ratio_over_the_random_3sat_threshold(self):
        clauses = [[a, b, c] for a in (1, -1) for b in (2, -2) for c in (3, -3)]

        result = cnf_features(instance(clauses, problem_type=Random3SAT.key))

        self.assertAlmostEqual(result["cnf_threshold_ratio"], (8 / 3) / 4.267)
        self.assertEqual(result["cnf_threshold_ratio"], result["cnf_clause_variable_ratio"] / 4.267)

    def test_threshold_is_null_for_every_other_problem_and_for_an_empty_formula(self):
        clauses = [[1, 2, 3], [-1, 2, 3]]

        self.assertIsNone(cnf_features(instance(clauses, problem_type="sudoku"))["cnf_threshold_ratio"])
        self.assertIsNone(cnf_features(instance(clauses))["cnf_threshold_ratio"])
        self.assertIsNone(cnf_features(instance([], problem_type=Random3SAT.key))["cnf_threshold_ratio"])

    def test_compression_ratio_is_zlib_size_over_plain_size_of_the_canonical_text(self):
        rng = random.Random(3)
        clauses = [[rng.choice((-1, 1)) * rng.randint(1, 60) for _ in range(3)] for _ in range(5000)]
        text = canonical_dimacs(clauses).encode("ascii")

        ratio = cnf_features(instance(clauses))["cnf_compression_ratio"]

        self.assertAlmostEqual(ratio, len(zlib.compress(text, 1)) / len(text), places=12)
        self.assertLess(ratio, 0.6)  # a pass that fed the wrong bytes (or none) would not compress like this

    def test_compression_ratio_of_a_repetitive_formula_is_far_below_one(self):
        clauses = [[1, 2, 3]] * 2000

        self.assertLess(cnf_features(instance(clauses))["cnf_compression_ratio"], 0.05)


def reference_closure(literals, edges):
    reach = {lit: {lit} for lit in literals}
    changed = True
    while changed:
        changed = False
        for a, b in edges:
            new = reach[b] - reach[a]
            if new:
                reach[a] |= new
                changed = True
    return reach


def reference_structure(clauses):
    """Components, unit propagation and implication classes by the plainest method that works."""

    variables = sorted({abs(lit) for clause in clauses for lit in clause})
    groups = [{abs(lit) for lit in clause} for clause in clauses if clause]
    merged = True
    while merged:
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                if groups[i] & groups[j]:
                    groups[i] |= groups.pop(j)
                    merged = True
                    break
            if merged:
                break

    value = {}
    conflict = any(not clause for clause in clauses)
    progress = True
    while progress and not conflict:
        progress = False
        for clause in clauses:
            if any(value.get(abs(lit)) == (lit > 0) for lit in clause):
                continue
            open_lits = {lit for lit in clause if abs(lit) not in value}
            if not open_lits:
                conflict = True
                break
            if len(open_lits) == 1:
                (lit,) = open_lits
                value[abs(lit)] = lit > 0
                progress = True

    literals = [v * s for v in variables for s in (1, -1)]
    edges = []
    for clause in clauses:
        distinct = set(clause)
        if len(distinct) == 2:
            a, b = distinct
            edges += [(-a, b), (-b, a)]
    reach = reference_closure(literals, edges)
    classes = set()
    for lit in literals:
        cls = frozenset(m for m in literals if m in reach[lit] and lit in reach[m])
        if len(cls) >= 2:
            classes.add(min(cls, frozenset(-m for m in cls), key=sorted))
    equivalent = set()
    for lit in literals:
        cls = frozenset(m for m in literals if m in reach[lit] and lit in reach[m])
        if len({abs(m) for m in cls}) >= 2:
            equivalent |= {abs(m) for m in cls}

    return {
        "cnf_components": len(groups),
        "cnf_largest_component_share": max(map(len, groups)) / len(variables) if groups else None,
        "cnf_root_units": None if conflict else len(value),
        "cnf_root_conflict": conflict,
        "cnf_implication_sccs": len(classes),
        "cnf_equivalent_variables": len(equivalent),
    }


class Cnf2AgainstReferenceTests(unittest.TestCase):
    def random_formula(self, rng, variables, binary_heavy):
        clauses = []
        for _ in range(rng.randint(0, 12)):
            length = rng.choice((2, 2, 2, 3, 1)) if binary_heavy else rng.choice((0, 1, 2, 3, 3, 4))
            if length == 0 and rng.random() < 0.8:
                length = 2
            clauses.append([rng.choice((-1, 1)) * rng.randint(1, variables) for _ in range(length)])
        return clauses

    def test_structure_fields_match_a_brute_force_reference_on_random_formulas(self):
        rng = random.Random(2024)
        for trial in range(600):
            clauses = self.random_formula(rng, rng.randint(1, 6), binary_heavy=trial % 2 == 0)
            result = cnf_features(instance(clauses))
            expected = reference_structure(clauses)
            for key, value in expected.items():
                if isinstance(value, float):
                    self.assertAlmostEqual(result[key], value, msg=f"{key} of {clauses}")
                else:
                    self.assertEqual(result[key], value, f"{key} of {clauses}")

    def test_structure_fields_do_not_depend_on_clause_or_literal_order(self):
        rng = random.Random(11)
        for trial in range(300):
            clauses = self.random_formula(rng, rng.randint(1, 6), binary_heavy=trial % 2 == 0)
            shuffled = [rng.sample(clause, len(clause)) for clause in clauses]
            rng.shuffle(shuffled)

            first, second = cnf_features(instance(clauses)), cnf_features(instance(shuffled))

            for key in KEYS:
                if key == "cnf_seconds":
                    continue
                if isinstance(first[key], float):  # a float sum may differ in the last digit with the order
                    self.assertAlmostEqual(first[key], second[key], msg=f"{key} of {clauses}")
                else:
                    self.assertEqual(first[key], second[key], f"{key} of {clauses}")


class FailureTests(unittest.TestCase):
    def test_a_failure_is_reported_in_error_and_every_other_field_is_null(self):
        subject = instance([[1, -2], [2]])
        before = copy.deepcopy(subject.clauses)
        events = []

        with mock.patch("sat_core.cnf_features.canonical_dimacs_lines", side_effect=MemoryError("no room")):
            result = cnf_features(subject, event_callback=events.append)

        self.assertEqual(result["error"], "MemoryError: no room")
        self.assertEqual(result["version"], 1)
        self.assertEqual(list(result), ["version", *KEYS, "error"])
        self.assertEqual({key: value for key, value in result.items() if key not in ("version", "error")}, dict.fromkeys(KEYS))
        self.assertEqual(subject.clauses, before)
        logs = [event for event in events if event.type == EVENT_LOG]
        self.assertEqual(len(logs), 1)
        self.assertIn("MemoryError: no room", logs[0].message)

    def test_an_ordinary_bug_is_caught_too(self):
        with mock.patch("sat_core.cnf_features.canonical_dimacs_lines", side_effect=ValueError("bug")):
            result = cnf_features(instance([[1]]))

        self.assertEqual(result["error"], "ValueError: bug")
        self.assertIsNone(result["cnf_sha256"])

    def test_nothing_is_logged_on_success(self):
        events = []

        cnf_features(instance([[1]]), event_callback=events.append)

        self.assertEqual(events, [])

    def test_a_failing_log_callback_does_not_escape(self):
        def broken(event):
            raise BrokenPipeError("pipe closed")

        with mock.patch("sat_core.cnf_features.canonical_dimacs_lines", side_effect=MemoryError("no room")):
            result = cnf_features(instance([[1]]), event_callback=broken)

        self.assertEqual(result["error"], "MemoryError: no room")


class StoppingTests(unittest.TestCase):
    def test_a_run_timeout_that_has_run_out_is_not_a_stop(self):
        # Feature time never counts against a run's timeout (MUST 7).
        result = cnf_features(instance([[1, 2]]), RunToken(timeout_seconds=0))

        self.assertIsNone(result["error"])
        self.assertIsNotNone(result["cnf_sha256"])

    def test_cancel_before_the_start_returns_early_without_values(self):
        token = RunToken()
        token.cancel()

        with mock.patch("sat_core.cnf_features.canonical_dimacs_lines") as canonical:
            result = cnf_features(instance([[1, 2], [-1]]), token)

        canonical.assert_not_called()
        self.assertTrue(result["error"])
        self.assertEqual(result["version"], 1)
        self.assertEqual({key: value for key, value in result.items() if key not in ("version", "error")}, dict.fromkeys(KEYS))

    def test_cancel_between_any_two_passes_ends_the_function_early(self):
        subject = instance([[1, 2], [-1, 2], [3]])
        full = CountdownToken(cancel_on_check=10**9)
        self.assertIsNone(cnf_features(subject, full)["error"])
        passes = full.checks
        self.assertGreaterEqual(passes, 3)

        for cancel_on in range(1, passes + 1):
            result = cnf_features(subject, CountdownToken(cancel_on))
            self.assertTrue(result["error"], cancel_on)
            self.assertIsNone(result["cnf_sha256"], cancel_on)

    def test_a_skip_is_not_a_stop_here(self):
        # A skipped case still needs its hash (plan: "Skip during the computation").
        token = RunToken()
        token.skip()

        self.assertIsNone(cnf_features(instance([[1]]), token)["error"])


if __name__ == "__main__":
    unittest.main()
