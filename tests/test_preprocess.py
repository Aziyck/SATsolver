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
        for name, limit in limits:
            lengths, count = ((1, 2, 2, 3), 14) if name == "BASIC_WORK_LIMIT" else ((2, 2, 3), 22)
            for case in range(60):
                clauses = [[rng.choice((-1, 1)) * var for var in rng.sample(range(1, 10), rng.choice(lengths))] for _ in range(count)]
                with self.subTest(name=name, limit=limit, case=case), mock.patch.object(preprocess, name, limit):
                    simplified = probed(clauses)
                    left = next((model for model in bits if check_assignment(simplified.clauses, model)), None)
                    self.assertEqual(left is not None, any(check_assignment(clauses, model) for model in bits))
                    if left is not None:
                        self.assertTrue(check_assignment(clauses, simplified.restore(left)))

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
            for _ in range(100):  # Basic decides none of these, and Probing finds values
                probed([[rng.choice((-1, 1)) * var for var in rng.sample(range(1, 21), rng.choice((2, 3)))] for _ in range(40)])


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

    def shapes(self):
        """(name, shape, step to run)"""
        yield from ((name, shape, basic) for name, shape in self.SHAPES.items())
        yield from ((f"probing, {name}", shape, probed) for name, shape in self.PROBING_SHAPES.items())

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

    def test_a_time_limit_that_is_over_ends_it(self):
        for clauses in ([[1]], []):
            with self.subTest(clauses=clauses), self.assertRaises(CancellationError):
                basic(clauses, RunToken(timeout_seconds=0))


if __name__ == "__main__":
    unittest.main()
