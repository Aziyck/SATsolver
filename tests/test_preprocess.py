"""The steps that make a formula smaller before the search (solvers/preprocess.py).

The comparison with brute force, and the one between CPython and PyPy, are in
test_solver_agreement.py, which CI also runs under PyPy.
"""

import ast
from functools import partial
from pathlib import Path
import random
import time
import unittest
from unittest import mock

from sat_core.runtime import CancellationError, RunToken, collector_skips_formula
from sat_core.verify import check_assignment
from solvers import preprocess
from solvers.formula import CHECK_EVERY_ITEMS, normalise_formula
from solvers.preprocess import simplify
from test_stop_during_setup import LONGEST_SHARE, ProbeToken, big_formula, least_of_three


def basic(clauses, cancel_token=None):
    return simplify(clauses, probing=False, elimination=False, cancel_token=cancel_token)


def chain(length):
    """1 is forced, and each value forces the next one; the last clause of the list is used first."""
    return [[-var, var + 1] for var in range(length - 1, 0, -1)] + [[1]]


def in_every_clause(lit, clauses):
    """1 is forced; with lit = 1 it satisfies every clause, with -1 it makes a literal false in each."""
    return [[lit, *clause] for clause in big_formula(clauses)[:-2]] + [[1]]


def many_variables(clauses):
    """Far more variables than clauses; no value satisfies or shortens more than a few of them."""
    return big_formula(clauses, variables=30 * clauses)[:-2]


