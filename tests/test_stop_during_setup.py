"""A time limit, Stop or Skip ends a run while the solver still prepares the formula (#619)."""

import random
import time
import unittest
from unittest import mock

from sat_core.runtime import RunToken
from sat_core.solver_registry import all_solvers, run_solver
from solvers.walksat import walksat

ONE_FLIP = {"random_seed": 1, "max_tries": 1, "max_flips": 1}
# How often each solver goes over the whole formula before its search: clean,
# renumber, then its own counts and lists.
PASSES = {"cdcl": 5, "dpll": 3, "walksat": 5, "probsat": 5}
# The longest time between two questions, as a share of the run, stays under this.
LONGEST_SHARE = 1 / 4


def options_for(spec):
    if spec.key == "cdcl":
        return {"phase": "polarity"}  # counts the polarities in a pass of its own
    return {} if spec.complete else dict(ONE_FLIP)


def big_formula(clauses, scale=1, variables=None):
    """Random 3-SAT that ends in a contradiction: no search, so a run is nearly all set-up."""

    rng = random.Random(1)
    variables = variables or clauses // 4
    formula = [[rng.choice((-scale, scale)) * rng.randint(2, variables) for _ in range(3)] for _ in range(clauses)]
    return formula + [[scale], [-scale]]


class ProbeToken(RunToken):
    """Notes when the solver asks, and asks for a skip from question number `stop_at` on."""

    def __init__(self, stop_at=None):
        super().__init__()
        self.stop_at = stop_at
        self.asked_at = []

    def is_cancelled(self):
        # stop_requested() asks this once per question.
        self.asked_at.append(time.perf_counter())
        if self.stop_at is not None and len(self.asked_at) >= self.stop_at:
            self.skip()
        return super().is_cancelled()


def longest_share(formula, spec):
    """The longest time that one run goes without asking, as a share of that run."""

    token = ProbeToken()
    run_solver(formula, spec.key, options_for(spec), cancel_token=token)
    ended = time.perf_counter()
    asked = [*token.asked_at, ended]
    return max(later - earlier for earlier, later in zip(asked, asked[1:])) / (ended - asked[0])


def least_of_three(limit, measure, *arguments):
    """
    The smallest of up to three measurements; the first one under the limit is enough.

    A pause of the machine makes one run go long (#684); a solver that asks too seldom makes nearly every run go long.
    """

    found = []
    while len(found) < 3 and (not found or found[-1] >= limit):
        found.append(measure(*arguments))
    return min(found)


class StopDuringSetupTests(unittest.TestCase):
    def test_a_pause_of_the_machine_is_measured_again(self):
        for shares, least, runs in (([0.1], 0.1, 1), ([0.9, 0.1], 0.1, 2), ([0.9, 0.8, 0.1], 0.1, 3), ([0.9, 0.8, 0.7, 0.1], 0.7, 3)):
            with self.subTest(shares=shares):
                measure = mock.Mock(side_effect=shares)
                self.assertEqual(least_of_three(LONGEST_SHARE, measure), least)
                self.assertEqual(measure.call_count, runs)

    def test_no_solver_goes_long_without_asking(self):
        # Compared with the run itself, so the speed of the machine does not
        # matter. Sparse numbers add the pass that renumbers the formula; many
        # variables make the lists per literal the longest step.
        shapes = {"dense": (100_000, 1), "sparse": (100_000, 1000), "many variables": (100_000, 1, 300_000)}
        for spec in all_solvers():
            for shape, arguments in shapes.items():
                with self.subTest(solver=spec.key, shape=shape):
                    formula = big_formula(*arguments)
                    self.assertLess(least_of_three(LONGEST_SHARE, longest_share, formula, spec), LONGEST_SHARE)

    def test_a_skip_at_any_question_ends_the_run_at_once(self):
        # Three blocks of clauses: every pass asks at least twice. Few variables,
        # so the lists per literal add no question that could hide a missing one.
        formula = big_formula(5_000, scale=1000, variables=1_000)
        for spec in all_solvers():
            counting = ProbeToken()
            run_solver(formula, spec.key, options_for(spec), cancel_token=counting)
            questions = len(counting.asked_at)
            # Once each in run_solver and at the start of the solver, then in every pass.
            self.assertGreaterEqual(questions, 2 + 2 * PASSES[spec.key], spec.key)
            for stop_at in range(1, questions + 1):
                with self.subTest(solver=spec.key, stop_at=stop_at):
                    token = ProbeToken(stop_at)
                    result = run_solver(formula, spec.key, options_for(spec), cancel_token=token)
                    self.assertEqual(result.status, "SKIPPED")
                    self.assertIsNone(result.solution)
                    # The question that says yes, then cancellation_status(), which asks again.
                    self.assertLessEqual(len(token.asked_at), stop_at + 2)

    def test_cdcl_asks_while_it_fills_its_heap(self):
        # MOMS uses no heap, so any other question is in both counts. Fewer clauses
        # than one block: a pass over the clauses cannot hide the missing question.
        formula = big_formula(2_000, variables=100_000)
        questions = {}
        for branching in ("moms", "vsids", "frequent"):
            token = ProbeToken()
            run_solver(formula, "cdcl", {"branching": branching}, cancel_token=token)
            questions[branching] = len(token.asked_at)
        self.assertGreater(questions["vsids"], questions["moms"])
        self.assertGreater(questions["frequent"], questions["moms"])

    def test_a_stop_while_a_later_try_starts_keeps_the_earlier_tries(self):
        formula = big_formula(5_000)
        options = {"random_seed": 1, "max_flips": 40}
        _, one_try = walksat(formula, return_stats=True, options={**options, "max_tries": 1})
        counting = ProbeToken()
        walksat(formula, return_stats=True, cancel_token=counting, options={**options, "max_tries": 1})
        # The next question is the start of try 2; the one after it comes while try 2 is set up.
        token = ProbeToken(len(counting.asked_at) + 2)

        _, stopped = walksat(formula, return_stats=True, cancel_token=token, options={**options, "max_tries": 5})

        self.assertEqual(stopped["status"], "SKIPPED")
        self.assertEqual(stopped["tries"], 1)
        self.assertEqual(len(stopped["restart_stats"]), 1)
        self.assertEqual(stopped["best_assignment"], one_try["best_assignment"])
        self.assertEqual(stopped["hard_clause_hits"], one_try["hard_clause_hits"])

    def elapsed_with_a_time_limit(self, formula, spec):
        result = run_solver(formula, spec.key, options_for(spec), timeout=0.05)
        self.assertEqual(result.status, "TIMEOUT")
        self.assertGreater(result.elapsed, 0.04)
        return result.elapsed

    def test_a_time_limit_ends_the_setup(self):
        formula = big_formula(300_000)
        for spec in all_solvers():
            with self.subTest(solver=spec.key):
                self.assertLess(least_of_three(0.3, self.elapsed_with_a_time_limit, formula, spec), 0.3)


if __name__ == "__main__":
    unittest.main()
