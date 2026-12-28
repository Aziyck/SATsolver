"""The steps that make a formula smaller before the search (solvers/preprocess.py).

The comparison with brute force, and the one between CPython and PyPy, are in
test_solver_agreement.py, which CI also runs under PyPy.
"""

import ast
from functools import partial
import itertools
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


def probed(clauses, cancel_token=None):
    return simplify(clauses, probing=True, elimination=False, cancel_token=cancel_token)


def eliminated(clauses, cancel_token=None):
    return simplify(clauses, probing=False, elimination=True, cancel_token=cancel_token)


def core(first):
    """
    28 clauses over seven variables that no step can make smaller. The variables are the points of the Fano
    plane, and each of its seven lines has four clauses, with an even number of minus signs. Two lines share
    one point only, so each variable has 24 combinations for its 12 clauses. All True is a model.
    """
    lines = [[first + (point + step) % 7 for step in (0, 1, 3)] for point in range(7)]
    return [clause for x, y, z in lines for clause in ([x, y, z], [x, -y, -z], [-x, y, -z], [-x, -y, z])]


def one_per_round(length):
    """
    Each of the variables 1 to length can go only after the next one has gone, so each round
    removes one. The core of 1001 holds their other literals.
    """
    return [
        clause
        for var in range(1, length + 1)
        for clause in ([-var, -1001, -1002], *([var + 1, -var, x] for x in (1001, 1002, 1003) if var < length))
    ] + [[1, 1001, 1004], [1, 1002, 1004], [1, 1003, 1004], *core(1001)]


def in_long_clauses(variables):
    """
    Each variable is in both long clauses and in three short ones. It has 6 combinations and 5 clauses,
    so it stays until the work limit, and each try reads the long clauses.
    """
    long = [[*range(1, variables + 1), last] for last in (1_000_001, 1_000_002)]
    pairs = itertools.combinations((1_000_003, 1_000_004, 1_000_005), 2)
    return long + [[-var, *pair] for pair in pairs for var in range(1, variables + 1)] + core(1_000_001)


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


def probes(clauses):
    """Trying 1 visits every clause of three literals and forces a third of the variables; no value fails."""
    return [[-1, 3 * k + 2] for k in range(clauses)] + [
        clause
        for k in range(clauses)
        for clause in ([-(3 * k + 2), 3 * k + 3, 3 * k + 4], [3 * k + 2, -(3 * k + 3), -(3 * k + 4)], [1, 3 * k + 3, -(3 * k + 4)])
    ]


def forced_by(clauses, values):
    """`values` and all that follows from them, or None for a conflict. As simple and slow as it can be."""
    true, size = set(values), -1
    while len(true) > size:
        size = len(true)
        for clause in clauses:
            if true.isdisjoint(clause):
                left = [lit for lit in clause if -lit not in true]
                if not left:
                    return None
                if len(left) == 1:
                    true.add(left[0])
    return true


def values_by_probing(clauses):
    """What Probing has to find: until no value leads to a conflict. None when the formula has one itself."""
    literals = sorted({sign * lit for clause in clauses for lit in clause for sign in (1, -1)})
    found, size = set(), -1
    while len(found) > size:
        size = len(found)
        for lit in literals:
            if lit not in found and -lit not in found and forced_by(clauses, found | {lit}) is None:
                found = forced_by(clauses, found | {-lit})
                if found is None:
                    return None
    return found


def combinations(clauses, var):
    """All combinations of the clauses with var and those with -var, as sets, without tautologies."""
    with_var, without = ([set(clause) - {lit} for clause in clauses if lit in clause] for lit in (var, -var))
    both = [one | other for one in with_var for other in without]
    return [clause for clause in both if not any(-lit in clause for lit in clause)]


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


