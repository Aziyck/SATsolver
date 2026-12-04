"""CNF-1: the catalogue, the canonical hash and the size, length and polarity features."""

import copy
import hashlib
import math
import random
import unittest
from unittest import mock

from sat_core.cnf_features import CNF_FEATURE_SPECS, CNF_FEATURES_VERSION, cnf_features
from sat_core.dimacs import canonical_dimacs
from sat_core.models import ProblemInstance
from sat_core.runtime import EVENT_LOG, RunToken

KEYS = [spec.key for spec in CNF_FEATURE_SPECS]
NULL = None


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
        # Every field this task computes is named in the expectation, so none goes unchecked.
        self.assertEqual(set(expected), set(KEYS) - {"cnf_sha256", "cnf_seconds"})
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