def long_clauses(literals):
    """Few clauses with 1,000 literals each; variable 1 is in all of them, and has one sign."""
    rng = random.Random(3)
    return [[1, *(rng.choice((-1, 1)) * var for var in rng.sample(range(2, 5_000), 999))] for _ in range(literals // 1_000)]


class NoIteration(set):
    """A set that answers `in`, but has no order to give."""

    def __iter__(self):
        raise AssertionError("the order of a set differs between CPython and PyPy")

    pop = __iter__


class BasicStepTests(unittest.TestCase):
    def test_a_forced_value_shortens_a_clause_and_forces_the_next(self):
        # 3 and 4 keep both signs, so no pure literal helps.
        rest = [[3, 4], [-3, -4], [3, -4, -2]]
        simplified = basic([[1], [-1, 2], *rest])
        self.assertEqual(simplified.clauses, [[3, 4], [-3, -4], [3, -4]])
        self.assertIsNone(simplified.status)
        self.assertEqual(simplified.restore({3: True, 4: False}), {1: True, 2: True, 3: True, 4: False})

    def test_a_variable_with_one_sign_gets_it_and_its_clauses_go(self):
        core = [[2, 3], [-2, -3]]
        for pure in (5, -5):
            with self.subTest(pure=pure):
                simplified = basic([[pure, 2], *core, [-3, pure]])
                self.assertEqual(simplified.clauses, core)
                self.assertEqual(simplified.restore({2: True, 3: False}), {2: True, 3: False, 5: pure > 0})

    def test_a_clause_that_goes_can_leave_another_variable_with_one_sign(self):
        # 5 is pure; without its clause, -6 is gone and 6 is pure.
        core = [[2, 3], [-2, -3]]
        self.assertEqual(basic([[5, -6], [6, 2, 3], *core]).clauses, core)

    def test_the_values_run_to_the_end_of_a_long_chain(self):
        simplified = basic(chain(5_000))
        self.assertEqual(simplified.status, "SAT")
        self.assertEqual(simplified.restore({}), {var: True for var in range(1, 5_001)})

    def test_a_formula_that_the_step_decides(self):
        cases = {
            "no clauses": ([], "SAT", {}),
            "an empty clause": ([[1, 2], []], "UNSAT", None),
            "both signs forced": ([[1], [-1]], "UNSAT", None),
            "a conflict after propagation": ([[1], [-1, 2], [-1, -2]], "UNSAT", None),
            "a repeated literal is a unit": ([[4, 4], [-4, -4]], "UNSAT", None),
            "only a tautology": ([[7, -7]], "SAT", {7: True}),
            "only units": ([[3], [-1]], "SAT", {1: False, 3: True}),
        }
        for name, (clauses, status, model) in cases.items():
            with self.subTest(name):
                simplified = basic(clauses)
                self.assertEqual(simplified.status, status)
                # What is left always says the same as the original.
                self.assertEqual(simplified.clauses, [] if status == "SAT" else [[]])
                if model is not None:
                    self.assertEqual(simplified.restore({}), model)

    def test_a_variable_that_only_lost_its_clauses_still_gets_a_value(self):
        # 1 satisfies the clauses of 8 before 8 gets a value; 9 occurs in a tautology only.
        clauses = [[1], [1, 8], [1, -8], [9, -9], [2, 3], [-2, -3]]
        model = basic(clauses).restore({2: True, 3: False})
        self.assertEqual(set(model), {1, 2, 3, 8, 9})
        self.assertTrue(check_assignment(clauses, model))

    def test_numbers_stay_and_the_input_is_not_changed(self):
        clauses = [[10203], [-10203, 90909, 5], [-90909, -5], [2_000_000_000, -2_000_000_000]]
        before = [list(clause) for clause in clauses]
        simplified = basic(clauses)
        self.assertEqual(simplified.clauses, [[90909, 5], [-90909, -5]])
        self.assertEqual(clauses, before)

    def test_restore_leaves_the_model_of_the_solver_unchanged(self):
        model = {2: True, 3: False}
        basic([[1], [2, 3], [-2, -3]]).restore(model)
        self.assertEqual(model, {2: True, 3: False})

    def test_the_step_counts_what_it_removed(self):
        # Gone: variables 1, 8 and 9, the unit, the clause of 1 and the tautology.
        step = basic([[1], [1, 8], [9, -9], [-1, 2, 3], [-2, -3]]).steps["basic"]
        self.assertEqual((step["variables"], step["clauses"]), (3, 3))
        self.assertGreaterEqual(step["seconds"], 0)

    def test_a_conflict_removes_nothing(self):
        step = basic([[1], [-1], [2, 3], [-2, -3]]).steps["basic"]
        self.assertEqual((step["variables"], step["clauses"]), (0, 0))


class WorkLimitTests(unittest.TestCase):
    def test_at_any_limit_the_formula_is_valid(self):
        clauses = [*chain(12), [-12, 101, 102], [-101, -102]]
        sizes = set()
        for limit in range(200):
            with self.subTest(limit=limit), mock.patch.object(preprocess, "BASIC_WORK_LIMIT", limit):
                simplified = basic(clauses)
                sizes.add(len(simplified.clauses))
                self.assertIsNone(simplified.status)
                left = {abs(lit) for clause in simplified.clauses for lit in clause}
                self.assertTrue(left.isdisjoint(map(abs, simplified.removed)))
                # The chain forces each value that is left, so this is the only model with 101 true.
                model = {var: True for var in left} | {102: False}
                self.assertTrue(check_assignment(simplified.clauses, model))
                self.assertTrue(check_assignment(clauses, simplified.restore(model)))
        # Some limits stop in the middle, and the largest ones do not stop the step.
        self.assertGreater(len(sizes), 3)
        self.assertEqual(min(sizes), 2)

    def test_a_conflict_among_the_values_not_worked_on_yet_is_unsat(self):
        with mock.patch.object(preprocess, "BASIC_WORK_LIMIT", 0):
            simplified = basic([[1], [2], [-1, -2]])
        # No values either: a formula without a model gives none.
        self.assertEqual((simplified.status, simplified.clauses, simplified.removed), ("UNSAT", [[]], []))

    def test_reading_the_formula_does_not_use_up_the_limit(self):
        # 1,000 clauses take 6,000 to clean and list; the values that 1 forces take 5 to 6 each.
        with mock.patch.object(preprocess, "BASIC_WORK_LIMIT", 3_000):
            self.assertLess(len(basic([*chain(1_000), [-1_000, 1_001], [-1_001, 1_000]]).clauses), 700)


class OrderTests(unittest.TestCase):
    def test_no_step_reads_the_order_of_a_set(self):
        # Each set of the module is made with set(), so that the patch below reaches all of them.
        tree = ast.parse(Path(preprocess.__file__).read_text(encoding="utf-8"))
        self.assertEqual([node.lineno for node in ast.walk(tree) if isinstance(node, (ast.Set, ast.SetComp))], [])
        rng = random.Random(5)
        with mock.patch.object(preprocess, "set", NoIteration, create=True):
            for _ in range(100):
                basic([[rng.choice((-1, 1)) * rng.randint(1, 12) for _ in range(rng.randint(1, 3))] for _ in range(15)])


class StopTests(unittest.TestCase):
    # In each shape another pass is the long one.
    SHAPES = {
        "chain": chain,
        "false": partial(in_every_clause, -1),
        "true": partial(in_every_clause, 1),
        "many variables": many_variables,
        "long clauses": lambda size: long_clauses(10 * size),
    }

    def test_a_stop_at_any_question_ends_it_at_once(self):
        for name, shape in self.SHAPES.items():
            formula = shape(CHECK_EVERY_ITEMS)
            # A clause that is dropped as a tautology never reaches the step.
            self.assertGreater(len(normalise_formula(formula)[0]), 0.9 * len(formula), name)
            counting = ProbeToken()
            basic(formula, counting)
            questions = len(counting.asked_at)
            self.assertGreater(questions, 4, name)
            for stop_at in range(1, questions + 1):
                with self.subTest(shape=name, stop_at=stop_at):
                    token = ProbeToken(stop_at)
                    with self.assertRaises(CancellationError):
                        basic(formula, token)
                    self.assertEqual(len(token.asked_at), stop_at)

    def test_it_does_not_go_long_without_asking(self):
        def longest_share(formula):
            token = ProbeToken()
            # As in run_solver: else the longest gap is one collection of all objects of the test run.
            with collector_skips_formula():
                basic(formula, token)
                asked = [*token.asked_at, time.perf_counter()]
            return max(later - earlier for earlier, later in zip(asked, asked[1:])) / (asked[-1] - asked[0])

        for name, shape in self.SHAPES.items():
            with self.subTest(shape=name):
                self.assertLess(least_of_three(LONGEST_SHARE, longest_share, shape(100_000)), LONGEST_SHARE)

    def test_every_pass_asks_once_per_block(self):
        # Counted, because a pass that no longer asks can be short next to the run (review of #900).
        size = 20 * CHECK_EVERY_ITEMS
        long = [[(-1) ** (row + column) * (column + 1) for column in range(40)] for row in range(2 * CHECK_EVERY_ITEMS)]
        pairs = [[sign * var, sign * (var + 1)] for var in range(1, size, 2) for sign in (1, -1)]
        cases = [
            # Nothing changes: the clauses are read to clean, list and count them, and each literal and variable once.
            ("long clauses", long, long, 3 * 41 * len(long) + 3 * 40),
            ("many variables", pairs, pairs, 3 * 3 * len(pairs) + 3 * size),
            # Three reads of a clause (clean, list, rebuild), then two visits of it. Forced values come from
            # one end and pure literals from the other: all clauses are read once more, half of them twice.
            ("chain", chain(size), [], (3 * 3 + 2 + 2 + 1) * size + 3 * size),
        ]
        for name, formula, left, steps in cases:
            with self.subTest(name):
                token = ProbeToken()
                self.assertEqual(basic(formula, token).clauses, left)
                longest = max(map(len, formula)) + 1  # a check can come this late
                self.assertGreaterEqual(len(token.asked_at), steps // (CHECK_EVERY_ITEMS + longest) - 5)

    def test_a_time_limit_that_is_over_ends_it(self):
        for clauses in ([[1]], []):
            with self.subTest(clauses=clauses), self.assertRaises(CancellationError):
                basic(clauses, RunToken(timeout_seconds=0))


if __name__ == "__main__":
    unittest.main()