class ProbingStepTests(unittest.TestCase):
    # Each variable has both signs and no clause has one literal: Basic can do nothing.
    REST = [[5, 6], [-5, -6]]

    def test_a_value_that_leads_to_a_conflict_gets_its_opposite(self):
        for a in (1, -1):
            with self.subTest(a=a):
                clauses = [[-a, 2], [-a, -2], [a, 5, 6], *self.REST]
                self.assertEqual(basic(clauses).clauses, clauses)
                simplified = probed(clauses)
                self.assertEqual(simplified.clauses, [[5, 6], [5, 6], [-5, -6]])
                self.assertIsNone(simplified.status)
                model = simplified.restore({5: True, 6: False})
                self.assertIs(model[1], a < 0)
                self.assertEqual(set(model), {1, 2, 5, 6})
                self.assertTrue(check_assignment(clauses, model))

    def test_a_conflict_in_a_long_clause_counts_too(self):
        clauses = [[-1, 2], [-1, 3], [-2, -3, 4], [-3, -2, -4], [1, 5, 6], *self.REST]
        self.assertEqual(basic(clauses).clauses, clauses)
        simplified = probed(clauses)
        self.assertIs(simplified.restore({})[1], False)
        self.assertEqual(simplified.clauses, [[5, 6], [5, 6], [-5, -6]])

    def test_what_the_new_value_forces_is_applied_too(self):
        # 1 fails, so 3 has to be true, and then 5 is: only the clauses of 7 and 8 stay.
        clauses = [[-1, 2], [-1, -2], [1, 3], [-3, 5], [-3, -5, 7, 8], [-7, -8], [-5, 3, 1]]
        self.assertEqual(basic(clauses).clauses, clauses)
        simplified = probed(clauses)
        self.assertEqual(simplified.clauses, [[7, 8], [-7, -8]])
        self.assertEqual(simplified.restore({7: True, 8: False}), {1: False, 2: True, 3: True, 5: True, 7: True, 8: False})

    def test_basic_goes_on_after_it(self):
        # Without the clauses of 1, the variable 7 has one sign, and then 8 has.
        clauses = [[-1, 2], [-1, -2], [-1, -7, 5], [7, 8, 5], [-8, 5, 6], [1, -8, 7, 6], *self.REST]
        self.assertEqual(basic(clauses).clauses, clauses)
        simplified = probed(clauses)
        self.assertEqual(simplified.clauses, self.REST)
        self.assertEqual([simplified.steps[name]["variables"] for name in ("basic", "probing")], [2, 2])

    def test_a_value_that_was_harmless_is_tried_again_after_a_find(self):
        # 1 and 2 lead to no conflict until 9, a later try, is known to be false.
        clauses = [[-1, 2], [-2, 9, 3], [-2, 9, -3], [-9, 4], [-9, -4], [9, 1, 5, 6], *self.REST]
        self.assertEqual(basic(clauses).clauses, clauses)
        simplified = probed(clauses)
        self.assertEqual(simplified.clauses, [[5, 6], [5, 6], [-5, -6]])
        self.assertEqual({lit for lit in simplified.removed if abs(lit) in (1, 9)}, {-1, -9})

    def test_a_formula_where_both_values_lead_to_a_conflict_is_unsat(self):
        clauses = [[1, 2], [1, -2], [-1, 2], [-1, -2]]
        self.assertIsNone(basic(clauses).status)
        simplified = probed([[9], *clauses])
        self.assertEqual((simplified.status, simplified.clauses, simplified.removed), ("UNSAT", [[]], []))
        self.assertEqual((simplified.steps["probing"]["variables"], simplified.steps["probing"]["clauses"]), (0, 0))

    def test_it_can_decide_sat(self):
        simplified = probed([[-1, 2], [-1, -2], [1, 3], [1, -3, 4], [-4, 3]])
        self.assertEqual((simplified.status, simplified.clauses), ("SAT", []))
        self.assertEqual(simplified.restore({}), {1: False, 2: True, 3: True, 4: True})

    def test_it_finds_exactly_the_values_of_the_definition(self):
        rng = random.Random(902)
        found = conflicts = 0
        for case in range(600):
            variables = rng.randint(8, 30)
            clauses = [
                [rng.choice((-1, 1)) * var for var in rng.sample(range(1, variables + 1), rng.choice((2, 2, 3, 3, 4)))]
                for _ in range(int(variables * rng.uniform(1.4, 3)))
            ]
            left = basic(clauses)
            if left.status is not None:
                continue
            with self.subTest(case=case):
                values = values_by_probing(left.clauses)
                simplified = probed(clauses)
                if values is None:
                    conflicts += 1
                    self.assertEqual(simplified.status, "UNSAT")
                    continue
                found += bool(values)
                self.assertEqual(simplified.clauses, basic(left.clauses + [[lit] for lit in sorted(values)]).clauses)
                self.assertEqual(set(simplified.removed[len(left.removed) :][: len(values)]), values)
        self.assertGreater(min(found, conflicts), 40, (found, conflicts))

    def test_numbers_stay_and_the_input_is_not_changed(self):
        clauses = [[-10203, 2], [-10203, 2_000_000_000], [-2, -2_000_000_000, 7], [-7, -2, -2_000_000_000], [10203, 5, 6], *self.REST]
        before = [list(clause) for clause in clauses]
        self.assertEqual(probed(clauses).clauses, [[5, 6], [5, 6], [-5, -6]])
        self.assertEqual(clauses, before)

    def test_a_formula_with_nothing_to_find_stays_as_it_is(self):
        # The tries change the order of the literals in the copies of its long clauses.
        clauses = probes(5)
        simplified = probed(clauses)
        self.assertEqual((simplified.clauses, simplified.removed), (clauses, []))

    def test_each_step_counts_what_it_removed(self):
        # Basic: 9 and its two clauses. Probing: 1, 2 (only in clauses of 1) and the two clauses.
        steps = probed([[9], [9, 1], [-1, 2], [-1, -2], [1, 5, 6], *self.REST]).steps
        self.assertEqual({name: (step["variables"], step["clauses"]) for name, step in steps.items()}, {"basic": (1, 2), "probing": (2, 2)})
        self.assertGreater(steps["probing"]["seconds"], 0)
        self.assertGreater(steps["basic"]["seconds"], 0)

    def test_the_steps_name_probing_only_when_it_is_on(self):
        for clauses in ([[1]], self.REST, [[]]):
            with self.subTest(clauses=clauses):
                self.assertEqual(list(basic(clauses).steps), ["basic"])
                self.assertEqual(list(probed(clauses).steps), ["basic", "probing"])


