"""
The switch "Simplify first" in run_solver: simplify, run the solver on what is left, turn its model back.

tests/test_solver_agreement.py compares the answers with brute force. This file tests the rest: the switch,
the statistics, the time, the log, a stop, and the solver child.
"""

import dataclasses
import itertools
import os
import sys
import time
import unittest
from unittest import mock

from sat_core import jobs, solver_registry
from sat_core.runtime import EVENT_LOG, EVENT_RESULT, RunToken
from sat_core.solver_registry import SolverSpec, all_solvers, get_solver, register_solver, run_solver
from sat_core.verify import check_assignment
from solvers.preprocess import Simplified, simplify
from test_preprocess import core

# Without Elimination, which decides the small formulas below; ALL_ON has it.
ON = {"simplify": True, "simplify_elimination": False}
ALL_ON = {"simplify": True}
STATS = {"simplified_variables", "simplified_clauses", "simplify_seconds"}
# 4 is forced; 1 to 3 stay, with 6 of the 8 clauses, until Probing decides it. The variable 5 occurs in a tautology only.
UNDECIDED = [[4], [-4, 1, 2], [-1, -2], [1, 3], [-1, -3], [2, 3], [-2, -3, 1], [5, -5]]
# Every solver answers it. No clause has one literal, and no variable has one sign.
LEFT_SAT = [[4], [-4, 1, 2, 3], [-1, -2], [-1, -3], [-2, -3], [5, -5]]
DECIDED = {"SAT": [[1], [-1, 2], [3, 3], [4, -4]], "UNSAT": [[1], [-1, 2], [-2]]}
ENDLESS = {"max_tries": 1_000_000, "max_flips": 1_000_000_000, "random_seed": 1}
IN_THIS_PROCESS = {"WIZSAT_SOLVER_PYTHON": ""}
IN_CHILD = {"WIZSAT_SOLVER_PYTHON": sys.executable}


def with_runner(key, runner):
    return mock.patch.dict(solver_registry._SOLVERS, {key: dataclasses.replace(get_solver(key), runner=runner)})


def run(clauses, solver="cdcl", options=ON, **kwargs):
    """(result, log messages) of one run."""
    messages = []
    result = run_solver(
        clauses, solver, options, event_callback=lambda e: messages.append(e.message) if e.type == EVENT_LOG else None, **kwargs
    )
    return result, messages