class EliminationStepTests(unittest.TestCase):
    REST = core(5) + core(12)

    def test_the_rest_of_these_tests_stays_as_it_is(self):
        for step in (basic, probed, eliminated):
            self.assertEqual(step(self.REST).clauses, self.REST)
        self.assertEqual(eliminated(self.REST).removed, [])

    def test_the_clauses_of_a_variable_become_their_combinations(self):
        # The example of the issue, with a = 1, b = 5 and c = 12.
        for a in (1, -1):
            with self.subTest(a=a):
                clauses = [[a, 5], [-a, 12], *self.REST]
                self.assertEqual(probed(clauses).clauses, clauses)
                simplified = eliminated(clauses)
                self.assertEqual(simplified.clauses, [*self.REST, [5, 12] if a > 0 else [12, 5]])
                self.assertIsNone(simplified.status)
                for b, c in ((True, False), (False, True)):
                    # The clause that b or c leaves open needs a.
                    model = dict.fromkeys(range(5, 19), True) | {5: b, 12: c}
                    restored = simplified.restore(model)
                    self.assertEqual(restored, model | {1: (a > 0) is c})
                    self.assertTrue(check_assignment(clauses[:2], restored))

    def test_a_combination_that_is_always_true_is_left_out(self):
        # 1 has three clauses per sign, and 5 of the 9 combinations are always true.
        clauses = [[1, 5, 12], [1, -5, 13], [1, 6, -12], [-1, -5, 12], [-1, 5, 14], [-1, -6, -12], *self.REST]
        self.assertEqual([sorted(clause) for clause in combinations(clauses, 1)], [[5, 12, 14], [-5, 12, 13], [-12, -6, -5, 13], [-12, 5, 6, 14]])
        self.assertNotIn(1, {abs(lit) for clause in eliminated(clauses).clauses for lit in clause})

    def test_a_variable_goes_only_when_that_does_not_make_more_clauses(self):
        # 2 x 2 combinations for 4 clauses; with 2 x 3 there would be 6 for 5.
        four = [[1, 5], [1, 6], [-1, 12], [-1, 13]]
        simplified = eliminated([*four, *self.REST])
        self.assertEqual(simplified.clauses[len(self.REST) :], [[5, 12], [5, 13], [6, 12], [6, 13]])
        five = [*four, [-1, 14], *self.REST]
        self.assertEqual(eliminated(five).clauses, five)

    def test_a_clause_that_contains_a_smaller_one_goes(self):
        # Also the same clause again, with its literals in another order.
        extra = [[8, 5, 12], [5, 13, 12, 6], [12, 5], [5, 12], [-5, 12, 7, 14], [7, -5, 12]]
        simplified = eliminated([*extra, *self.REST])
        self.assertEqual(simplified.clauses, [[12, 5], [7, -5, 12], *self.REST])
        self.assertEqual((simplified.steps["elimination"]["variables"], simplified.steps["elimination"]["clauses"]), (0, 4))
        self.assertEqual(probed([*extra, *self.REST]).clauses, [*extra, *self.REST])

    def test_a_variable_gets_another_try_when_others_go(self):
        clauses = one_per_round(20)
        self.assertEqual(probed(clauses).clauses, clauses)
        simplified = eliminated(clauses)
        self.assertEqual({abs(lit) for clause in simplified.clauses for lit in clause}, set(range(1001, 1008)))
        self.assertTrue(check_assignment(clauses, simplified.restore(dict.fromkeys(range(1001, 1008), True))))

    def test_it_can_decide_the_formula(self):
        xor = [[1, 2, 3], [1, -2, -3], [-1, 2, -3], [-1, -2, 3]]
        self.assertIsNone(probed([*xor, *([-lit for lit in clause] for clause in xor)]).status)
        simplified = eliminated([*xor, *([-lit for lit in clause] for clause in xor)])
        self.assertEqual((simplified.status, simplified.clauses, simplified.removed), ("UNSAT", [[]], []))
        self.assertEqual((simplified.steps["elimination"]["variables"], simplified.steps["elimination"]["clauses"]), (0, 0))
        simplified = eliminated(xor)
        self.assertEqual((simplified.status, simplified.clauses), ("SAT", []))
        self.assertTrue(check_assignment(xor, simplified.restore({})))

    def test_a_combination_can_be_a_forced_value(self):
        # 1 and 2 leave (5), and then 5 and all its clauses go.
        clauses = [[1, 2, 5], [1, -2, 5], [-1, 2, 5], [-1, -2, 5], *self.REST]
        simplified = eliminated(clauses)
        self.assertNotIn(5, {abs(lit) for clause in simplified.clauses for lit in clause})
        model = simplified.restore({abs(lit): True for clause in simplified.clauses for lit in clause})
        self.assertIs(model[5], True)
        self.assertTrue(check_assignment(clauses, model))
        # At its limit it can leave that to Basic.
        forced = set()
        for limit in range(1_200):
            with mock.patch.object(preprocess, "ELIMINATION_WORK_LIMIT", limit):
                simplified = eliminated(clauses)
            forced.add(5 in simplified.removed)
            self.assertGreater(min(map(len, simplified.clauses)), 1)
        self.assertEqual(forced, {False, True})

    def test_it_stops_only_when_nothing_is_left_to_do(self):
        """Against the definition: no variable that is left can go, and no clause contains another."""
        rng = random.Random(903)
        gone = left_over = 0
        for case in range(400):
            variables = rng.randint(8, 25)
            clauses = [
                [rng.choice((-1, 1)) * var for var in rng.sample(range(1, variables + 1), rng.choice((2, 3, 3, 3, 4)))]
                for _ in range(int(variables * rng.uniform(3, 7)))
            ]
            simplified = eliminated(clauses)
            if simplified.status is not None:
                continue
            gone += simplified.steps["elimination"]["variables"] > 0
            left_over += 1
            with self.subTest(case=case):
                left = simplified.clauses
                self.assertLessEqual(len(left), len(basic(clauses).clauses))
                for var in sorted({abs(lit) for clause in left for lit in clause}):
                    self.assertGreater(len(combinations(left, var)), sum(var in map(abs, clause) for clause in left), var)
                for one, other in itertools.permutations(map(set, left), 2):
                    self.assertFalse(one <= other, (one, other))
        self.assertGreater(min(gone, left_over), 100, (gone, left_over))

    def test_numbers_stay_and_the_input_is_not_changed(self):
        clauses = [[10203, 5], [-10203, 2_000_000_000], [-2_000_000_000, 12], *self.REST]
        before = [list(clause) for clause in clauses]
        simplified = eliminated(clauses)
        self.assertEqual(simplified.clauses, [*self.REST, [5, 12]])
        self.assertEqual(clauses, before)
        self.assertEqual(simplified.variables, [*range(5, 19), 10203, 2_000_000_000])

    def test_each_step_counts_what_it_removed(self):
        # Basic: 30 and its two clauses. Probing: 1, 2 and two clauses. Elimination: 3, 4, and one clause for each.
        clauses = [[30], [30, 1], [-1, 2], [-1, -2], [1, 3, 5], [-3, 12, 4], [-4, 13], *self.REST]
        for probing, expected in ((False, {"basic": (1, 2), "elimination": (4, 4)}), (True, {"basic": (1, 2), "probing": (2, 2), "elimination": (2, 2)})):
            with self.subTest(probing=probing):
                simplified = simplify(clauses, probing=probing, elimination=True)
                steps = simplified.steps
                self.assertEqual({name: (step["variables"], step["clauses"]) for name, step in steps.items()}, expected)
                self.assertEqual(list(steps), list(expected))
                self.assertGreater(steps["elimination"]["seconds"], 0)
                self.assertEqual(simplified.clauses, [*self.REST, [5, 12, 13]])


class WorkLimitTests(unittest.TestCase):
    def test_probing_at_any_limit_leaves_a_valid_formula(self):
        # 1, 11, 21, ... each fail; the last two variables stay.
        clauses = [clause for a in range(1, 60, 10) for clause in ([-a, a + 1], [-a, -a - 1], [a, 101, 102])] + [[-101, -102]]
        sizes = set()
        for limit in range(200):
            with self.subTest(limit=limit), mock.patch.object(preprocess, "PROBING_WORK_LIMIT", limit):
                simplified = probed(clauses)
                sizes.add(len(simplified.clauses))
                self.assertIsNone(simplified.status)
                left = {abs(lit) for clause in simplified.clauses for lit in clause}
                self.assertTrue(left.isdisjoint(map(abs, simplified.removed)))
                model = {var: var % 10 != 1 for var in left} | {101: True, 102: False}
                self.assertTrue(check_assignment(simplified.clauses, model))
                self.assertTrue(check_assignment(clauses, simplified.restore(model)))
        # Some limits stop in the middle, and the largest ones do not stop the step.
        self.assertGreater(len(sizes), 3)
        self.assertEqual(min(sizes), 7)

    def test_the_answer_stays_when_basic_or_probing_stops_in_the_middle(self):
        # At the limit of Basic, clauses with one literal can be left. At the limit of Probing, a try or a find is cut off.
        rng = random.Random(4)
        bits = [dict(enumerate(values, 1)) for values in itertools.product((False, True), repeat=9)]
        limits = [("BASIC_WORK_LIMIT", limit) for limit in (0, 5, 20, 60)] + [("PROBING_WORK_LIMIT", limit) for limit in (0, 5, 15, 30, 60)]
        limits += [("ELIMINATION_WORK_LIMIT", limit) for limit in (0, 50, 100, 200, 400)]
        for (name, limit), elimination in itertools.product(limits, (False, True)):
            if name == "ELIMINATION_WORK_LIMIT" and not elimination:
                continue
            lengths, count = ((1, 2, 2, 3), 14) if name == "BASIC_WORK_LIMIT" else ((2, 2, 3), 22)
            for case in range(60):
                clauses = [[rng.choice((-1, 1)) * var for var in rng.sample(range(1, 10), rng.choice(lengths))] for _ in range(count)]
                with self.subTest(name=name, limit=limit, elimination=elimination, case=case), mock.patch.object(preprocess, name, limit):
                    simplified = simplify(clauses, probing=name != "ELIMINATION_WORK_LIMIT", elimination=elimination)
                    left = next((model for model in bits if check_assignment(simplified.clauses, model)), None)
                    self.assertEqual(left is not None, any(check_assignment(clauses, model) for model in bits))
                    if left is not None:
                        self.assertTrue(check_assignment(clauses, simplified.restore(left)))

    def test_the_answer_and_the_counts_stay_right_when_every_step_stops_early(self):
        rng = random.Random(6)
        bits = [dict(enumerate(values, 1)) for values in itertools.product((False, True), repeat=9)]
        names = ("BASIC_WORK_LIMIT", "PROBING_WORK_LIMIT", "ELIMINATION_WORK_LIMIT")
        seen = {"SAT": 0, "UNSAT": 0, None: 0}
        for case in range(1_500):
            count = rng.randint(12, 45)
            clauses = [[rng.choice((-1, 1)) * rng.randint(1, 9) for _ in range(rng.choice((1, 2, 3, 3, 3, 4)))] for _ in range(count)]
            if case % 2:  # no forced value to start from, so more is left for the later steps
                clauses = [clause for clause in clauses if len(set(clause)) > 1]
            limits = {name: rng.choice((0, 10, 40, 100, 300, 1_000)) for name in names}
            with self.subTest(case=case, limits=limits), mock.patch.multiple(preprocess, **limits):
                simplified = simplify(clauses, probing=True, elimination=True)
                seen[simplified.status] += 1
                left = next((model for model in bits if check_assignment(simplified.clauses, model)), None)
                self.assertEqual(left is not None, any(check_assignment(clauses, model) for model in bits))
                if left is None:
                    continue
                variables = {abs(lit) for clause in simplified.clauses for lit in clause}
                # As a solver answers: only the variables that are left.
                model = simplified.restore({var: left[var] for var in variables})
                self.assertTrue(check_assignment(clauses, model))
                self.assertEqual(set(model), {abs(lit) for clause in clauses for lit in clause})
                # What the steps report adds up to the formula that is left.
                counts = simplified.steps.values()
                self.assertEqual(len(model) - sum(step["variables"] for step in counts), len(variables))
                self.assertEqual(len(clauses) - sum(step["clauses"] for step in counts), len(simplified.clauses))
        self.assertGreater(min(seen.values()), 100, seen)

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


    def test_one_try_cannot_go_far_past_the_limit(self):
        # Trying -1 makes the literals of the long clause false one by one, and each time the clause is read from its start.
        size = CHECK_EVERY_ITEMS
        clauses = [[var, -(var + 1)] for var in range(1, size)] + [list(range(1, size + 1)), [-1, -size, 5], [-2, -3, -4]]
        without, with_probing = ProbeToken(), ProbeToken()
        basic(clauses, without)
        with mock.patch.object(preprocess, "PROBING_WORK_LIMIT", 10 * size):
            probed(clauses, with_probing)
        # The limit, and a few reads of a formula of 4 blocks. Without it, the try alone takes 1,000 blocks.
        self.assertLess(len(with_probing.asked_at) - len(without.asked_at), 40)

    def test_elimination_at_any_limit_leaves_a_valid_formula(self):
        clauses = [clause for a in range(1, 60, 10) for clause in ([a, 101], [-a, a + 1], [-a - 1, 111], [a + 1, 102, 112])]
        clauses += core(101) + core(111)
        counts = []
        for limit in range(1_500):
            with self.subTest(limit=limit), mock.patch.object(preprocess, "ELIMINATION_WORK_LIMIT", limit):
                simplified = eliminated(clauses)
                counts.append(len(simplified.clauses))
                self.assertIsNone(simplified.status)
                model = {abs(lit): True for clause in simplified.clauses for lit in clause}
                self.assertTrue(check_assignment(simplified.clauses, model))
                self.assertTrue(check_assignment(clauses, simplified.restore(model)))
        # The limit goes through each elimination in turn, so none of them makes more clauses.
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertEqual(counts[0], len(clauses))
        self.assertGreater(len(set(counts)), 6)
        self.assertEqual(set(counts[-200:]), {counts[-1]})  # the largest ones do not stop the step

    def test_elimination_cannot_go_far_past_the_limit(self):
        size = 5 * CHECK_EVERY_ITEMS
        many = range(2, size)
        cases = {
            # 1 and -1 have size clauses each, and each combination is always true.
            "tries": [clause for var in many for clause in ([1, 2, -var - 1], [-1, -2, var + 1])],
            # The combinations of 1: size clauses with size literals.
            "literals": [[1, *many], *([-1, size + var] for var in many), *([-size - var, -var] for var in many)],
            # All pairs go in the first round. Each later one has a small formula, and a long list of clauses that are gone.
            "rounds": one_per_round(200) + [[sign * var, sign * (var + 1)] for var in range(10_000, 10_000 + size, 2) for sign in (1, -1)],
        }
        for name, clauses in cases.items():
            without, with_elimination = ProbeToken(), ProbeToken()
            basic(clauses, without)
            with self.subTest(name), mock.patch.object(preprocess, "ELIMINATION_WORK_LIMIT", 40 * size):
                simplified = eliminated(clauses, with_elimination)
                # The limit is 200 blocks, and listing the formula comes before it.
                self.assertLess(len(with_elimination.asked_at) - len(without.asked_at), 300)
                self.assertLess(sum(map(len, simplified.clauses)), 40 * size)

    def test_the_combinations_that_are_made_count_for_the_limit(self):
        # Each of ten variables fits below the limit, and all ten do not: 600 combinations of 600 literals each.
        clauses = [clause for a in range(1, 11) for clause in ([a, *range(100, 700)], *([-a, var] for var in range(1_000, 1_600)))]
        clauses += [[-var, -var - 900] for var in range(100, 700)]
        with mock.patch.object(preprocess, "ELIMINATION_WORK_LIMIT", 400_000):
            simplified = eliminated(clauses)
        self.assertEqual(simplified.steps["elimination"]["variables"], 1)
        self.assertLess(sum(map(len, simplified.clauses)), 400_000)

    def test_the_search_for_larger_clauses_does_not_use_up_the_limit(self):
        # 1 can go. To read all clauses once takes more than the limit.
        rng = random.Random(9)
        clauses = [[1, 2], [-1, 3]] + [[rng.choice((-1, 1)) * var for var in rng.sample(range(2, 500), 5)] for _ in range(10_000)]
        with mock.patch.object(preprocess, "ELIMINATION_WORK_LIMIT", 20_000):
            self.assertEqual(eliminated(clauses).steps["elimination"]["variables"], 1)

    def test_all_that_elimination_reads_counts_for_the_limit(self):
        # Each try reads both long clauses. When that does not count, the token is not asked.
        size = CHECK_EVERY_ITEMS
        clauses = in_long_clauses(size)
        without, with_elimination = ProbeToken(), ProbeToken()
        basic(clauses, without)
        self.assertEqual(eliminated(clauses, with_elimination).clauses, clauses)
        self.assertGreater(len(with_elimination.asked_at) - len(without.asked_at), 2 * size)

    def test_the_variables_that_basic_removed_are_not_tried(self):
        size = 20 * CHECK_EVERY_ITEMS
        clauses = [[var] for var in range(10, size)] + ProbingStepTests.REST
        without, with_probing = ProbeToken(), ProbeToken()
        basic(clauses, without)
        self.assertEqual(probed(clauses, with_probing).clauses, ProbingStepTests.REST)
        # One pass over the variables, to leave them out.
        self.assertLessEqual(len(with_probing.asked_at) - len(without.asked_at), 20)