class InThisProcess(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(os.environ, IN_THIS_PROCESS)
        patch.start()
        self.addCleanup(patch.stop)


class SwitchTests(unittest.TestCase):
    def test_every_solver_shows_the_switch_first_with_its_explanation(self):
        for spec in all_solvers():
            with self.subTest(solver=spec.key):
                field = spec.fields[0]
                self.assertEqual((field.name, field.label, field.kind, field.group), ("simplify", "Simplify first", "bool", "simplify"))
                self.assertIs(field.default, False)
                self.assertIn("Its time counts in the run.", field.help)
                self.assertEqual(
                    [other.name for other in spec.fields if other.group == "simplify"],
                    ["simplify", "simplify_probing", "simplify_elimination"],
                )

    def test_every_solver_has_a_switch_for_each_step_when_it_simplifies(self):
        steps = [
            ("simplify_probing", "Probing", "the opposite must be true"),
            ("simplify_elimination", "Elimination", "Removes variables by combining their clauses"),
        ]
        for spec in all_solvers():
            for field, (name, label, explanation) in zip(spec.fields[1:3], steps, strict=True):
                with self.subTest(solver=spec.key, name=name):
                    self.assertEqual((field.name, field.label, field.kind, field.group), (name, label, "bool", "simplify"))
                    self.assertIs(field.default, True)
                    self.assertIn(explanation, field.help)
                    self.assertEqual([field.visible({"simplify": on}) for on in (False, True)], [False, True])

    def test_a_new_solver_gets_the_switch_and_can_have_its_own_default(self):
        with mock.patch.dict(solver_registry._SOLVERS):
            for key, extra in (("plain", {}), ("eager", {"simplify": True}), ("measured", {"simplify_setting": "probing"})):
                register_solver(SolverSpec(key, key, True, "", "", (), lambda *args, **kwargs: (None, {}), **extra))
            self.assertEqual(get_solver("plain").default_options(), {"simplify": False, "simplify_probing": True, "simplify_elimination": True})
            self.assertEqual(get_solver("eager").default_options(), {"simplify": True, "simplify_probing": True, "simplify_elimination": True})
            # Off, and the setting that Simplify first alone turns on.
            self.assertEqual(get_solver("measured").default_options(), {"simplify": False, "simplify_probing": True, "simplify_elimination": False})
            self.assertEqual([get_solver(key).best_simplify for key in ("plain", "eager", "measured")], ["off", "all", "off"])
            self.assertEqual(get_solver("cdcl").default_options()["simplify"], False)


class RunTests(InThisProcess):
    def test_switched_off_nothing_is_simplified(self):
        for spec in all_solvers():
            for options in (None, {"simplify": False}):
                with self.subTest(solver=spec.key, options=options), mock.patch.object(solver_registry, "simplify") as spy:
                    result, messages = run(LEFT_SAT, spec.key, options)
                    spy.assert_not_called()
                    self.assertEqual(result.status, "SAT")
                    self.assertEqual(STATS & set(result.stats), set())
                    self.assertNotIn("simplif", " ".join(messages).lower())

    def test_the_solver_gets_the_simplified_formula_and_the_model_is_turned_back(self):
        for spec in all_solvers():
            seen = []

            def spy(clauses, *args, real=spec.runner, seen=seen, hand_over=False):
                # Handed over, also when the caller keeps its own formula: nobody else reads this one.
                self.assertIs(hand_over, True)
                seen.append([list(clause) for clause in clauses])
                return real(clauses, *args, hand_over=hand_over)

            with self.subTest(solver=spec.key), with_runner(spec.key, spy):
                result, messages = run(LEFT_SAT, spec.key)
                self.assertEqual(seen, [[[1, 2, 3], [-1, -2], [-1, -3], [-2, -3]]])
                self.assertEqual((result.status, result.clauses), ("SAT", 6))
                self.assertEqual(set(result.solution), {1, 2, 3, 4, 5})
                self.assertIs(result.solution[4], True)
                self.assertEqual((result.stats["simplified_variables"], result.stats["simplified_clauses"]), (3, 4))
                line = next(message for message in messages if "simplified" in message)
                self.assertIn("3 variables and 4 clauses are left", line)
                self.assertIn("basic removed 2 variables and 2 clauses", line)

    def test_each_switch_runs_its_own_step(self):
        for probing, elimination in itertools.product((False, True), repeat=2):
            options = {"simplify": True, "simplify_probing": probing, "simplify_elimination": elimination}
            with self.subTest(options=options), mock.patch.object(solver_registry, "simplify", wraps=simplify) as spy:
                run(LEFT_SAT, options=options)
                self.assertEqual((spy.call_args.kwargs["probing"], spy.call_args.kwargs["elimination"]), (probing, elimination))

    def test_elimination_makes_the_formula_smaller_and_its_model_is_turned_back(self):
        # 1 and 2 go, and (5 or 12) comes; the rest stays.
        clauses = [[1, 5], [-1, 2], [-2, 12], *core(5), *core(12)]
        for spec in all_solvers():
            with self.subTest(solver=spec.key):
                result, messages = run(clauses, spec.key, ALL_ON)
                self.assertEqual(result.status, "SAT")
                self.assertTrue(check_assignment(clauses, result.solution))
                self.assertEqual(set(result.solution), {1, 2, *range(5, 19)})
                self.assertEqual((result.stats["simplified_variables"], result.stats["simplified_clauses"]), (14, 57))
                line = next(message for message in messages if "simplified" in message)
                self.assertIn("elimination removed 2 variables and 2 clauses", line)

    def test_a_formula_that_simplifying_decides_never_reaches_the_solver(self):
        for spec in all_solvers():
            for status, clauses in DECIDED.items():
                runner = mock.Mock()
                with self.subTest(solver=spec.key, status=status), with_runner(spec.key, runner):
                    result, messages = run(clauses, spec.key)
                    runner.assert_not_called()
                    self.assertEqual(result.status, status)
                    self.assertEqual(result.solution, {1: True, 2: True, 3: True, 4: True} if status == "SAT" else None)
                    # No count of the solver, which did not run.
                    self.assertEqual(set(result.stats), STATS)
                    self.assertEqual(result.stats["simplified_variables"], 0)
                    self.assertAlmostEqual(result.elapsed, result.stats["simplify_seconds"], places=5)
                    self.assertTrue(any("decided" in message and "did not start" in message for message in messages), messages)

    def test_the_time_to_simplify_and_to_turn_the_model_back_is_in_elapsed(self):
        def slow_simplify(*args, **kwargs):
            time.sleep(0.1)
            return simplify(*args, **kwargs)

        def slow_restore(self, model, real=Simplified.restore):
            time.sleep(0.1)
            return real(self, model)

        def silent_solver(clauses, *args, **kwargs):  # reports no time of its own
            time.sleep(0.5)
            return {1: True, 2: False, 3: False}, {}

        for runner, solver_seconds in ((get_solver("cdcl").runner, 0.0), (silent_solver, 0.49)):
            with (
                self.subTest(solver_seconds=solver_seconds),
                with_runner("cdcl", runner),
                mock.patch.object(solver_registry, "simplify", slow_simplify),
                mock.patch.object(Simplified, "restore", slow_restore),
            ):
                result, _ = run(LEFT_SAT)
                self.assertGreaterEqual(result.stats["simplify_seconds"], 0.19)
                self.assertLess(result.stats["simplify_seconds"], 0.49)  # without the solver, also on a busy machine
                self.assertGreaterEqual(result.stats["elapsed"], solver_seconds)
                self.assertAlmostEqual(result.elapsed, result.stats["simplify_seconds"] + result.stats["elapsed"], places=4)

    def test_the_time_to_free_a_handed_over_formula_is_in_elapsed(self):
        # The limit runs meanwhile, so a timed-out run would else report less than its limit.
        class SlowToClear(list):
            def clear(self):
                time.sleep(0.2)
                super().clear()

        for clauses in (LEFT_SAT, DECIDED["UNSAT"]):
            result, _ = run(SlowToClear(clauses), hand_over=True)
            self.assertGreaterEqual(result.elapsed, 0.19)

    def test_the_solver_gets_its_own_options_only(self):
        for spec in all_solvers():
            for on in (True, False):
                runner = mock.Mock(return_value=(None, {}))
                with self.subTest(solver=spec.key, on=on), with_runner(spec.key, runner):
                    run(LEFT_SAT, spec.key, {**ON, "simplify": on})
                    self.assertEqual(set(runner.call_args.args[1]), {field.name for field in spec.fields if field.group != "simplify"})

    def test_simplifying_uses_up_the_time_limit_of_the_solver(self):
        def slow_simplify(*args, **kwargs):
            simplified = simplify(*args, **kwargs)
            time.sleep(0.3)
            return simplified

        with mock.patch.object(solver_registry, "simplify", slow_simplify):
            result, _ = run(UNDECIDED, "walksat", {**ON, "simplify_probing": False, **ENDLESS}, timeout=0.5)
        self.assertEqual(result.status, "TIMEOUT")
        self.assertGreater(result.stats["flips"], 0)
        self.assertGreater(result.elapsed, 0.45)
        self.assertLess(result.stats["elapsed"], 0.4)

    def test_a_stop_during_simplifying_ends_the_run_with_its_own_status(self):
        stops = {
            "CANCELLED": (lambda token: token.cancel(), None),
            "SKIPPED": (lambda token: token.skip(), None),
            "TIMEOUT": (lambda token: time.sleep(0.06), 0.05),
        }
        for status, (stop, timeout) in stops.items():
            token, runner = RunToken(), mock.Mock()

            def stopped_simplify(*args, stop=stop, token=token, **kwargs):
                stop(token)
                return simplify(*args, **kwargs)

            with self.subTest(status), with_runner("cdcl", runner), mock.patch.object(solver_registry, "simplify", stopped_simplify):
                result, messages = run(UNDECIDED, cancel_token=token, timeout=timeout)
                runner.assert_not_called()
                self.assertEqual((result.status, result.solution, result.error), (status, None, None))
                self.assertEqual(set(result.stats), {"simplify_seconds"})
                self.assertGreaterEqual(result.elapsed, (timeout or 0) - 0.001)
                self.assertTrue(any("while simplifying" in message for message in messages), messages)

    def test_a_failure_of_simplify_is_an_error_run(self):
        with mock.patch.object(solver_registry, "simplify", side_effect=MemoryError()):
            result, _ = run(UNDECIDED)
        self.assertEqual((result.status, result.error), ("ERROR", "CDCL ran out of memory."))

    def test_the_formula_of_the_caller_stays_unless_it_is_handed_over(self):
        for spec in all_solvers():
            for hand_over, left in ((False, LEFT_SAT), (True, [])):
                with self.subTest(solver=spec.key, hand_over=hand_over):
                    clauses = [list(clause) for clause in LEFT_SAT]
                    result, _ = run(clauses, spec.key, hand_over=hand_over)
                    self.assertEqual(clauses, left)
                    self.assertEqual((result.status, result.clauses), ("SAT", 6))


class OriginalFormulaTests(InThisProcess):
    """A solve job checks the model against the formula of the encoder, not against the simplified one."""

    REQUEST = {"problem": "n_queens", "params": {"size": 5}, "solver": "cdcl", "options": ON}

    def solve(self):
        events = []
        jobs.solve_job(self.REQUEST, None, events.append, RunToken())
        return next(event.payload for event in events if event.type == EVENT_RESULT)

    def test_the_model_is_verified(self):
        payload = self.solve()
        self.assertEqual((payload["status"], payload["verified"]), ("SAT", True))
        self.assertIn("simplify_seconds", payload["stats"])
        self.assertIs(payload["options"]["simplify"], True)

    def test_a_model_that_was_turned_back_wrongly_is_not(self):
        with mock.patch.object(Simplified, "restore", lambda self, model: {var: True for var in self.variables}):
            payload = self.solve()
        self.assertEqual((payload["status"], payload["verified"]), ("SAT", False))


class InChildTests(unittest.TestCase):
    """The child of WIZSAT_SOLVER_PYTHON (PyPy in the app) simplifies too, and the parent does not."""

    def test_the_child_simplifies(self):
        for name, clauses in (("undecided", LEFT_SAT), ("decided", DECIDED["UNSAT"])):
            with self.subTest(name):
                with mock.patch.dict(os.environ, IN_THIS_PROCESS):
                    expected, _ = run(clauses, "walksat", {**ON, "random_seed": 1})
                with mock.patch.dict(os.environ, IN_CHILD), mock.patch.object(solver_registry, "simplify") as spy:
                    result, messages = run(clauses, "walksat", {**ON, "random_seed": 1})
                spy.assert_not_called()
                self.assertEqual((result.status, result.solution), (expected.status, expected.solution))
                for key in STATS - {"simplify_seconds"}:
                    self.assertEqual(result.stats[key], expected.stats[key])
                # The statistics are rounded, elapsed is not.
                self.assertAlmostEqual(result.elapsed, result.stats["simplify_seconds"] + result.stats.get("elapsed", 0.0), places=5)
                self.assertTrue(any("simplif" in message.lower() for message in messages), messages)


if __name__ == "__main__":
    unittest.main()