class OrderTests(unittest.TestCase):
    def test_no_step_reads_the_order_of_a_set(self):
        # Each set of the module is made with set(), so that the patch below reaches all of them.
        tree = ast.parse(Path(preprocess.__file__).read_text(encoding="utf-8"))
        self.assertEqual([node.lineno for node in ast.walk(tree) if isinstance(node, (ast.Set, ast.SetComp))], [])
        rng = random.Random(5)
        with mock.patch.object(preprocess, "set", NoIteration, create=True):
            for _ in range(100):
                probed([[rng.choice((-1, 1)) * rng.randint(1, 12) for _ in range(rng.randint(1, 3))] for _ in range(15)])
            for _ in range(100):  # Basic decides none of these, Probing finds values, and Elimination has work
                clauses = [[rng.choice((-1, 1)) * var for var in rng.sample(range(1, 21), rng.choice((2, 3)))] for _ in range(40)]
                probed(clauses)
                eliminated(clauses)


class StopTests(unittest.TestCase):
    # In each shape another pass is the long one.
    SHAPES = {
        "chain": chain,
        "false": partial(in_every_clause, -1),
        "true": partial(in_every_clause, 1),
        "many variables": many_variables,
        "long clauses": lambda size: long_clauses(10 * size),
    }
    # The same for Probing: a try that goes through many clauses, and many tries.
    PROBING_SHAPES = {
        "one long try": probes,
        "many tries": lambda size: [[sign * var, sign * (var + 1)] for var in range(1, 2 * size, 2) for sign in (1, -1)],
        "long clauses": lambda size: [clause for clause in long_clauses(10 * size) for clause in (clause, [-lit for lit in clause])]
        + [[-1, var] for var in range(2, 2_500)],
    }

    # The same for Elimination: many variables that go, one that reads many clauses, and long clauses to compare.
    ELIMINATION_SHAPES = {
        "many variables": lambda size: [clause for var in range(1, 3 * size, 3) for clause in ([var, var + 1], [-var, var + 2], [-var - 1, -var - 2])],
        "one variable": lambda size: [clause for var in range(3, 3 + round(size**0.5)) for clause in ([1, 2, -var - 1], [-1, -2, var + 1])],
        "long clauses": lambda size: [clause for clause in long_clauses(2 * size) for clause in (clause, [-lit for lit in clause])]
        + [[-1, var] for var in range(2, 2_500)],
    }

    def shapes(self):
        """(name, shape, step to run)"""
        yield from ((name, shape, basic) for name, shape in self.SHAPES.items())
        yield from ((f"probing, {name}", shape, probed) for name, shape in self.PROBING_SHAPES.items())
        yield from ((f"elimination, {name}", shape, eliminated) for name, shape in self.ELIMINATION_SHAPES.items())

    def test_a_stop_at_any_question_ends_it_at_once(self):
        for name, shape, step in self.shapes():
            formula = shape(CHECK_EVERY_ITEMS)
            # A clause that is dropped as a tautology never reaches the step.
            self.assertGreater(len(normalise_formula(formula)[0]), 0.9 * len(formula), name)
            counting = ProbeToken()
            step(formula, counting)
            questions = len(counting.asked_at)
            self.assertGreater(questions, 4, name)
            for stop_at in range(1, questions + 1):
                with self.subTest(shape=name, stop_at=stop_at):
                    token = ProbeToken(stop_at)
                    with self.assertRaises(CancellationError):
                        step(formula, token)
                    self.assertEqual(len(token.asked_at), stop_at)

    def test_it_does_not_go_long_without_asking(self):
        def longest_share(formula, step):
            token = ProbeToken()
            # As in run_solver: else the longest gap is one collection of all objects of the test run.
            with collector_skips_formula():
                step(formula, token)
                asked = [*token.asked_at, time.perf_counter()]
            return max(later - earlier for earlier, later in zip(asked, asked[1:])) / (asked[-1] - asked[0])

        for name, shape, step in self.shapes():
            with self.subTest(shape=name):
                self.assertLess(least_of_three(LONGEST_SHARE, longest_share, shape(100_000), step), LONGEST_SHARE)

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

    def test_probing_asks_once_per_block_of_its_own_work(self):
        size = 20 * CHECK_EVERY_ITEMS
        cases = [
            # Per variable: 3 to read its clause of two, 2 to go over it twice, 4 for one try of two values.
            ("many tries", self.PROBING_SHAPES["many tries"](size // 2), 9 * size),
            # Per four clauses: 15 to read them, 29 for the clauses that the tries visit, 6 for the variables.
            ("one long try", probes(size), 50 * size),
        ]
        for name, formula, steps in cases:
            with self.subTest(name):
                without, with_probing = ProbeToken(), ProbeToken()
                basic(formula, without)
                self.assertEqual(probed(formula, with_probing).clauses, formula)
                asked = len(with_probing.asked_at) - len(without.asked_at)
                self.assertGreaterEqual(asked, 0.95 * steps / CHECK_EVERY_ITEMS)  # one step can count many literals at once
                # Not more either: a value that followed from a harmless try is not tried again.
                self.assertLessEqual(asked, 1.05 * steps / CHECK_EVERY_ITEMS)

    def test_the_search_for_larger_clauses_asks_once_per_block(self):
        # Counted, because this search once took seconds without a question (review of #903). No variable can go and
        # no clause contains another, so after the search only one pass over the list of clauses is left.
        rng = random.Random(8)
        size = 20 * CHECK_EVERY_ITEMS
        short, long = (
            [list(clause) for clause in dict.fromkeys(tuple(sorted(rng.sample(range(1, size // 8), length))) for _ in range(count))]
            for length, count in ((3, size), (5, size // 4))
        )
        for clause in short + long:
            clause[:] = [rng.choice((-1, 1)) * var for var in clause]
        cases = [
            # Each clause is read once.
            ("one length", short, 4 + 1),
            # All short ones are read once more, to file them under a literal. Each long one is compared with about 20 of them.
            ("two lengths", short + long, 4 + 1 + 4 + (6 + 1 + 20 * 4) / 4),
        ]
        for name, clauses, steps in cases:
            token = ProbeToken()
            before = []

            def noting_groupby(*args, before=before, token=token, **kwargs):  # the search begins with it
                before.append(len(token.asked_at))
                return itertools.groupby(*args, **kwargs)

            with self.subTest(name), mock.patch.multiple(preprocess, ELIMINATION_WORK_LIMIT=10**9, groupby=noting_groupby):
                self.assertEqual(eliminated(clauses, token).clauses, clauses)
                self.assertEqual(len(before), 1)
                self.assertGreater(len(token.asked_at) - before[0], 0.8 * steps * size / CHECK_EVERY_ITEMS)

    def test_a_time_limit_that_is_over_ends_it(self):
        for clauses in ([[1]], []):
            with self.subTest(clauses=clauses), self.assertRaises(CancellationError):
                basic(clauses, RunToken(timeout_seconds=0))


if __name__ == "__main__":
    unittest.main()
